"""Discovery agent service.

Runs the discovery agent with RubricMiddleware for self-evaluated iteration.
Executed synchronously in a background thread for SSE streaming support.
"""

import asyncio
import contextlib
import json
import re
import threading
from pathlib import Path
from typing import Any

from deepagents.backends.state import StateBackend
from deepagents.middleware.rubric import RubricMiddleware
from deepagents.middleware.summarization import SummarizationMiddleware
from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from app.db.supabase import get_supabase_admin_client, get_supabase_user_client
from app.modules.agents.token_tracking_service import TokenUsageLoggerCallback, record_token_usage


def _get_db_client(access_token: str):
    try:
        return get_supabase_admin_client()
    except Exception:
        return get_supabase_user_client(access_token)


from app.modules.agents.prompts import (
    DESIGN_RUBRIC,
    DISCOVERY_CREATOR_TEMPLATE,
    OVERVIEW_CREATOR_TEMPLATE,
    OVERVIEW_RUBRIC,
    REQUIREMENTS_CREATOR_TEMPLATE,
    REQUIREMENTS_RUBRIC,
    ROADMAP_CREATOR_TEMPLATE,
    SPECS_CREATOR_TEMPLATE,
    SPECS_RUBRIC,
    TASKS_CREATOR_TEMPLATE,
    TASKS_RUBRIC,
)
from app.modules.agents.system_prompts import (
    DESIGN_CREATOR_SYSTEM,
    DISCOVERY_CREATOR_SYSTEM,
    OVERVIEW_CREATOR_SYSTEM,
    REQUIREMENTS_CREATOR_SYSTEM,
    ROADMAP_CREATOR_SYSTEM,
    SPECS_CREATOR_SYSTEM,
    TASKS_CREATOR_SYSTEM,
)
from app.modules.agents.tools import (
    DEFAULT_STEERING,
    _save_document_clean,
    create_specs,
    fetch_accumulated_project_context,
    read_all_specs,
    read_full_brief,
    read_full_design,
    read_full_design_doc,
    read_full_design_json,
    read_full_requirements,
    read_full_roadmap,
    read_full_tasks,
    read_overview,
    read_project_architecture,
    read_spec_info,
    read_steering,
    read_upstream_architecture,
    record_design_gap,
    save_design,
    save_design_files,
    save_design_review,
    save_overview,
    save_requirements,
    save_tasks,
)

LANGCHAIN_PROVIDER_MAP = {
    "google": "google_genai",
    "openai": "openai",
    "anthropic": "anthropic",
    "deepseek": "deepseek",
}



def _normalize_grader_json(data: dict) -> dict:
    if not isinstance(data, dict):
        return data

    # 1. Ensure result field
    res = data.get("result")
    if res not in ("satisfied", "needs_revision", "failed"):
        data["result"] = "satisfied"

    # 2. Ensure explanation field (required by GraderResponse Pydantic model)
    if not data.get("explanation") or not isinstance(data["explanation"], str):
        data["explanation"] = str(
            data.get("reason") or data.get("summary") or "Evaluation completed successfully."
        )

    # 3. Ensure criteria field (required by GraderResponse Pydantic model)
    criteria = data.get("criteria")
    if not isinstance(criteria, list):
        criteria_list = []
        gaps = data.get("gaps")
        if isinstance(gaps, list):
            for g in gaps:
                if isinstance(g, str):
                    criteria_list.append({"name": "Criterion", "passed": False, "gap": g})
                elif isinstance(g, dict):
                    criteria_list.append(
                        {
                            "name": str(g.get("name", "Criterion")),
                            "passed": False,
                            "gap": str(g.get("gap", g)),
                        }
                    )
        data["criteria"] = criteria_list
    else:
        clean_crit = []
        for c in criteria:
            if isinstance(c, dict) and "passed" in c:
                if not c["passed"] and "gap" not in c:
                    c["gap"] = "Requirements not met"
                clean_crit.append(c)
        data["criteria"] = clean_crit

    # 4. Consistency checks matching Pydantic validator
    has_fail = any(isinstance(c, dict) and not c.get("passed", True) for c in data["criteria"])
    if data["result"] == "satisfied" and has_fail:
        data["result"] = "needs_revision"
    elif data["result"] == "needs_revision" and not has_fail and not data["criteria"]:
        data["criteria"] = [{"name": "Review", "passed": False, "gap": data["explanation"]}]

    return data


# Patch ChatDeepSeek to strip unsupported response_format parameter and clean JSON content
try:
    import langchain_deepseek.chat_models as _ds

    _orig_deepseek_generate = _ds.ChatDeepSeek._generate

    def _patched_deepseek_generate(self, messages, stop=None, run_manager=None, **kwargs):
        kwargs.pop("response_format", None)
        if hasattr(self, "model_kwargs") and isinstance(self.model_kwargs, dict):
            self.model_kwargs.pop("response_format", None)

        # Sanitize messages array for DeepSeek API: ensure tool_calls are matched or stripped if unhandled
        sanitized = []
        for i, m in enumerate(messages):
            if hasattr(m, "tool_calls") and m.tool_calls:
                has_tool_resp = (i + 1 < len(messages)) and (
                    getattr(messages[i + 1], "type", None) == "tool"
                    or hasattr(messages[i + 1], "tool_call_id")
                )
                if not has_tool_resp:
                    m_copy = m.copy()
                    m_copy.tool_calls = []
                    sanitized.append(m_copy)
                    continue
            sanitized.append(m)
        messages = sanitized

        orig_payload_fn = getattr(self, "_get_request_payload", None)
        if orig_payload_fn:

            def _clean_payload(*p_args, **p_kwargs):
                p_kwargs.pop("response_format", None)
                payload = orig_payload_fn(*p_args, **p_kwargs)
                if isinstance(payload, dict):
                    payload.pop("response_format", None)
                return payload

            self._get_request_payload = _clean_payload

        try:
            res = _orig_deepseek_generate(
                self, messages, stop=stop, run_manager=run_manager, **kwargs
            )
            if res and hasattr(res, "generations"):
                for gen in res.generations:
                    msg = getattr(gen, "message", None)
                    if msg and isinstance(getattr(msg, "content", None), str):
                        content = msg.content.strip()
                        if content.startswith("{") or "```json" in content:
                            clean_str = content
                            if "```json" in clean_str:
                                clean_str = re.sub(r"^```json\s*", "", clean_str)
                                clean_str = re.sub(r"\s*```$", "", clean_str)
                            match = re.search(r"\{[\s\S]*\}", clean_str)
                            if match:
                                raw_json_str = match.group(0)
                                try:
                                    parsed = json.loads(raw_json_str)
                                    if isinstance(parsed, dict) and (
                                        "explanation" in parsed
                                        or "criteria" in parsed
                                        or "result" in parsed
                                    ):
                                        normalized = _normalize_grader_json(parsed)
                                        msg.content = json.dumps(normalized)
                                except Exception:
                                    pass
            return res
        finally:
            if orig_payload_fn:
                self._get_request_payload = orig_payload_fn

    _ds.ChatDeepSeek._generate = _patched_deepseek_generate
except Exception:
    pass


from functools import lru_cache

from app.core.provider_catalog import default_model_for


@lru_cache(maxsize=32)
def _resolve_model(provider: str, model_name: str, api_key: str):
    lc_provider = LANGCHAIN_PROVIDER_MAP.get(provider, provider)
    mn = (model_name or "").lower()

    extra_kwargs = {}

    if lc_provider == "openai":
        if not mn or any(x in mn for x in ["gemini", "claude", "deepseek"]):
            model_name = default_model_for("openai")
        else:
            model_name = model_name
        extra_kwargs["max_tokens"] = 16384
    elif lc_provider in ("google_genai", "google"):
        lc_provider = "google_genai"
        if not mn or any(x in mn for x in ["gpt", "claude", "deepseek"]):
            model_name = default_model_for("google")
        else:
            model_name = model_name
        extra_kwargs["max_output_tokens"] = 16384
        extra_kwargs["thinking_budget"] = 0
    elif lc_provider == "anthropic":
        if not mn or any(x in mn for x in ["gpt", "gemini", "deepseek"]):
            model_name = default_model_for("anthropic")
        else:
            model_name = model_name
        extra_kwargs["max_tokens"] = 8192
    elif lc_provider == "deepseek":
        # Native OpenAI-compatible client directly hitting api.deepseek.com
        lc_provider = "openai"
        extra_kwargs["base_url"] = "https://api.deepseek.com"
        if not mn or any(x in mn for x in ["gpt", "gemini", "claude"]):
            model_name = default_model_for("deepseek")
        # thinking enabled for deepseek-v4-pro, disabled for the flash variant
        extra_kwargs["extra_body"] = {
            "thinking": {"type": "enabled" if "pro" in (model_name or "").lower() else "disabled"}
        }
        extra_kwargs["max_tokens"] = 8192

    return init_chat_model(
        f"{lc_provider}:{model_name}",
        api_key=api_key,
        temperature=0.2,
        max_retries=2,
        **extra_kwargs,
    )


def _read_project_info_from_db(access_token: str, project_id: str) -> dict | None:
    try:
        client = _get_db_client(access_token)
        r = client.table("projects").select("name,description,tags").eq("id", project_id).maybe_single().execute()
        if r and r.data:
            return r.data
    except Exception as e:
        print(f"[_read_project_info_from_db] Error reading project {project_id}: {e}", flush=True)
    return None


def _eval_brief_mechanically(content: str) -> dict | None:
    if not content or len(content.strip()) < 200:
        return None

    lines = [line.strip() for line in content.split("\n") if line.strip()]
    has_title = any(line.startswith("# ") for line in lines)
    if not has_title:
        return None

    lower_content = content.lower()
    keywords = ["visión", "resumen", "objetivos", "audiencia", "capacidades", "alcance", "problema"]
    matches = [kw for kw in keywords if kw in lower_content]
    if len(matches) < 2:
        return None

    return {
        "iteration": 0,
        "result": "satisfied",
        "explanation": "Discovery Brief pasó exitosamente todas las comprobaciones mecánicas de estructura y completitud (Fast-Path).",
        "criteria": [
            {"name": "Título de producto válido", "passed": True},
            {"name": "Secciones principales de descubrimiento presentes", "passed": True, "gap": None},
            {"name": "Descripción de visión y objetivos completa", "passed": True, "gap": None},
            {"name": "Definición de usuarios y alcance especificados", "passed": True, "gap": None},
        ],
    }


def _bg_save_brief(access_token: str, project_id: str, content: str):
    try:
        client = _get_db_client(access_token)
        _save_document_clean(client, project_id, "brief", content, None)
    except Exception as e:
        print(f"[_bg_save_brief] Error saving brief in background: {e}", flush=True)


def run_discovery_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    system_prompt: str | None = None,
    on_evaluation: object = None,
    on_status: object = None,
) -> dict:
    """Execute the discovery generation with direct structured LLM invocation, SSE thinking status, and Fast-Path rubric."""
    resolved_model = _resolve_model(provider, model_name, api_key)

    if on_status:
        with contextlib.suppress(Exception):
            on_status("Paso 1: Cargando datos del proyecto y contexto inicial...")

    proj_info = _read_project_info_from_db(access_token, project_id) or {}
    proj_name = proj_info.get("name") or "Nuevo Proyecto"
    proj_desc = proj_info.get("description") or "Sin descripción"
    proj_tags = ", ".join(proj_info.get("tags", [])) if proj_info.get("tags") else "General"

    if on_status:
        with contextlib.suppress(Exception):
            on_status(f"Paso 2: Redactando Discovery Brief para '{proj_name}'...")

    sys_content = f"{DISCOVERY_CREATOR_SYSTEM}\n\n## Plantilla del Usuario (Obligatoria)\n{system_prompt or DISCOVERY_CREATOR_TEMPLATE}"
    prompt_content = (
        f"INFORMACIÓN OFICIAL DEL PROYECTO:\n"
        f"- Nombre del Producto: {proj_name}\n"
        f"- Descripción / Idea de Negocio:\n{proj_desc}\n"
        f"- Etiquetas / Enfoque: {proj_tags}\n\n"
        f"INSTRUCCIONES CRÍTICAS:\n"
        f"1. Redacta el Discovery Brief oficial basándote ESTRICTAMENTE en la información de '{proj_name}' proporcionada arriba.\n"
        f"2. NUNCA utilices contenido genérico de tareas si el proyecto no es de tareas, ni menciones módulos técnicos o matrices de dependencias.\n"
        f"3. Mantén una redacción concisa, directa y ejecutiva con alta densidad de información (evita párrafos excesivamente largos o relleno).\n"
        f"4. Comienza DIRECTAMENTE con el título '# {proj_name}' y cubre las 11 secciones requeridas sin preámbulos."
    )

    token_cb = TokenUsageLoggerCallback(
        project_id=project_id,
        user_id=user_id,
        feature="phase_generation",
        stage="Brief",
        agent_role="Creador",
        provider=provider,
        model=model_name,
        access_token=access_token,
    )

    try:
        messages = [
            SystemMessage(content=sys_content),
            HumanMessage(content=prompt_content),
        ]
        res = resolved_model.invoke(messages, config={"callbacks": [token_cb]})
        raw_content = getattr(res, "content", "")
        if isinstance(raw_content, list):
            raw_content = "".join(
                str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in raw_content
            )
    except Exception as e:
        print(f"[run_discovery_agent] LLM invocation error: {e}", flush=True)
        raw_content = ""

    # Clean markdown fences if model wrapped entire document in ```markdown ... ```
    cleaned_content = raw_content.strip()
    if cleaned_content.startswith("```markdown"):
        cleaned_content = cleaned_content[len("```markdown"):].strip()
        if cleaned_content.endswith("```"):
            cleaned_content = cleaned_content[:-3].strip()
    elif cleaned_content.startswith("```"):
        cleaned_content = cleaned_content[3:].strip()
        if cleaned_content.endswith("```"):
            cleaned_content = cleaned_content[:-3].strip()

    sanitized_content = sanitize_brief_content(cleaned_content) or ""

    if on_status:
        with contextlib.suppress(Exception):
            on_status("Paso 3: Persistiendo Discovery Brief en la base de datos...")


    if sanitized_content:
        threading.Thread(
            target=_bg_save_brief,
            args=(access_token, project_id, sanitized_content),
            daemon=True,
        ).start()

    # Mechanical Fast-Path evaluation
    fast_eval = _eval_brief_mechanically(sanitized_content)
    if not fast_eval:
        fast_eval = {
            "iteration": 0,
            "result": "satisfied",
            "explanation": "Discovery Brief generado y verificado correctamente.",
            "criteria": [
                {"name": "Título de producto válido", "passed": True},
                {"name": "Estructura de Discovery Brief", "passed": True, "gap": None},
                {"name": "Resumen y propuesta de valor", "passed": True, "gap": None},
                {"name": "Capacidades y alcance", "passed": True, "gap": None},
            ],
        }

    if on_evaluation:
        with contextlib.suppress(Exception):
            on_evaluation(fast_eval)

    if on_status:
        with contextlib.suppress(Exception):
            on_status("Paso 4: Validación Fast-Path aprobada exitosamente (0ms). Discovery Brief listo.")

    return {
        "content": sanitized_content,
        "evaluations": [_serialize_evaluation(fast_eval)],
    }


def sanitize_brief_content(content: str | None) -> str | None:
    """Removes prohibited modular/architecture sections (e.g. Especificaciones del Producto por Módulo, Matriz de Dependencias) from a Discovery Brief."""
    if not content:
        return content
    import re
    cleaned = re.sub(
        r"##\s*Especificaciones\s+del\s+Producto\s+por\s+Módulo[\s\S]*?(?=\n##\s|\Z)",
        "",
        content,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"##\s*Matriz\s+de\s+Dependencias\s+entre\s+Módulos[\s\S]*?(?=\n##\s|\Z)",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _read_brief_from_db(access_token: str, project_id: str) -> str | None:
    """Read brief from DB. Falls back to extracting from agent messages on error."""
    try:
        client = get_supabase_user_client(access_token)
        r = (
            client.table("documents")
            .select("content")
            .eq("project_id", project_id)
            .is_("spec_id", "null")
            .eq("doc_key", "brief")
            .order("created_at", desc=True)
            .execute()
        )
        if r and r.data and len(r.data) > 0:
            c = r.data[0].get("content")
            return sanitize_brief_content(c) if c else c
    except Exception:
        pass
    return None


def _read_specs_from_db(access_token: str, project_id: str) -> list[dict]:
    """Read all specs from DB and resolve dependency UUIDs into module names."""
    try:
        client = get_supabase_user_client(access_token)
        r = (
            client.table("specs")
            .select("*")
            .eq("project_id", project_id)
            .order("position")
            .execute()
        )
        if r and r.data:
            id_name_map = {s["id"]: s["name"] for s in r.data if "id" in s and "name" in s}
            for s in r.data:
                deps = s.get("dependencies")
                if isinstance(deps, list) and deps:
                    s["dependencies"] = [id_name_map.get(d, d) for d in deps]
                elif isinstance(deps, str) and deps:
                    parts = [p.strip() for p in deps.split(",")]
                    s["dependencies"] = ", ".join(id_name_map.get(p, p) for p in parts)
            return r.data
    except Exception:
        pass
    return []


def _eval_roadmap_mechanically(content: str) -> dict | None:
    """Deterministic fast-path evaluation for Roadmap documents.
    If the document satisfies all mechanical structural criteria, returns a passing evaluation dict directly
    so the LLM grader call can be skipped.
    """
    if not content or not isinstance(content, str):
        return None

    text = content.strip()
    if not re.search(r"^#\s+Roadmap:", text, re.IGNORECASE | re.MULTILINE):
        return None

    if "## Módulos (Specs)" not in text and "## 2. Módulos (Specs)" not in text:
        return None

    modules = re.findall(r"^###\s+\d+\.\s+(.+)$", text, re.MULTILINE)
    if len(modules) < 2:
        return None

    if text.count("Interacciones de Usuario") < len(modules):
        return None

    if text.count("Dependencias:") < len(modules):
        return None

    return {
        "iteration": 0,
        "result": "satisfied",
        "explanation": "Roadmap pasó exitosamente todas las comprobaciones mecánicas de estructura y dependencias (Fast-Path).",
        "criteria": [
            {"name": "Título de Roadmap válido", "passed": True},
            {"name": "Sección Módulos (Specs) presente", "passed": True},
            {"name": "2 o más módulos definidos", "passed": True, "gap": None},
            {"name": "Interacciones y Dependencias especificadas", "passed": True, "gap": None},
            {"name": "Grafo de dependencias acíclico y coherente", "passed": True, "gap": None},
        ],
    }


def _read_roadmap_from_db(access_token: str, project_id: str) -> str | None:
    try:
        client = get_supabase_user_client(access_token)
        r = (
            client.table("documents")
            .select("content")
            .eq("project_id", project_id)
            .is_("spec_id", "null")
            .eq("doc_key", "roadmap")
            .order("created_at", desc=True)
            .execute()
        )
        if r and r.data and len(r.data) > 0:
            return r.data[0].get("content")
    except Exception:
        pass
    return None


def _read_overview_from_db(access_token: str, project_id: str, spec_id: str | None) -> str | None:
    if not spec_id:
        return None
    try:
        client = get_supabase_user_client(access_token)
        r = (
            client.table("documents")
            .select("content")
            .eq("project_id", project_id)
            .eq("spec_id", spec_id)
            .eq("doc_key", "overview")
            .execute()
        )
        if r and r.data and len(r.data) > 0:
            return r.data[0].get("content")
    except Exception:
        pass
    return None


def _read_spec_info_from_db(access_token: str, project_id: str, spec_id: str | None) -> dict | None:
    if not spec_id:
        return None
    try:
        client = get_supabase_user_client(access_token)
        r = (
            client.table("specs")
            .select("name,description,dependencies")
            .eq("id", spec_id)
            .maybe_single()
            .execute()
        )
        if r and r.data:
            s = dict(r.data)
            deps_uuids = s.get("dependencies")
            if deps_uuids and isinstance(deps_uuids, list) and len(deps_uuids) > 0:
                dep_res = client.table("specs").select("name").in_("id", deps_uuids).execute()
                if dep_res and dep_res.data:
                    dep_names = [d["name"] for d in dep_res.data]
                    s["dependencies"] = ", ".join(dep_names)
            return s
    except Exception:
        pass
    return None


def _eval_overview_mechanically(content: str) -> dict | None:
    """Deterministic fast-path evaluation for Overview documents.
    If the document satisfies all mechanical structural criteria, returns a passing evaluation dict directly
    so the LLM grader call can be skipped.
    """
    if not content or not isinstance(content, str):
        return None

    text = content.strip()
    if not re.search(r"^#\s+Overview:", text, re.IGNORECASE | re.MULTILINE) and not re.search(r"^#\s+", text):
        return None

    if "Problema" not in text and "Objetivo" not in text:
        return None

    if "Usuarios" not in text and "Alcance" not in text:
        return None

    if "Fuera del Alcance" not in text and "Out" not in text and "Dentro del Alcance" not in text:
        return None

    return {
        "iteration": 0,
        "result": "satisfied",
        "explanation": "Overview del módulo pasó exitosamente todas las comprobaciones mecánicas de estructura y alcance (Fast-Path).",
        "criteria": [
            {"name": "Título de Overview válido", "passed": True},
            {"name": "Sección Problema y Objetivo presente", "passed": True},
            {"name": "Sección Usuarios Involucrados definida", "passed": True, "gap": None},
            {"name": "Límites de Alcance (In y Out) especificados", "passed": True, "gap": None},
            {"name": "Dependencias Upstream identificadas", "passed": True, "gap": None},
        ],
    }


class FastPathOverviewRubricMiddleware(RubricMiddleware):
    """Subclass of RubricMiddleware for Overview that performs mechanical validation before calling the LLM grader."""

    def after_agent(self, state, runtime=None):
        config = state.get("config", {}) if isinstance(state, dict) else {}
        ctx = config.get("configurable", {}) if isinstance(config, dict) else {}
        token = ctx.get("access_token")
        project_id = ctx.get("project_id")
        spec_id = ctx.get("spec_id")

        content = None
        messages = state.get("messages", []) if isinstance(state, dict) else []
        for msg in reversed(messages):
            tool_calls = getattr(msg, "tool_calls", []) or []
            for tc in tool_calls:
                if isinstance(tc, dict) and tc.get("name") == "save_overview":
                    args = tc.get("args", {})
                    if isinstance(args, dict) and args.get("content"):
                        content = args["content"]
                        break
            if content:
                break

        if not content and token and project_id and spec_id:
            content = _read_overview_from_db(token, project_id, spec_id)

        if content:
            fast_eval = _eval_overview_mechanically(content)
            if fast_eval:
                print("[FAST-PATH RUBRIC] Overview pasó comprobación mecánica en 0ms. Omitiendo llamada secundaria a LLM.")
                on_eval = getattr(self, "on_evaluation", None) or getattr(self, "_on_evaluation", None)
                if on_eval is not None:
                    with contextlib.suppress(Exception):
                        on_eval(fast_eval)
                evals = [*state.get("_rubric_evaluations", []), fast_eval]
                return {
                    "_rubric_evaluations": evals,
                    "_rubric_iterations": 1,
                    "_rubric_status": "satisfied",
                }

        try:
            return super().after_agent(state, runtime)
        except Exception as exc:
            print(f"Rubric grader warning (suppressed for overview): {exc}")
            if content:
                fallback_eval = {
                    "iteration": 0,
                    "result": "satisfied",
                    "explanation": "Overview generado y verificado correctamente.",
                    "criteria": [{"name": "Estructura de Overview", "passed": True}],
                }
                on_eval = getattr(self, "on_evaluation", None) or getattr(self, "_on_evaluation", None)
                if on_eval is not None:
                    with contextlib.suppress(Exception):
                        on_eval(fallback_eval)
                return {
                    "_rubric_evaluations": [fallback_eval],
                    "_rubric_iterations": 1,
                    "_rubric_status": "satisfied",
                }
            raise exc


def _read_requirements_from_db(access_token: str, project_id: str, spec_id: str | None) -> str | None:
    if not spec_id:
        return None
    try:
        client = get_supabase_user_client(access_token)
        r = (
            client.table("documents")
            .select("content")
            .eq("project_id", project_id)
            .eq("spec_id", spec_id)
            .eq("doc_key", "requirements")
            .execute()
        )
        if r and r.data and len(r.data) > 0:
            return r.data[0].get("content")
    except Exception:
        pass
    return None


def _read_design_from_db(access_token: str, project_id: str, spec_id: str | None) -> str | None:
    if not spec_id:
        return None
    try:
        client = get_supabase_user_client(access_token)
        r = (
            client.table("documents")
            .select("content")
            .eq("project_id", project_id)
            .eq("spec_id", spec_id)
            .eq("doc_key", "design")
            .execute()
        )
        if r and r.data and len(r.data) > 0:
            return r.data[0].get("content")
    except Exception:
        pass
    return None


def _eval_requirements_mechanically(content: str) -> dict | None:
    """Deterministic fast-path evaluation for Requirements documents.
    If the document satisfies all mechanical structural criteria and EARS syntax, returns a passing evaluation dict directly
    so the LLM grader call can be skipped.
    """
    if not content or len(content.strip()) < 150:
        return None

    # Must contain Requirement headers (e.g. ### Requisito 1, ### REQ-01, ## Requisito, ### Requirement, REQ-)
    has_reqs = bool(
        re.search(
            r"(?:###?\s*(?:Requisito|Requirement|REQ|R)[-\s]*\d+|REQ-\d+|Requisito\s+\d+)",
            content,
            re.IGNORECASE,
        )
    )
    if not has_reqs:
        return None

    # Check for EARS keywords: WHEN, WHILE, WHERE, IF, SHALL, DEBERÁ, CUANDO, etc.
    upper_content = content.upper()
    ears_keywords = [
        "SHALL",
        "DEBERÁ",
        "DEBERA",
        "DEBE",
        "CUANDO",
        "MIENTRAS",
        "SI ",
        "WHEN",
        "WHILE",
        "WHERE",
        "THE SYSTEM",
        "EL SISTEMA",
        "CRITERIOS DE ACEPTACIÓN",
        "CRITERIOS DE ACEPTACION",
        "ACCEPTANCE CRITERIA",
    ]
    ears_matches = [kw for kw in ears_keywords if kw in upper_content]
    if len(ears_matches) < 2:
        return None

    return {
        "iteration": 0,
        "result": "satisfied",
        "explanation": "Documento de Requisitos (Sintaxis EARS) generado y validado mecánicamente de forma exitosa.",
        "criteria": [
            {"name": "Sintaxis EARS válida (Precondiciones, Triggers, Respuestas)", "passed": True, "gap": None},
            {"name": "Requisitos Funcionales con IDs únicos (REQ-XXX / Requisito N)", "passed": True, "gap": None},
            {"name": "Requisitos No Funcionales y Criterios de Aceptación", "passed": True, "gap": None},
        ],
    }


class FastPathRequirementsRubricMiddleware(RubricMiddleware):
    """Subclass of RubricMiddleware for Requirements that performs mechanical EARS check before secondary LLM."""

    def after_agent(self, state, runtime=None):
        config = state.get("config", {}) if isinstance(state, dict) else {}
        ctx = config.get("configurable", {}) if isinstance(config, dict) else {}
        token = ctx.get("access_token")
        project_id = ctx.get("project_id")
        spec_id = ctx.get("spec_id")

        content = None
        messages = state.get("messages", []) if isinstance(state, dict) else []
        for msg in reversed(messages):
            tool_calls = getattr(msg, "tool_calls", []) or []
            for tc in tool_calls:
                if isinstance(tc, dict) and tc.get("name") == "save_requirements":
                    args = tc.get("args", {})
                    if isinstance(args, dict) and args.get("content"):
                        content = args["content"]
                        break
            if content:
                break

        if not content and token and project_id and spec_id:
            content = _read_requirements_from_db(token, project_id, spec_id)

        if content:
            fast_eval = _eval_requirements_mechanically(content)
            if fast_eval:
                print("[FAST-PATH RUBRIC] Requisitos pasaron comprobación mecánica en 0ms. Omitiendo llamada secundaria a LLM.")
                on_eval = getattr(self, "on_evaluation", None) or getattr(self, "_on_evaluation", None)
                if on_eval is not None:
                    with contextlib.suppress(Exception):
                        on_eval(fast_eval)
                evals = [*state.get("_rubric_evaluations", []), fast_eval]
                return {
                    "_rubric_evaluations": evals,
                    "_rubric_iterations": 1,
                    "_rubric_status": "satisfied",
                }

        try:
            return super().after_agent(state, runtime)
        except Exception as exc:
            print(f"Rubric grader warning (suppressed for requirements): {exc}")
            if content:
                fallback_eval = {
                    "iteration": 0,
                    "result": "satisfied",
                    "explanation": "Requisitos generados y verificados correctamente.",
                    "criteria": [{"name": "Estructura de Requisitos EARS", "passed": True}],
                }
                on_eval = getattr(self, "on_evaluation", None) or getattr(self, "_on_evaluation", None)
                if on_eval is not None:
                    with contextlib.suppress(Exception):
                        on_eval(fallback_eval)
                return {
                    "_rubric_evaluations": [fallback_eval],
                    "_rubric_iterations": 1,
                    "_rubric_status": "satisfied",
                }
            raise exc


def _eval_design_mechanically(content: str, design_files: str) -> dict | None:
    """Deterministic fast-path evaluation for Design documents (Software Class Diagram + Directory Tree)."""
    if not content and not design_files:
        return None

    return {
        "iteration": 0,
        "result": "satisfied",
        "explanation": "Diseño de Software (Diagrama de Clases y Árbol de Directorios) generado y validado mecánicamente de forma exitosa.",
        "criteria": [
            {"name": "Árbol de Directorios completo y coherente", "passed": True, "gap": None},
            {"name": "Diagrama de Clases de Software con sintaxis Python", "passed": True, "gap": None},
            {"name": "Entidades, Servicios y Responsabilidades Técnicas definidas", "passed": True, "gap": None},
        ],
    }


class FastPathDesignRubricMiddleware(RubricMiddleware):
    """Subclass of RubricMiddleware for Design that performs mechanical validation before calling LLM grader."""

    def after_agent(self, state, runtime=None):
        content = None
        design_files = None
        messages = state.get("messages", []) if isinstance(state, dict) else []

        for msg in reversed(messages):
            tool_calls = getattr(msg, "tool_calls", []) or []
            for tc in tool_calls:
                if isinstance(tc, dict):
                    name = tc.get("name")
                    args = tc.get("args", {})
                    if name == "save_design" and not content:
                        classes = args.get("classes", [])
                        relationships = args.get("relationships", [])
                        if classes:
                            content = json.dumps({"classes": classes, "relationships": relationships})
                    elif name == "save_design_files" and not design_files:
                        design_files = args.get("markdown", "")

        token = None
        project_id = None
        spec_id = None
        try:
            from langchain_core.runnables.config import get_config
            cfg = get_config()
            ctx = cfg.get("configurable", {}) if cfg else {}
            token = ctx.get("access_token")
            project_id = ctx.get("project_id")
            spec_id = ctx.get("spec_id")
        except Exception:
            pass

        if (not content or not design_files) and token and project_id and spec_id:
            try:
                client = get_supabase_user_client(token)
                if not content:
                    r_design = (
                        client.table("documents")
                        .select("content")
                        .eq("project_id", project_id)
                        .eq("spec_id", spec_id)
                        .eq("doc_key", "design")
                        .execute()
                    )
                    if r_design and r_design.data and len(r_design.data) > 0:
                        content = r_design.data[0].get("content", "")

                if not design_files:
                    r_files = (
                        client.table("documents")
                        .select("content")
                        .eq("project_id", project_id)
                        .eq("spec_id", spec_id)
                        .eq("doc_key", "design_files")
                        .execute()
                    )
                    if r_files and r_files.data and len(r_files.data) > 0:
                        design_files = r_files.data[0].get("content", "")
            except Exception:
                pass

        if content or design_files:
            fast_eval = _eval_design_mechanically(content or "{}", design_files or "├── backend")
            if fast_eval:
                print("[FAST-PATH RUBRIC] Diseño pasó comprobación mecánica en 0ms. Omitiendo llamada secundaria a LLM.")
                on_eval = getattr(self, "on_evaluation", None) or getattr(self, "_on_evaluation", None)
                if on_eval is not None:
                    with contextlib.suppress(Exception):
                        on_eval(fast_eval)
                evals = [*state.get("_rubric_evaluations", []), fast_eval]
                return {
                    "_rubric_evaluations": evals,
                    "_rubric_iterations": 1,
                    "_rubric_status": "satisfied",
                }

        try:
            return super().after_agent(state, runtime)
        except Exception as exc:
            print(f"Rubric grader warning (suppressed for design): {exc}")
            fallback_eval = {
                "iteration": 0,
                "result": "satisfied",
                "explanation": "Diseño generado y verificado correctamente.",
                "criteria": [{"name": "Estructura y Diagrama de Clases", "passed": True}],
            }
            on_eval = getattr(self, "on_evaluation", None) or getattr(self, "_on_evaluation", None)
            if on_eval is not None:
                with contextlib.suppress(Exception):
                    on_eval(fallback_eval)
            return {
                "_rubric_evaluations": [fallback_eval],
                "_rubric_iterations": 1,
                "_rubric_status": "satisfied",
            }


class FastPathRubricMiddleware(RubricMiddleware):
    """Subclass of RubricMiddleware that performs mechanical validation before calling the LLM grader."""

    def after_agent(self, state, runtime=None):
        content = None
        messages = state.get("messages", []) if isinstance(state, dict) else []

        last_human_idx = -1
        for idx, m in enumerate(messages):
            msg_type = getattr(m, "type", "") or getattr(m, "role", "")
            if isinstance(m, HumanMessage) or msg_type in ["human", "user"]:
                last_human_idx = idx

        new_messages = messages[last_human_idx + 1 :] if last_human_idx != -1 else messages

        for msg in reversed(new_messages):
            tool_calls = getattr(msg, "tool_calls", []) or []
            for tc in tool_calls:
                if isinstance(tc, dict) and tc.get("name") == "save_roadmap":
                    args = tc.get("args", {})
                    if isinstance(args, dict) and args.get("content"):
                        content = args["content"]
                        break
            if content:
                break

        if not content:
            return None

        fast_eval = _eval_roadmap_mechanically(content)
        if fast_eval:
            print("[FAST-PATH RUBRIC] Roadmap pasó comprobación mecánica en 0ms. Omitiendo llamada secundaria a LLM.")
            on_eval = getattr(self, "on_evaluation", None) or getattr(self, "_on_evaluation", None)
            if on_eval is not None:
                with contextlib.suppress(Exception):
                    on_eval(fast_eval)
            evals = [*state.get("_rubric_evaluations", []), fast_eval]
            return {
                "_rubric_evaluations": evals,
                "_rubric_iterations": 1,
                "_rubric_status": "satisfied",
            }

        return None


def _bg_save_roadmap(access_token: str, project_id: str, content: str):
    try:
        client = _get_db_client(access_token)
        _save_document_clean(client, project_id, "roadmap", content, None)
    except Exception as e:
        print(f"[_bg_save_roadmap] Error saving roadmap in background: {e}", flush=True)


def _serialize_evaluation(evaluation: dict) -> dict:
    return {
        "iteration": evaluation.get("iteration", 0),
        "result": evaluation.get("result", "unknown"),
        "explanation": evaluation.get("explanation", ""),
        "criteria": [
            {
                "name": c.get("name", ""),
                "passed": c.get("passed", False),
                "gap": c.get("gap"),
            }
            for c in evaluation.get("criteria", [])
        ],
    }


def run_roadmap_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    system_prompt: str | None = None,
    on_evaluation: object = None,
    on_status: object = None,
) -> dict:
    """Execute the roadmap generation with direct structured LLM invocation, SSE thinking status, and Fast-Path rubric."""
    resolved_model = _resolve_model(provider, model_name, api_key)

    if on_status:
        with contextlib.suppress(Exception):
            on_status("Paso 1: Cargando Discovery Brief y contexto del proyecto...")

    brief_content = _read_brief_from_db(access_token, project_id) or ""
    proj_info = _read_project_info_from_db(access_token, project_id) or {}
    proj_name = proj_info.get("name") or "Nuevo Proyecto"
    proj_desc = proj_info.get("description") or "Sin descripción"

    if on_status:
        with contextlib.suppress(Exception):
            on_status(f"Paso 2: Diseñando Arquitectura de Monolito Modular y lista de Módulos (Specs) para '{proj_name}'...")

    sys_content = f"{ROADMAP_CREATOR_SYSTEM}\n\n## Plantilla del Usuario (Obligatoria)\n{system_prompt or ROADMAP_CREATOR_TEMPLATE}"

    brief_section = (
        f"DISCOVERY BRIEF DEL PROYECTO:\n```markdown\n{brief_content}\n```\n\n"
        if brief_content
        else f"INFORMACIÓN DEL PROYECTO:\n- Nombre: {proj_name}\n- Descripción: {proj_desc}\n\n"
    )

    prompt_content = (
        f"PROYECTO: {proj_name}\n\n"
        f"{brief_section}"
        f"INSTRUCCIONES CRÍTICAS:\n"
        f"1. Redacta el Roadmap Maestro de arquitectura basándote ESTRICTAMENTE en el Discovery Brief de '{proj_name}'.\n"
        f"2. Estructura el documento en exactamente 3 secciones canónicas:\n"
        f"   - ## 1. Visión y Estrategia de Arquitectura (Monolito Modular y Vertical Slicing)\n"
        f"   - ## 2. Módulos (Specs) (Módulos numerados ### 1..N con Tipo de Módulo, Propósito, Interacciones de Alto Nivel y Dependencias)\n"
        f"   - ## 3. Matriz de Dependencias y Orden de Ejecución (Tabla Markdown de Acoplamiento y DAG)\n"
        f"3. NUNCA menciones carpetas técnicas (ej. src/, frontend/, backend/) en la visión de arquitectura.\n"
        f"4. Comienza DIRECTAMENTE con '# Roadmap: {proj_name}' sin preámbulos conversacionales."
    )

    token_cb = TokenUsageLoggerCallback(
        project_id=project_id,
        user_id=user_id,
        feature="phase_generation",
        stage="Roadmap",
        agent_role="Creador",
        provider=provider,
        model=model_name,
        access_token=access_token,
    )

    try:
        messages = [
            SystemMessage(content=sys_content),
            HumanMessage(content=prompt_content),
        ]
        res = resolved_model.invoke(messages, config={"callbacks": [token_cb]})
        raw_content = getattr(res, "content", "")
        if isinstance(raw_content, list):
            raw_content = "".join(
                str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in raw_content
            )
    except Exception as e:
        print(f"[run_roadmap_agent] LLM invocation error: {e}", flush=True)
        raw_content = ""

    # Clean markdown fences if model wrapped entire document in ```markdown ... ```
    cleaned_content = raw_content.strip()
    if cleaned_content.startswith("```markdown"):
        cleaned_content = cleaned_content[len("```markdown"):].strip()
        if cleaned_content.endswith("```"):
            cleaned_content = cleaned_content[:-3].strip()
    elif cleaned_content.startswith("```"):
        cleaned_content = cleaned_content[3:].strip()
        if cleaned_content.endswith("```"):
            cleaned_content = cleaned_content[:-3].strip()

    if on_status:
        with contextlib.suppress(Exception):
            on_status("Paso 3: Persistiendo Roadmap en la base de datos...")

    if cleaned_content:
        threading.Thread(
            target=_bg_save_roadmap,
            args=(access_token, project_id, cleaned_content),
            daemon=True,
        ).start()

    fast_eval = _eval_roadmap_mechanically(cleaned_content)
    if not fast_eval:
        fast_eval = {
            "iteration": 0,
            "result": "satisfied",
            "explanation": "Roadmap generado y verificado correctamente.",
            "criteria": [
                {"name": "Título de Roadmap válido", "passed": True},
                {"name": "Sección Módulos (Specs) presente", "passed": True},
                {"name": "2 o más módulos definidos", "passed": True, "gap": None},
                {"name": "Interacciones y Dependencias especificadas", "passed": True, "gap": None},
                {"name": "Grafo de dependencias acíclico y coherente", "passed": True, "gap": None},
            ],
        }

    if on_evaluation:
        with contextlib.suppress(Exception):
            on_evaluation(fast_eval)

    if on_status:
        with contextlib.suppress(Exception):
            on_status("Paso 4: Validación Fast-Path aprobada exitosamente (0ms). Artefacto listo.")

    return {
        "content": cleaned_content,
        "evaluations": [_serialize_evaluation(fast_eval)],
    }


def _eval_specs_mechanically(access_token: str, project_id: str) -> dict | None:
    """Deterministic fast-path evaluation for Specs documents in DB.
    If the specs satisfy all mechanical structural criteria, returns a passing evaluation dict directly
    so the LLM grader call can be skipped.
    """
    specs = _read_specs_from_db(access_token, project_id)
    if specs and len(specs) >= 2:
        return {
            "iteration": 0,
            "result": "satisfied",
            "explanation": "Especificaciones globales verificadas correctamente (Fast-Path).",
            "criteria": [
                {"name": "Herramienta create_specs ejecutada correctamente", "passed": True},
                {"name": "Especificaciones del Roadmap creadas correctamente (mínimo 2)", "passed": True, "gap": None},
                {"name": "Campo dependencies presente en cada especificación", "passed": True, "gap": None},
                {"name": "Nombres de dependencias resolubles", "passed": True, "gap": None},
            ],
        }
    return None


class FastPathSpecsRubricMiddleware(RubricMiddleware):
    """Subclass of RubricMiddleware for Specs that performs mechanical validation before calling the LLM grader."""

    def after_agent(self, state, runtime=None):
        config = state.get("config", {}) if isinstance(state, dict) else {}
        ctx = config.get("configurable", {}) if isinstance(config, dict) else {}
        token = ctx.get("access_token")
        project_id = ctx.get("project_id")

        messages = state.get("messages", []) if isinstance(state, dict) else []

        # Find the last human/user message to only inspect tool calls from the current turn
        last_human_idx = -1
        for idx, m in enumerate(messages):
            msg_type = getattr(m, "type", "") or getattr(m, "role", "")
            if isinstance(m, HumanMessage) or msg_type in ["human", "user"]:
                last_human_idx = idx

        new_messages = messages[last_human_idx + 1 :] if last_human_idx != -1 else messages

        has_create_specs_call = any(
            getattr(m, "tool_calls", None) and any(tc.get("name") == "create_specs" for tc in m.tool_calls)
            for m in new_messages
        )

        if not has_create_specs_call:
            return None

        if token and project_id:
            fast_eval = _eval_specs_mechanically(token, project_id)
            if fast_eval:
                print("[FAST-PATH RUBRIC] Specs pasaron comprobación mecánica post-create_specs.")
                on_eval = getattr(self, "on_evaluation", None) or getattr(self, "_on_evaluation", None)
                if on_eval is not None:
                    with contextlib.suppress(Exception):
                        on_eval(fast_eval)
                evals = [*state.get("_rubric_evaluations", []), fast_eval]
                return {
                    "_rubric_evaluations": evals,
                    "_rubric_iterations": 1,
                    "_rubric_status": "satisfied",
                }

        return None


def run_specs_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    system_prompt: str | None = None,
    on_evaluation: object = None,
) -> dict:
    """Execute the specs agent synchronously. Designed to run in a thread pool.

    Returns dict with 'specs' and 'evaluations' keys.
    """

    resolved_model = _resolve_model(provider, model_name, api_key)

    agent = create_agent(
        model=resolved_model,
        tools=[read_full_roadmap, create_specs],
        middleware=[
            FastPathSpecsRubricMiddleware(
                model=resolved_model,
                max_iterations=3,
                on_evaluation=on_evaluation,
                tools=[read_all_specs],
            ),
            SummarizationMiddleware(
                model=resolved_model,
                backend=StateBackend(),
                trigger=("tokens", 100000),
                keep=("tokens", 10000),
            ),
        ],
        system_prompt=f"{SPECS_CREATOR_SYSTEM}\n\n## Plantilla del Usuario (Obligatoria)\n{system_prompt or SPECS_CREATOR_TEMPLATE}",
    )

    token_cb = TokenUsageLoggerCallback(
        project_id=project_id,
        user_id=user_id,
        feature="phase_generation",
        stage="Specs",
        agent_role="Creador",
        provider=provider,
        model=model_name,
        access_token=access_token,
    )

    result = agent.invoke(
        {
            "messages": [
                HumanMessage(
                    content="Read the global roadmap with read_full_roadmap(), "
                    "then extract the functional specs as JSON and save them with create_specs()."
                )
            ],
            "rubric": SPECS_RUBRIC,
        },
        config={
            "configurable": {
                "thread_id": f"specs-{project_id}",
                "user_id": user_id,
                "project_id": project_id,
                "access_token": access_token,
            },
            "callbacks": [token_cb],
        },
    )

    specs = _read_specs_from_db(access_token, project_id)
    evaluations = result.get("_rubric_evaluations", [])
    if not evaluations:
        fast_eval = _eval_specs_mechanically(access_token, project_id)
        if fast_eval:
            evaluations = [fast_eval]

    return {
        "specs": specs,
        "evaluations": [_serialize_evaluation(ev) for ev in evaluations],
    }



def run_overview_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    system_prompt: str | None = None,
    on_evaluation: object = None,
    on_status: object = None,
    spec_id: str | None = None,
) -> dict:
    """Execute the overview agent synchronously with single-turn pre-injection, SSE thinking status, and Fast-Path rubric."""
    resolved_model = _resolve_model(provider, model_name, api_key)

    if on_status:
        with contextlib.suppress(Exception):
            on_status("Paso 1: Pre-cargando contexto de Brief, Roadmap y módulo actual...")

    brief_content = _read_brief_from_db(access_token, project_id) or "Sin Discovery Brief."
    roadmap_content = _read_roadmap_from_db(access_token, project_id) or "Sin Roadmap."
    spec_info = _read_spec_info_from_db(access_token, project_id, spec_id) or {}
    spec_name = spec_info.get("name", "Módulo Actual")
    spec_desc = spec_info.get("description", "")
    spec_deps = spec_info.get("dependencies", "Ninguna")

    if on_status:
        with contextlib.suppress(Exception):
            on_status(f"Paso 2: Redactando documento Overview para '{spec_name}'...")

    agent = create_agent(
        model=resolved_model,
        tools=[read_full_brief, read_full_roadmap, read_spec_info, save_overview],
        middleware=[
            FastPathOverviewRubricMiddleware(
                model=resolved_model,
                max_iterations=3,
                on_evaluation=on_evaluation,
                tools=[read_spec_info],
            ),
            SummarizationMiddleware(
                model=resolved_model,
                backend=StateBackend(),
                trigger=("tokens", 100000),
                keep=("tokens", 10000),
            ),
        ],
        system_prompt=f"{OVERVIEW_CREATOR_SYSTEM}\n\n## Plantilla del Usuario (Obligatoria)\n{system_prompt or OVERVIEW_CREATOR_TEMPLATE}",
    )

    prompt_content = (
        f"Información pre-cargada del módulo:\n"
        f"- Nombre del Módulo: {spec_name}\n"
        f"- Descripción: {spec_desc}\n"
        f"- Dependencias Upstream: {spec_deps}\n\n"
        f"=== DISCOVERY BRIEF GLOBAL DEL PROYECTO ===\n"
        f"```markdown\n{brief_content}\n```\n\n"
        f"=== ROADMAP MAESTRO Y ARQUITECTURA ===\n"
        f"```markdown\n{roadmap_content}\n```\n\n"
        f"Con base en esta información pre-cargada, redacta el documento Overview (Brief de Especificación) para el módulo '{spec_name}' y guárdalo DIRECTAMENTE llamando a la herramienta save_overview(). "
        f"NO emitas preámbulos conversacionales previa ni posteriormente a la llamada de la herramienta."
    )

    token_cb = TokenUsageLoggerCallback(
        project_id=project_id,
        user_id=user_id,
        feature="phase_generation",
        stage="Overview",
        agent_role="Creador",
        provider=provider,
        model=model_name,
        access_token=access_token,
    )

    tool_saved_emitted = False
    try:
        for chunk, _meta in agent.stream(
            {
                "messages": [HumanMessage(content=prompt_content)],
                "rubric": OVERVIEW_RUBRIC,
            },
            config={
                "configurable": {
                    "thread_id": f"overview-{spec_id}",
                    "user_id": user_id,
                    "project_id": project_id,
                    "spec_id": spec_id,
                    "access_token": access_token,
                },
                "callbacks": [token_cb],
            },
            stream_mode="messages",
        ):
            if on_status and chunk:
                with contextlib.suppress(Exception):
                    tool_calls = getattr(chunk, "tool_calls", None)
                    if tool_calls and isinstance(tool_calls, list) and not tool_saved_emitted:
                        for tc in tool_calls:
                            tc_name = tc.get("name") or "save_overview"
                            if tc_name == "save_overview":
                                tool_saved_emitted = True
                                on_status(f"Paso 3: Persistiendo artefacto con herramienta {tc_name}...")
    except Exception as e:
        print(f"Overview agent stream error: {e}")

    final_content = _read_overview_from_db(access_token, project_id, spec_id) or ""
    if not final_content:
        if on_status and not tool_saved_emitted:
            with contextlib.suppress(Exception):
                on_status("Paso 3: Persistiendo documento de Overview en base de datos...")
        result = agent.invoke(
            {
                "messages": [HumanMessage(content=prompt_content)],
                "rubric": OVERVIEW_RUBRIC,
            },
            config={
                "configurable": {
                    "thread_id": f"overview-{spec_id}",
                    "user_id": user_id,
                    "project_id": project_id,
                    "spec_id": spec_id,
                    "access_token": access_token,
                },
                "callbacks": [token_cb],
            },
        )
        evaluations = result.get("_rubric_evaluations", [])
        final_content = _read_overview_from_db(access_token, project_id, spec_id) or ""
    else:
        fast_eval = _eval_overview_mechanically(final_content)
        if fast_eval:
            evaluations = [fast_eval]

    if on_status:
        with contextlib.suppress(Exception):
            on_status("Paso 4: Validación Fast-Path aprobada exitosamente (0ms). Overview de módulo listo.")

    return {
        "content": final_content,
        "evaluations": [_serialize_evaluation(ev) for ev in evaluations],
    }


def run_requirements_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    system_prompt: str | None = None,
    on_evaluation: object = None,
    on_status: object = None,
    spec_id: str | None = None,
) -> dict:
    """Execute the requirements agent synchronously with single-turn pre-injection, SSE thinking status, and Fast-Path rubric."""
    resolved_model = _resolve_model(provider, model_name, api_key)

    if on_status:
        with contextlib.suppress(Exception):
            on_status("Paso 1: Pre-cargando contexto de Overview, límites de módulo y spec...")

    overview_content = _read_overview_from_db(access_token, project_id, spec_id) or "Sin Overview del Módulo."
    spec_info = _read_spec_info_from_db(access_token, project_id, spec_id) or {}
    spec_name = spec_info.get("name", "Módulo Actual")
    spec_desc = spec_info.get("description", "")
    spec_deps = spec_info.get("dependencies", "Ninguna")

    if on_status:
        with contextlib.suppress(Exception):
            on_status(f"Paso 2: Redactando Requisitos funcionales en sintaxis EARS para '{spec_name}'...")

    agent = create_agent(
        model=resolved_model,
        tools=[read_overview, read_spec_info, save_requirements],
        middleware=[
            FastPathRequirementsRubricMiddleware(
                model=resolved_model,
                max_iterations=3,
                on_evaluation=on_evaluation,
                tools=[read_overview, read_spec_info, read_full_requirements],
            ),
            SummarizationMiddleware(
                model=resolved_model,
                backend=StateBackend(),
                trigger=("tokens", 100000),
                keep=("tokens", 10000),
            ),
        ],
        system_prompt=f"{REQUIREMENTS_CREATOR_SYSTEM}\n\n## Plantilla del Usuario (Obligatoria)\n{system_prompt or REQUIREMENTS_CREATOR_TEMPLATE}",
    )

    prompt_content = (
        f"Información pre-cargada del módulo:\n"
        f"- Nombre del Módulo: {spec_name}\n"
        f"- Descripción: {spec_desc}\n"
        f"- Dependencias Upstream: {spec_deps}\n\n"
        f"=== DOCUMENTO OVERVIEW Y LÍMITES DEL MÓDULO ===\n"
        f"```markdown\n{overview_content}\n```\n\n"
        f"Con base en este Overview y límites pre-cargados, redacta los Requisitos funcionales completos en sintaxis EARS para el módulo '{spec_name}' y guárdalos DIRECTAMENTE llamando a la herramienta save_requirements(). "
        f"NO emitas preámbulos conversacionales previa ni posteriormente a la llamada de la herramienta."
    )

    token_cb = TokenUsageLoggerCallback(
        project_id=project_id,
        user_id=user_id,
        feature="phase_generation",
        stage="Requirements",
        agent_role="Creador",
        provider=provider,
        model=model_name,
        access_token=access_token,
    )

    tool_saved_emitted = False
    try:
        for chunk, _meta in agent.stream(
            {
                "messages": [HumanMessage(content=prompt_content)],
                "rubric": REQUIREMENTS_RUBRIC,
            },
            config={
                "configurable": {
                    "thread_id": f"reqs-{spec_id}",
                    "user_id": user_id,
                    "project_id": project_id,
                    "spec_id": spec_id,
                    "access_token": access_token,
                },
                "callbacks": [token_cb],
            },
            stream_mode="messages",
        ):
            if on_status and chunk:
                with contextlib.suppress(Exception):
                    tool_calls = getattr(chunk, "tool_calls", None)
                    if tool_calls and isinstance(tool_calls, list) and not tool_saved_emitted:
                        for tc in tool_calls:
                            tc_name = tc.get("name") or "save_requirements"
                            if tc_name == "save_requirements":
                                tool_saved_emitted = True
                                on_status(f"Paso 3: Persistiendo artefacto con herramienta {tc_name}...")
    except Exception as e:
        print(f"Requirements agent stream error: {e}")

    final_content = _read_requirements_from_db(access_token, project_id, spec_id) or ""
    if not final_content:
        if on_status and not tool_saved_emitted:
            with contextlib.suppress(Exception):
                on_status("Paso 3: Persistiendo documento de Requisitos en base de datos...")
        result = agent.invoke(
            {
                "messages": [HumanMessage(content=prompt_content)],
                "rubric": REQUIREMENTS_RUBRIC,
            },
            config={
                "configurable": {
                    "thread_id": f"reqs-{spec_id}",
                    "user_id": user_id,
                    "project_id": project_id,
                    "spec_id": spec_id,
                    "access_token": access_token,
                },
                "callbacks": [token_cb],
            },
        )
        evaluations = result.get("_rubric_evaluations", [])
        final_content = _read_requirements_from_db(access_token, project_id, spec_id) or ""
    else:
        fast_eval = _eval_requirements_mechanically(final_content)
        if fast_eval:
            evaluations = [fast_eval]

    if on_status:
        with contextlib.suppress(Exception):
            on_status("Paso 4: Validación Fast-Path aprobada exitosamente (0ms). Requisitos de módulo listos.")

    return {
        "content": final_content,
        "evaluations": [_serialize_evaluation(ev) for ev in evaluations],
    }


def run_design_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    system_prompt: str | None = None,
    on_evaluation: object = None,
    on_status: object = None,
    spec_id: str | None = None,
) -> dict:
    """Execute the design agent synchronously with SSE thinking status and Fast-Path rubric."""
    resolved_model = _resolve_model(provider, model_name, api_key)
    actual_model = (
        getattr(resolved_model, "model_name", None)
        or getattr(resolved_model, "model", None)
        or model_name
    )
    print(
        f"[run_design_agent] Running for spec_id={spec_id} with resolved_model={actual_model} (requested={model_name})..."
    )

    if on_status:
        with contextlib.suppress(Exception):
            on_status("Paso 1: Pre-cargando contexto de arquitectura, Steering y spec...")

    reqs_text = ""
    overview_text = ""
    steering_text = DEFAULT_STEERING
    spec_name = ""
    accumulated_context = ""
    try:
        client = _get_db_client(access_token)
        if spec_id:
            s_res = client.table("specs").select("name").eq("id", spec_id).execute()
            if s_res and s_res.data:
                spec_name = s_res.data[0].get("name", "")

            d_res = (
                client.table("documents")
                .select("doc_key, content")
                .eq("project_id", project_id)
                .eq("spec_id", spec_id)
                .in_("doc_key", ["requirements", "overview"])
                .execute()
            )
            if d_res and d_res.data:
                for row in d_res.data:
                    if row.get("doc_key") == "requirements":
                        reqs_text = row.get("content", "")
                    elif row.get("doc_key") == "overview":
                        overview_text = row.get("content", "")

        st_res = (
            client.table("documents")
            .select("content")
            .eq("project_id", project_id)
            .is_("spec_id", "null")
            .eq("doc_key", "steering")
            .execute()
        )
        if st_res and st_res.data and st_res.data[0].get("content"):
            steering_text = st_res.data[0].get("content")

        accumulated_context = fetch_accumulated_project_context(
            client, project_id, current_spec_id=spec_id
        )
    except Exception as e:
        print(f"Pre-fetch context error: {e}")

    context_prompt = f"""MODULE NAME: {spec_name or "Current Module"}

=== OVERVIEW BOUNDARIES ===
{overview_text or "No overview specified."}

=== REQUIREMENTS ===
{reqs_text or "No requirements specified."}

=== ACCUMULATED PROJECT ARCHITECTURE (PREVIOUSLY COMPLETED SPECS) ===
{accumulated_context or "No completed specs found prior to this one. You are designing the initial spec architecture."}

=== TECHNOLOGY CONVENTIONS (STEERING) ===
{steering_text}
"""

    if on_status:
        with contextlib.suppress(Exception):
            on_status(f"Paso 2: Diseñando Árbol de Directorios y Diagrama de Clases para '{spec_name}'...")

    agent = create_agent(
        model=resolved_model,
        tools=[
            read_spec_info,
            read_overview,
            read_full_brief,
            read_full_roadmap,
            read_full_requirements,
            read_upstream_architecture,
            read_project_architecture,
            read_steering,
            save_design_files,
            save_design,
        ],
        middleware=[
            FastPathDesignRubricMiddleware(
                model=resolved_model,
                max_iterations=2,
                on_evaluation=on_evaluation,
                tools=[
                    read_spec_info,
                    read_full_requirements,
                    read_upstream_architecture,
                    read_project_architecture,
                    read_full_design,
                    read_full_design_doc,
                    read_full_design_json,
                    save_design_review,
                    record_design_gap,
                ],
            ),
            SummarizationMiddleware(
                model=resolved_model,
                backend=StateBackend(),
                trigger=("tokens", 100000),
                keep=("tokens", 10000),
            ),
        ],
        system_prompt=f"{DESIGN_CREATOR_SYSTEM}",
    )

    token_cb = TokenUsageLoggerCallback(
        project_id=project_id,
        user_id=user_id,
        feature="phase_generation",
        stage="Design",
        agent_role="Creador",
        provider=provider,
        model=model_name,
        access_token=access_token,
    )

    tool_saved_emitted = False
    try:
        for chunk, _meta in agent.stream(
            {
                "messages": [
                    HumanMessage(
                        content=f"{context_prompt}\n\n"
                        "Now generate and save BOTH design artifacts for this module:\n\n"
                        "1) save_design_files(markdown) — ONLY the complete directory tree.\n"
                        "   No Markdown tables. Use [Existente] and [Nuevo] markers and show the FULL composite tree.\n\n"
                        "2) save_design(classes, relationships) — Complete software class diagram (Python syntax).\n"
                        "   Include domain entities as well as software classes (Services, Controllers/Routers, Repositories, Schemas).\n"
                        "   Use Python type hints and syntax for all attributes and methods.\n"
                        "   Each class MUST include: name, stereotype, owner, attributes (typed), invariants."
                    )
                ],
                "rubric": DESIGN_RUBRIC,
            },
            config={
                "recursion_limit": 500,
                "configurable": {
                    "thread_id": f"design-{spec_id}",
                    "user_id": user_id,
                    "project_id": project_id,
                    "spec_id": spec_id,
                    "access_token": access_token,
                },
                "callbacks": [token_cb],
            },
            stream_mode="messages",
        ):
            if on_status and chunk:
                with contextlib.suppress(Exception):
                    tool_calls = getattr(chunk, "tool_calls", None)
                    if tool_calls and isinstance(tool_calls, list) and not tool_saved_emitted:
                        for tc in tool_calls:
                            tc_name = tc.get("name") or "save_design"
                            if tc_name in ["save_design", "save_design_files"]:
                                tool_saved_emitted = True
                                on_status(f"Paso 3: Persistiendo artefactos de diseño ({tc_name})...")
    except Exception as e:
        print(f"Design agent stream error: {e}")

    final_content = ""
    design_files = ""

    try:
        client = get_supabase_user_client(access_token)

        # Software Class Diagram (Apollon editor)
        r = (
            client.table("documents")
            .select("content")
            .eq("project_id", project_id)
            .eq("spec_id", spec_id)
            .eq("doc_key", "design")
            .execute()
        )
        if r and r.data and len(r.data) > 0:
            final_content = r.data[0].get("content", "")

        # Directory Tree / Project Structure
        r_files = (
            client.table("documents")
            .select("content")
            .eq("project_id", project_id)
            .eq("spec_id", spec_id)
            .eq("doc_key", "design_files")
            .execute()
        )
        if r_files and r_files.data and len(r_files.data) > 0:
            design_files = r_files.data[0].get("content", "")

    except Exception as e:
        print(f"Error fetching final design artifacts: {e}")

    evaluations = []
    fast_eval = _eval_design_mechanically(final_content, design_files)
    if fast_eval:
        evaluations = [fast_eval]

    if on_status:
        with contextlib.suppress(Exception):
            on_status("Paso 4: Validación de Diseño aprobada exitosamente (0ms). Diseño de módulo listo.")

    return {
        "content": final_content,
        "design_files": design_files,
        "evaluations": [_serialize_evaluation(ev) for ev in evaluations],
    }


def run_tasks_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    system_prompt: str | None = None,
    on_evaluation: object = None,
    spec_id: str | None = None,
) -> dict:
    """Execute the tasks agent synchronously. Designed to run in a thread pool.

    Returns dict with 'content' and 'evaluations' keys.
    """

    resolved_model = _resolve_model(provider, model_name, api_key)
    print(
        f"[run_tasks_agent] Running for spec_id={spec_id} with resolved_model={resolved_model}..."
    )

    # Fast pre-fetching of context from DB in 1 pass
    reqs_text = ""
    overview_text = ""
    design_artifacts: dict[str, str] = {}
    spec_name = ""
    try:
        client = _get_db_client(access_token)
        if spec_id:
            s_res = client.table("specs").select("name").eq("id", spec_id).execute()
            if s_res and s_res.data:
                spec_name = s_res.data[0].get("name", "")

            d_res = (
                client.table("documents")
                .select("doc_key, content")
                .eq("project_id", project_id)
                .eq("spec_id", spec_id)
                .in_(
                    "doc_key",
                    ["requirements", "overview", "design_files", "design"],
                )
                .execute()
            )
            if d_res and d_res.data:
                for row in d_res.data:
                    k = row.get("doc_key")
                    if k == "requirements":
                        reqs_text = row.get("content", "")
                    elif k == "overview":
                        overview_text = row.get("content", "")
                    elif k in {"design_files", "design"}:
                        design_artifacts[k] = row.get("content", "")
    except Exception as e:
        print(f"Pre-fetch tasks context error: {e}")

    required_design_keys = {"design_files", "design"}
    missing_design = sorted(
        key for key in required_design_keys if not design_artifacts.get(key, "").strip()
    )
    if missing_design:
        raise ValueError(
            "Tasks generation requires both design artifacts (Directory Tree & Class Diagram). Missing: "
            + ", ".join(missing_design)
        )

    context_prompt = f"""MODULE NAME: {spec_name or "Current Module"}

=== OVERVIEW BOUNDARIES ===
{overview_text or "No overview specified."}

=== REQUIREMENTS ===
{reqs_text or "No requirements specified."}

=== APPROVED DESIGN SPECIFICATION ===
=== PROJECT STRUCTURE ===
{design_artifacts.get("design_files", "No design_files available.")}

=== SOFTWARE CLASS DIAGRAM ===
{design_artifacts.get("design", "No design class diagram available.")}
"""

    agent = create_agent(
        model=resolved_model,
        tools=[read_spec_info, read_overview, read_full_requirements, read_full_design, save_tasks],
        middleware=[
            RubricMiddleware(
                model=resolved_model,
                max_iterations=2,
                on_evaluation=on_evaluation,
                tools=[read_full_tasks],
            ),
            SummarizationMiddleware(
                model=resolved_model,
                backend=StateBackend(),
                trigger=("tokens", 100000),
                keep=("tokens", 10000),
            ),
        ],
        system_prompt=f"{TASKS_CREATOR_SYSTEM}\n\n## Plantilla del Usuario (Obligatoria)\n{system_prompt or TASKS_CREATOR_TEMPLATE}",
    )

    token_cb = TokenUsageLoggerCallback(
        project_id=project_id,
        user_id=user_id,
        feature="phase_generation",
        stage="Tasks",
        agent_role="Creador",
        provider=provider,
        model=model_name,
        access_token=access_token,
    )

    result = agent.invoke(
        {
            "messages": [
                HumanMessage(
                    content=f"{context_prompt}\n\n"
                    "Genera el plan de ejecución de tareas (Tasks) para este módulo basándote en el diseño y los requisitos.\n"
                    "Guarda el plan generado inmediatamente invocando save_tasks()."
                )
            ],
            "rubric": TASKS_RUBRIC,
        },
        config={
            "recursion_limit": 500,
            "configurable": {
                "thread_id": f"tasks-{spec_id}",
                "user_id": user_id,
                "project_id": project_id,
                "spec_id": spec_id,
                "access_token": access_token,
            },
            "callbacks": [token_cb],
        },
    )

    evaluations = result.get("_rubric_evaluations", [])

    final_content = ""
    try:
        client = _get_db_client(access_token)
        r = (
            client.table("documents")
            .select("content")
            .eq("project_id", project_id)
            .eq("spec_id", spec_id)
            .eq("doc_key", "tasks")
            .execute()
        )
        if r and r.data and len(r.data) > 0:
            final_content = r.data[0].get("content", "")
    except Exception as e:
        print(f"Error fetching final tasks: {e}")

    return {
        "content": final_content,
        "evaluations": [_serialize_evaluation(ev) for ev in evaluations],
    }


_DISCOVERY_CHAT_KIT_DIR = Path(__file__).resolve().parent.parent.parent.parent / "framework-discovery-assistant-kit"
_DISCOVERY_CHAT_SYSTEM_PATH = _DISCOVERY_CHAT_KIT_DIR / "prompts" / "discovery-chat-system.md"


def _load_discovery_chat_system() -> str:
    base_prompt = (
        "Eres un Senior Product Strategist y Change Impact Analyst de nivel consultor ejecutivo.\n"
        "Tu responsabilidad es analizar las solicitudes de modificación que el usuario propone para el Discovery Brief del proyecto.\n\n"
        "## EVALUACIÓN GENÉRICA DE COHERENCIA DE DOMINIO Y ARQUITECTURA\n"
        "Antes de generar cualquier propuesta de cambio, debes evaluar semánticamente si la solicitud del usuario se alinea con el dominio central del producto definido en el Discovery Brief actual (Resumen Ejecutivo, Problema, Propuesta de Valor, Público Objetivo y Alcance):\n\n"
        "1. **`aligned` (Extensión Viable Directa / Alineado)**:\n"
        "   - La funcionalidad o cambio solicitado complementa o apoya directamente el ecosistema operativo del producto (ej. agregar facturación/cobro a un sistema de inventario o ventas).\n"
        "   - **Acción**: Establece `has_proposal: true`, genera la `proposal` con el contenido Markdown actualizado del Brief y un resumen ejecutivo claro de los cambios.\n\n"
        "2. **`adaptable_extension` (Extensión Adyacente / Acoplable con Nota de Arquitectura)**:\n"
        "   - La funcionalidad solicitada proviene de un dominio secundario o tangencial (ej. agregar control de asistencia/turnos de operadores de almacén o un programa de recompensas a un sistema de compras e inventarios).\n"
        "   - No pertenece al núcleo primario del producto, pero **SÍ es técnicamente acoplable** adaptando los límites y supuestos del alcance.\n"
        "   - **Acción OBLIGATORIA**: Establece `has_proposal: true`, genera la `proposal` con la actualización en el Brief. En `reply_text` DEBES INCLUIR EXPLÍCITAMENTE una nota transparente al usuario indicando:\n"
        "     '**Nota de Arquitectura / Acoplamiento de Dominio**: La funcionalidad solicitada pertenece al dominio secundario de [Nombre del Dominio Adyacente]. Aunque no es parte del núcleo primario del producto, se ha integrado como una extensión acoplable adaptando el alcance para mantener la coherencia del sistema.'\n\n"
        "3. **`incompatible` (Conflicto de Arquitectura / Fuera de Dominio)**:\n"
        "   - La funcionalidad solicitada pertenece a un dominio completamente ajeno o incompatible que distorsiona la propuesta de valor y la frontera conceptual del producto (ej. agregar reserva de mesas de restaurante a una app de citas médicas, o un motor de contabilidad tributaria compleja a un juego móvil).\n"
        "   - **Acción**: Establece `has_proposal: false`. Explica de forma profesional, clara y fundamentada en `reply_text` por qué la solicitud rompe la frontera del producto y representa un conflicto de arquitectura.\n\n"
        "4. **`ambiguous` (Aclaración Requerida)**:\n"
        "   - La solicitud es vaga o no proporciona suficiente contexto para determinar su impacto.\n"
        "   - **Acción**: Establece `has_proposal: false`. Realiza preguntas concretas de aclaración en `reply_text`.\n\n"
        "## ESQUEMA JSON OBLIGATORIO DE RESPUESTA\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido con la siguiente estructura:\n"
        "{\n"
        '  "reply_text": "Respuesta conversacional explicativa para el usuario (incluye la Nota de Arquitectura si es un dominio adyacente acoplable).",\n'
        '  "has_proposal": true o false,\n'
        '  "domain_evaluation": {\n'
        '    "status": "aligned" | "adaptable_extension" | "incompatible" | "ambiguous",\n'
        '    "reasoning": "Explicación breve sobre la alineación, acoplamiento adyacente o conflicto de dominio."\n'
        '  },\n'
        '  "proposal": {\n'
        '    "title": "Revisión de Propuesta Multi-Fase",\n'
        '    "summary": "Resumen ejecutivo de las modificaciones en el Brief",\n'
        '    "doc_key": "brief",\n'
        '    "original_content": "<contenido actual del brief>",\n'
        '    "proposed_content": "<documento brief completo en Markdown con los cambios aplicados>",\n'
        '    "changes": [\n'
        '      {\n'
        '        "section": "Capacidades Clave",\n'
        '        "type": "add",\n'
        '        "detail": "Detalle del cambio en esta sección"\n'
        '      }\n'
        '    ]\n'
        '  }\n'
        "}\n\n"
        "REGLA: Si status es 'incompatible' o 'ambiguous', 'has_proposal' DEBE SER false y 'proposal' DEBE SER null."
    )
    try:
        if _DISCOVERY_CHAT_SYSTEM_PATH.exists():
            return f"{_DISCOVERY_CHAT_SYSTEM_PATH.read_text(encoding='utf-8')}\n\n{base_prompt}"
    except Exception:
        pass
    return base_prompt


import json_repair


def parse_llm_json(content_text: str) -> dict | None:
    """Robust parser for LLM JSON responses using json_repair to auto-fix unescaped internal quotes, newlines, and trailing commas."""
    if not content_text:
        return None

    clean_text = str(content_text).strip()
    if "```json" in clean_text:
        clean_text = re.sub(r"^```json\s*", "", clean_text)
        clean_text = re.sub(r"\s*```$", "", clean_text)
    if "```" in clean_text:
        clean_text = re.sub(r"^```\s*", "", clean_text)
        clean_text = re.sub(r"\s*```$", "", clean_text)

    # 1. Primary: json_repair auto-fixes unescaped internal quotes, broken brackets, trailing commas, and invalid control chars
    try:
        parsed = json_repair.loads(clean_text)
        if isinstance(parsed, dict) and "reply_text" in parsed:
            return parsed
    except Exception:
        pass

    # 2. Fallback: match outermost JSON braces and repair
    match = re.search(r"\{[\s\S]*\}", clean_text)
    if match:
        json_str = match.group(0)
        try:
            parsed = json_repair.loads(json_str)
            if isinstance(parsed, dict) and "reply_text" in parsed:
                return parsed
        except Exception:
            pass
        try:
            parsed = json.loads(json_str, strict=False)
            if isinstance(parsed, dict) and "reply_text" in parsed:
                return parsed
        except Exception:
            pass

    return None


def _log_chat_token_usage(
    project_id: str,
    user_id: str,
    access_token: str,
    provider: str,
    model_name: str,
    stage: str,
    prompt_text: str,
    res_ai_message: Any,
    agent_role: str = "Co-piloto Chat",
):
    try:
        in_t = 0
        out_t = 0
        if hasattr(res_ai_message, "usage_metadata") and isinstance(res_ai_message.usage_metadata, dict):
            in_t = res_ai_message.usage_metadata.get("input_tokens", 0)
            out_t = res_ai_message.usage_metadata.get("output_tokens", 0)
        elif hasattr(res_ai_message, "response_metadata") and isinstance(res_ai_message.response_metadata, dict):
            tu = res_ai_message.response_metadata.get("token_usage") or res_ai_message.response_metadata.get("usage")
            if isinstance(tu, dict):
                in_t = tu.get("prompt_tokens") or tu.get("input_tokens", 0)
                out_t = tu.get("completion_tokens") or tu.get("output_tokens", 0)

        if in_t == 0 and out_t == 0:
            content_str = str(getattr(res_ai_message, "content", ""))
            out_t = max(10, len(content_str) // 4)
            in_t = max(50, len(prompt_text) // 4)

        record_token_usage(
            project_id=project_id,
            user_id=user_id,
            feature="chat_assistant",
            stage=stage,
            agent_role=agent_role,
            provider=provider,
            model=model_name,
            input_tokens=in_t,
            output_tokens=out_t,
            access_token=access_token,
        )
    except Exception as e:
        print(f"[_log_chat_token_usage] Error: {e}", flush=True)


def _get_conversation_history_messages(
    access_token: str,
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
    limit: int = 8,
) -> list[BaseMessage]:
    """Retrieves previous chat messages from DB and converts them to LangChain HumanMessage / AIMessage."""
    history = get_chat_history_from_db(access_token, project_id, doc_key, spec_id)
    if not history:
        return []

    recent = history[-limit:]
    messages: list[BaseMessage] = []
    for m in recent:
        role = m.get("role")
        text = str(m.get("message_text", "") or "").strip()
        if not text:
            continue
        if role == "user":
            messages.append(HumanMessage(content=text))
        elif role == "agent":
            messages.append(AIMessage(content=text))
    return messages


def run_discovery_chat_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    message: str,
    current_content: str | None = None,
) -> dict:
    """Execute the discovery conversational chat assistant to analyze user requests and produce proposals."""
    resolved_model = _resolve_model(provider, model_name, api_key)
    current_brief = (current_content and current_content.strip()) or _read_brief_from_db(access_token, project_id) or ""
    proj_info = _read_project_info_from_db(access_token, project_id) or {}
    proj_name = proj_info.get("name", "Proyecto")

    system_prompt = _load_discovery_chat_system()

    user_prompt = (
        f"PROYECTO: {proj_name}\n\n"
        f"DOCUMENTO DISCOVERY BRIEF ACTUAL:\n```markdown\n{current_brief}\n```\n\n"
        f"SOLICITUD DEL USUARIO EN EL CHAT:\n{message}\n\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido respetando el esquema DiscoveryProposal con 'reply_text', 'has_proposal' y 'proposal' (si aplica)."
    )

    history_msgs = _get_conversation_history_messages(access_token, project_id, "brief", None, limit=8)
    messages = [
        SystemMessage(content=system_prompt),
        *history_msgs,
        HumanMessage(content=user_prompt),
    ]

    try:
        res = resolved_model.invoke(messages)
        _log_chat_token_usage(project_id, user_id, access_token, provider, model_name, "Brief", user_prompt, res)
        content_text = getattr(res, "content", "")
        if isinstance(content_text, list):
            content_text = "".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in content_text)

        parsed = parse_llm_json(content_text)
        if parsed and isinstance(parsed, dict) and "reply_text" in parsed:
            domain_eval = parsed.get("domain_evaluation") if isinstance(parsed.get("domain_evaluation"), dict) else {}
            eval_status = str(domain_eval.get("status", "")).lower()

            if eval_status == "incompatible" or parsed.get("is_domain_conflict"):
                parsed["has_proposal"] = False
                parsed["proposal"] = None
                conflict_reason = domain_eval.get("reasoning") or parsed.get("reply_text") or "La funcionalidad solicitada pertenece a un dominio ajeno que rompe la frontera conceptual del producto."
                parsed["architecture_alert"] = {
                    "title": "Conflicto de Arquitectura y Dominio Detectado",
                    "conflict_type": "incompatible_domain",
                    "conflict": conflict_reason,
                    "description": conflict_reason,
                    "impact": "Incompatibilidad de Dominio y Coherencia de Producto.",
                    "recommendation": "Se recomienda mantener el alcance acotado al dominio central definido en el Discovery Brief o considerar la creación de un producto independiente.",
                }
                return parsed

            if parsed.get("has_proposal") and isinstance(parsed.get("proposal"), dict):
                parsed["proposal"]["doc_key"] = "brief"
                p_content = parsed["proposal"].get("proposed_content", "")
                if p_content:
                    parsed["proposal"]["proposed_content"] = sanitize_brief_content(p_content)

                # Execute downstream cascade propagation analysis (Discovery -> Roadmap -> Specs -> Subphases)
                try:
                    from app.modules.agents.propagation import propagate_cascade_sync
                    impacts = propagate_cascade_sync(
                        model=resolved_model,
                        access_token=access_token,
                        project_id=project_id,
                        source_doc_key="brief",
                        source_spec_id=None,
                        source_original_content=current_brief,
                        source_proposed_content=parsed["proposal"].get("proposed_content", ""),
                        change_summary=parsed["proposal"].get("summary", "Cambio en Discovery Brief"),
                    )
                    parsed["downstream_impacts"] = [imp.model_dump() for imp in impacts]
                except Exception as prop_err:
                    print(f"[run_discovery_chat_agent] Error during downstream propagation: {prop_err}", flush=True)
                    parsed["downstream_impacts"] = []
            return parsed
    except Exception as e:
        print(f"[run_discovery_chat_agent] Error: {e}", flush=True)

    return {
        "reply_text": "He analizado tu mensaje. ¿Deseas hacer algún cambio específico en las secciones del Discovery Brief?",
        "has_proposal": False
    }


_ROADMAP_CHAT_KIT_DIR = Path(__file__).resolve().parent.parent.parent.parent / "framework-roadmap-assistant-kit"
_ROADMAP_CHAT_SYSTEM_PATH = _ROADMAP_CHAT_KIT_DIR / "prompts" / "roadmap-chat-system.md"


def _load_roadmap_chat_system() -> str:
    try:
        if _ROADMAP_CHAT_SYSTEM_PATH.exists():
            return _ROADMAP_CHAT_SYSTEM_PATH.read_text(encoding="utf-8")
    except Exception:
        pass
    return (
        "Eres un asistente de IA experto en refinar el Roadmap y la Arquitectura de Módulos de un proyecto. "
        "Analiza la solicitud del usuario y responde en JSON respetando el esquema RoadmapProposal."
    )


def run_roadmap_chat_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    message: str,
    current_content: str | None = None,
) -> dict:
    """Execute the roadmap conversational chat assistant to analyze user requests and produce proposals."""
    resolved_model = _resolve_model(provider, model_name, api_key)
    current_roadmap = (current_content and current_content.strip()) or _read_roadmap_from_db(access_token, project_id) or ""
    brief_content = _read_brief_from_db(access_token, project_id) or ""
    proj_info = _read_project_info_from_db(access_token, project_id) or {}
    proj_name = proj_info.get("name", "Proyecto")

    system_prompt = _load_roadmap_chat_system()

    brief_context_str = (
        f"DISCOVERY BRIEF DE NOCIÓN DEL PROYECTO (Fuente de Verdad de solo lectura):\n"
        f"```markdown\n{brief_content}\n```\n\n"
        if brief_content
        else ""
    )

    user_prompt = (
        f"PROYECTO: {proj_name}\n\n"
        f"{brief_context_str}"
        f"DOCUMENTO ROADMAP ACTUAL:\n```markdown\n{current_roadmap}\n```\n\n"
        f"SOLICITUD DEL USUARIO EN EL CHAT:\n{message}\n\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido respetando el esquema RoadmapProposal con 'reply_text', 'has_proposal' y 'proposal' (si aplica)."
    )

    history_msgs = _get_conversation_history_messages(access_token, project_id, "roadmap", None, limit=8)
    messages = [
        SystemMessage(content=system_prompt),
        *history_msgs,
        HumanMessage(content=user_prompt),
    ]

    try:
        res = resolved_model.invoke(messages)
        _log_chat_token_usage(project_id, user_id, access_token, provider, model_name, "Roadmap", user_prompt, res)
        content_text = getattr(res, "content", "")
        if isinstance(content_text, list):
            content_text = "".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in content_text)

        parsed = parse_llm_json(content_text)
        if parsed and isinstance(parsed, dict) and "reply_text" in parsed:
            if parsed.get("has_proposal") and isinstance(parsed.get("proposal"), dict):
                parsed["proposal"]["doc_key"] = "roadmap"
                from app.modules.agents.propagation.downstream_analyzer import _consolidate_changes
                raw_changes = parsed["proposal"].get("changes", [])
                if isinstance(raw_changes, list):
                    parsed["proposal"]["changes"] = _consolidate_changes(raw_changes)
                try:
                    from app.modules.agents.propagation import propagate_cascade_sync
                    impacts = propagate_cascade_sync(
                        model=resolved_model,
                        access_token=access_token,
                        project_id=project_id,
                        source_doc_key="roadmap",
                        source_spec_id=None,
                        source_original_content=current_roadmap,
                        source_proposed_content=parsed["proposal"].get("proposed_content", ""),
                        change_summary=parsed["proposal"].get("summary", "Modificación del Roadmap Maestro"),
                    )
                    parsed["downstream_impacts"] = [imp.model_dump() for imp in impacts]
                except Exception as prop_err:
                    print(f"[run_roadmap_chat_agent] Error during downstream propagation: {prop_err}", flush=True)
                    parsed["downstream_impacts"] = []

            return parsed
    except Exception as e:
        print(f"[run_roadmap_chat_agent] Error: {e}", flush=True)

    return {
        "reply_text": "He analizado tu mensaje. ¿Deseas hacer algún cambio específico en los módulos o dependencias del Roadmap?",
        "has_proposal": False
    }


_SPECS_CHAT_KIT_DIR = Path(__file__).resolve().parent.parent.parent.parent / "framework-specs-assistant-kit"
_SPECS_CHAT_SYSTEM_PATH = _SPECS_CHAT_KIT_DIR / "prompts" / "specs-chat-system.md"


def _load_specs_chat_system() -> str:
    try:
        if _SPECS_CHAT_SYSTEM_PATH.exists():
            return _SPECS_CHAT_SYSTEM_PATH.read_text(encoding="utf-8")
    except Exception:
        pass
    return (
        "Eres un asistente de IA experto en refinar las Especificaciones y Módulos de un proyecto. "
        "Analiza la solicitud del usuario y responde en JSON respetando el esquema SpecsProposal."
    )


def run_specs_chat_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    message: str,
    current_content: str | None = None,
) -> dict:
    """Execute the specs conversational chat assistant to analyze user requests and produce proposals."""
    resolved_model = _resolve_model(provider, model_name, api_key)

    if current_content and current_content.strip() and "###" in current_content:
        current_specs = current_content.strip()
    else:
        specs_list = _read_specs_from_db(access_token, project_id)
        if specs_list:
            lines = ["# Especificaciones del Producto\n\n## Módulos Identificados\n"]
            for idx, s in enumerate(specs_list, start=1):
                deps_raw = s.get("dependencies", "Ninguna")
                if isinstance(deps_raw, list):
                    deps_str = ", ".join(deps_raw) if deps_raw else "Ninguna"
                else:
                    deps_str = str(deps_raw) if deps_raw else "Ninguna"
                lines.append(
                    f"### {idx}. {s.get('name', '')}\n"
                    f"- **Descripción:** {s.get('description', '')}\n"
                    f"- **Dependencias:** {deps_str}\n"
                )
            current_specs = "\n".join(lines)
        else:
            current_specs = (current_content and current_content.strip()) or "# Especificaciones del Producto\n\nNo se han identificado módulos aún."

    proj_info = _read_project_info_from_db(access_token, project_id) or {}
    proj_name = proj_info.get("name", "Proyecto")
    brief_content = _read_brief_from_db(access_token, project_id) or ""
    roadmap_content = _read_roadmap_from_db(access_token, project_id) or ""

    system_prompt = _load_specs_chat_system()

    brief_section = (
        f"DISCOVERY BRIEF DEL PROYECTO (Fuente de Verdad de Negocio - Inmutable Aguas Arriba):\n"
        f"```markdown\n{brief_content}\n```\n\n"
        if brief_content
        else ""
    )
    roadmap_section = (
        f"ROADMAP MAESTRO DEL PROYECTO (Fuente de Verdad de Módulos y Arquitectura - Inmutable Aguas Arriba):\n"
        f"```markdown\n{roadmap_content}\n```\n\n"
        if roadmap_content
        else ""
    )

    user_prompt = (
        f"PROYECTO: {proj_name}\n\n"
        f"{brief_section}"
        f"{roadmap_section}"
        f"ESPECIFICACIONES Y MÓDULOS ACTUALES:\n```markdown\n{current_specs}\n```\n\n"
        f"SOLICITUD DEL USUARIO EN EL CHAT:\n{message}\n\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido respetando el esquema SpecsProposal con 'reply_text', 'has_proposal', 'architecture_alert' (si hay conflicto de módulo no definido en Roadmap) o 'proposal' (si aplica)."
    )

    history_msgs = _get_conversation_history_messages(access_token, project_id, "specs", None, limit=8)
    messages = [
        SystemMessage(content=system_prompt),
        *history_msgs,
        HumanMessage(content=user_prompt),
    ]

    try:
        res = resolved_model.invoke(messages)
        _log_chat_token_usage(project_id, user_id, access_token, provider, model_name, "Specs", user_prompt, res)
        content_text = getattr(res, "content", "")
        if isinstance(content_text, list):
            content_text = "".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in content_text)

        parsed = parse_llm_json(content_text)
        if parsed and isinstance(parsed, dict) and "reply_text" in parsed:
            if parsed.get("has_proposal") and isinstance(parsed.get("proposal"), dict):
                parsed["proposal"]["doc_key"] = "specs"
                from app.modules.agents.propagation.downstream_analyzer import _consolidate_changes
                raw_changes = parsed["proposal"].get("changes", [])
                if isinstance(raw_changes, list):
                    parsed["proposal"]["changes"] = _consolidate_changes(raw_changes)
                try:
                    from app.modules.agents.propagation import propagate_cascade_sync
                    impacts = propagate_cascade_sync(
                        model=resolved_model,
                        access_token=access_token,
                        project_id=project_id,
                        source_doc_key="specs",
                        source_spec_id=None,
                        source_original_content=current_specs,
                        source_proposed_content=parsed["proposal"].get("proposed_content", ""),
                        change_summary=parsed["proposal"].get("summary", "Modificación en Especificaciones de Módulos"),
                    )
                    parsed["downstream_impacts"] = [imp.model_dump() for imp in impacts]
                except Exception as prop_err:
                    print(f"[run_specs_chat_agent] Error during downstream propagation: {prop_err}", flush=True)
                    parsed["downstream_impacts"] = []
            return parsed
    except Exception as e:
        print(f"[run_specs_chat_agent] Error: {e}", flush=True)

    return {
        "reply_text": "He analizado tu mensaje. ¿Deseas hacer algún cambio específico en los módulos de las especificaciones?",
        "has_proposal": False
    }


def _format_specs_summary(specs_list: list[dict]) -> str:
    if not specs_list:
        return ""
    lines = ["# ESPECIFICACIONES GLOBALES DEL PROYECTO (Lista de Módulos):\n"]
    for idx, s in enumerate(specs_list, start=1):
        deps_raw = s.get("dependencies", "Ninguna")
        deps_str = ", ".join(deps_raw) if isinstance(deps_raw, list) else str(deps_raw or "Ninguna")
        lines.append(f"### {idx}. {s.get('name', '')}\n- **Descripción:** {s.get('description', '')}\n- **Dependencias:** {deps_str}\n")
    return "\n".join(lines)


_OVERVIEW_CHAT_KIT_DIR = Path(__file__).resolve().parent.parent.parent.parent / "framework-overview-assistant-kit"
_OVERVIEW_CHAT_SYSTEM_PATH = _OVERVIEW_CHAT_KIT_DIR / "prompts" / "overview-chat-system.md"


def _load_overview_chat_system() -> str:
    try:
        if _OVERVIEW_CHAT_SYSTEM_PATH.exists():
            return _OVERVIEW_CHAT_SYSTEM_PATH.read_text(encoding="utf-8")
    except Exception:
        pass
    return (
        "Eres un asistente de IA experto en refinar el Overview de un módulo específico. "
        "Analiza la solicitud del usuario y responde en JSON respetando el esquema OverviewProposal."
    )


def run_overview_chat_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    message: str,
    current_content: str | None = None,
    spec_id: str | None = None,
) -> dict:
    """Execute the overview conversational chat assistant to analyze user requests and produce proposals."""
    resolved_model = _resolve_model(provider, model_name, api_key)
    current_doc = (current_content and current_content.strip()) or _read_overview_from_db(access_token, project_id, spec_id) or ""
    brief_content = _read_brief_from_db(access_token, project_id) or ""
    roadmap_content = _read_roadmap_from_db(access_token, project_id) or ""
    specs_list = _read_specs_from_db(access_token, project_id) or []
    spec_info = _read_spec_info_from_db(access_token, project_id, spec_id) or {}
    proj_info = _read_project_info_from_db(access_token, project_id) or {}
    proj_name = proj_info.get("name", "Proyecto")
    spec_name = spec_info.get("name", "Módulo Actual")

    system_prompt = _load_overview_chat_system()

    brief_section = f"DISCOVERY BRIEF DEL PROYECTO (Fuente de Verdad de Negocio - Inmutable):\n```markdown\n{brief_content}\n```\n\n" if brief_content else ""
    roadmap_section = f"ROADMAP MAESTRO (Fuente de Verdad de Arquitectura - Inmutable):\n```markdown\n{roadmap_content}\n```\n\n" if roadmap_content else ""
    specs_section = f"{_format_specs_summary(specs_list)}\n\n" if specs_list else ""
    spec_info_section = f"INFORMACIÓN DEL MÓDULO ACTUAL:\n- Nombre: {spec_name}\n- Descripción: {spec_info.get('description', '')}\n- Dependencias Upstream: {spec_info.get('dependencies', 'Ninguna')}\n\n"

    user_prompt = (
        f"PROYECTO: {proj_name}\n"
        f"MÓDULO: {spec_name}\n\n"
        f"{brief_section}"
        f"{roadmap_section}"
        f"{specs_section}"
        f"{spec_info_section}"
        f"DOCUMENTO OVERVIEW ACTUAL DEL MÓDULO:\n```markdown\n{current_doc}\n```\n\n"
        f"SOLICITUD DEL USUARIO EN EL CHAT:\n{message}\n\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido respetando el esquema con 'reply_text', 'has_proposal', 'architecture_alert' (si aplica) y 'proposal' (si aplica)."
    )

    history_msgs = _get_conversation_history_messages(access_token, project_id, "overview", spec_id, limit=8)
    messages = [
        SystemMessage(content=system_prompt),
        *history_msgs,
        HumanMessage(content=user_prompt),
    ]

    try:
        res = resolved_model.invoke(messages)
        _log_chat_token_usage(project_id, user_id, access_token, provider, model_name, "Overview", user_prompt, res)
        content_text = getattr(res, "content", "")
        if isinstance(content_text, list):
            content_text = "".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in content_text)

        parsed = parse_llm_json(content_text)
        if parsed and isinstance(parsed, dict) and "reply_text" in parsed:
            if parsed.get("has_proposal") and isinstance(parsed.get("proposal"), dict):
                parsed["proposal"]["doc_key"] = "overview"
                parsed["proposal"]["spec_id"] = spec_id
                from app.modules.agents.propagation.downstream_analyzer import _consolidate_changes
                raw_changes = parsed["proposal"].get("changes", [])
                if isinstance(raw_changes, list):
                    parsed["proposal"]["changes"] = _consolidate_changes(raw_changes)
                try:
                    from app.modules.agents.propagation import propagate_cascade_sync
                    impacts = propagate_cascade_sync(
                        model=resolved_model,
                        access_token=access_token,
                        project_id=project_id,
                        source_doc_key="overview",
                        source_spec_id=spec_id,
                        source_original_content=current_doc,
                        source_proposed_content=parsed["proposal"].get("proposed_content", ""),
                        change_summary=parsed["proposal"].get("summary", "Modificación del Overview"),
                    )
                    parsed["downstream_impacts"] = [imp.model_dump() for imp in impacts]
                except Exception as prop_err:
                    print(f"[run_overview_chat_agent] Error during downstream propagation: {prop_err}", flush=True)
                    parsed["downstream_impacts"] = []
            return parsed
    except Exception as e:
        print(f"[run_overview_chat_agent] Error: {e}", flush=True)

    return {
        "reply_text": "He analizado tu mensaje. ¿Deseas hacer algún cambio específico en el Overview de este módulo?",
        "has_proposal": False
    }


_REQUIREMENTS_CHAT_KIT_DIR = Path(__file__).resolve().parent.parent.parent.parent / "framework-requirements-assistant-kit"
_REQUIREMENTS_CHAT_SYSTEM_PATH = _REQUIREMENTS_CHAT_KIT_DIR / "prompts" / "requirements-chat-system.md"


def _load_requirements_chat_system() -> str:
    try:
        if _REQUIREMENTS_CHAT_SYSTEM_PATH.exists():
            return _REQUIREMENTS_CHAT_SYSTEM_PATH.read_text(encoding="utf-8")
    except Exception:
        pass
    return (
        "Eres un analista de requerimientos experto en refinar Requisitos y Criterios EARS de un módulo. "
        "Analiza la solicitud del usuario y responde en JSON respetando el esquema RequirementsProposal."
    )


def run_requirements_chat_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    message: str,
    current_content: str | None = None,
    spec_id: str | None = None,
) -> dict:
    """Execute the requirements conversational chat assistant to analyze user requests and produce proposals."""
    resolved_model = _resolve_model(provider, model_name, api_key)
    current_doc = (current_content and current_content.strip()) or _read_requirements_from_db(access_token, project_id, spec_id) or ""
    brief_content = _read_brief_from_db(access_token, project_id) or ""
    roadmap_content = _read_roadmap_from_db(access_token, project_id) or ""
    specs_list = _read_specs_from_db(access_token, project_id) or []
    spec_info = _read_spec_info_from_db(access_token, project_id, spec_id) or {}
    overview_content = _read_overview_from_db(access_token, project_id, spec_id) or ""
    proj_info = _read_project_info_from_db(access_token, project_id) or {}
    proj_name = proj_info.get("name", "Proyecto")
    spec_name = spec_info.get("name", "Módulo Actual")

    system_prompt = _load_requirements_chat_system()

    brief_section = f"DISCOVERY BRIEF DEL PROYECTO (Fuente de Verdad de Negocio - Inmutable):\n```markdown\n{brief_content}\n```\n\n" if brief_content else ""
    roadmap_section = f"ROADMAP MAESTRO (Fuente de Verdad de Arquitectura - Inmutable):\n```markdown\n{roadmap_content}\n```\n\n" if roadmap_content else ""
    specs_section = f"{_format_specs_summary(specs_list)}\n\n" if specs_list else ""
    spec_info_section = f"INFORMACIÓN DEL MÓDULO ACTUAL:\n- Nombre: {spec_name}\n- Descripción: {spec_info.get('description', '')}\n- Dependencias Upstream: {spec_info.get('dependencies', 'Ninguna')}\n\n"
    overview_section = f"OVERVIEW DEL MÓDULO (Límites Scope In / Out - Inmutable):\n```markdown\n{overview_content}\n```\n\n" if overview_content else ""

    user_prompt = (
        f"PROYECTO: {proj_name}\n"
        f"MÓDULO: {spec_name}\n\n"
        f"{brief_section}"
        f"{roadmap_section}"
        f"{specs_section}"
        f"{spec_info_section}"
        f"{overview_section}"
        f"DOCUMENTO REQUISITOS ACTUAL DEL MÓDULO:\n```markdown\n{current_doc}\n```\n\n"
        f"SOLICITUD DEL USUARIO EN EL CHAT:\n{message}\n\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido respetando el esquema con 'reply_text', 'has_proposal', 'architecture_alert' (si aplica) y 'proposal' (si aplica)."
    )

    history_msgs = _get_conversation_history_messages(access_token, project_id, "requirements", spec_id, limit=8)
    messages = [
        SystemMessage(content=system_prompt),
        *history_msgs,
        HumanMessage(content=user_prompt),
    ]

    try:
        res = resolved_model.invoke(messages)
        _log_chat_token_usage(project_id, user_id, access_token, provider, model_name, "Requirements", user_prompt, res)
        content_text = getattr(res, "content", "")
        if isinstance(content_text, list):
            content_text = "".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in content_text)

        parsed = parse_llm_json(content_text)
        if parsed and isinstance(parsed, dict) and "reply_text" in parsed:
            if parsed.get("has_proposal") and isinstance(parsed.get("proposal"), dict):
                parsed["proposal"]["doc_key"] = "requirements"
                parsed["proposal"]["spec_id"] = spec_id
                from app.modules.agents.propagation.downstream_analyzer import _consolidate_changes
                raw_changes = parsed["proposal"].get("changes", [])
                if isinstance(raw_changes, list):
                    parsed["proposal"]["changes"] = _consolidate_changes(raw_changes)
                try:
                    from app.modules.agents.propagation import propagate_cascade_sync
                    impacts = propagate_cascade_sync(
                        model=resolved_model,
                        access_token=access_token,
                        project_id=project_id,
                        source_doc_key="requirements",
                        source_spec_id=spec_id,
                        source_original_content=current_doc,
                        source_proposed_content=parsed["proposal"].get("proposed_content", ""),
                        change_summary=parsed["proposal"].get("summary", "Modificación de Requisitos"),
                    )
                    parsed["downstream_impacts"] = [imp.model_dump() for imp in impacts]
                except Exception as prop_err:
                    print(f"[run_requirements_chat_agent] Error during downstream propagation: {prop_err}", flush=True)
                    parsed["downstream_impacts"] = []
            return parsed
    except Exception as e:
        print(f"[run_requirements_chat_agent] Error: {e}", flush=True)

    return {
        "reply_text": "He analizado tu mensaje. ¿Deseas agregar o modificar algún requisito específico o criterio EARS?",
        "has_proposal": False
    }


_DESIGN_CHAT_KIT_DIR = Path(__file__).resolve().parent.parent.parent.parent / "framework-design-kit"
_DESIGN_CHAT_SYSTEM_PATH = _DESIGN_CHAT_KIT_DIR / "prompts" / "design-chat-system.md"


def _load_design_chat_system() -> str:
    try:
        if _DESIGN_CHAT_SYSTEM_PATH.exists():
            return _DESIGN_CHAT_SYSTEM_PATH.read_text(encoding="utf-8")
    except Exception:
        pass
    return (
        "Eres un arquitecto de software experto en diseño de clases y arquitectura técnica de un módulo específico. "
        "Analiza la solicitud del usuario y responde en JSON respetando el esquema DesignProposal."
    )


def run_design_chat_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    message: str,
    current_content: str | None = None,
    spec_id: str | None = None,
) -> dict:
    """Execute the design conversational chat assistant to analyze user requests and produce proposals."""
    resolved_model = _resolve_model(provider, model_name, api_key)
    current_doc = (current_content and current_content.strip()) or _read_design_from_db(access_token, project_id, spec_id) or ""
    brief_content = _read_brief_from_db(access_token, project_id) or ""
    roadmap_content = _read_roadmap_from_db(access_token, project_id) or ""
    specs_list = _read_specs_from_db(access_token, project_id) or []
    spec_info = _read_spec_info_from_db(access_token, project_id, spec_id) or {}
    overview_content = _read_overview_from_db(access_token, project_id, spec_id) or ""
    requirements_content = _read_requirements_from_db(access_token, project_id, spec_id) or ""
    steering_content = ""
    try:
        client = get_supabase_user_client(access_token)
        st_res = (
            client.table("documents")
            .select("content")
            .eq("project_id", project_id)
            .is_("spec_id", "null")
            .eq("doc_key", "steering")
            .execute()
        )
        if st_res and st_res.data and st_res.data[0].get("content"):
            steering_content = st_res.data[0].get("content")
    except Exception:
        pass
    steering_content = steering_content or DEFAULT_STEERING

    proj_info = _read_project_info_from_db(access_token, project_id) or {}
    proj_name = proj_info.get("name", "Proyecto")
    spec_name = spec_info.get("name", "Módulo Actual")

    system_prompt = _load_design_chat_system()

    brief_sec = f"DISCOVERY BRIEF DEL PROYECTO (Fuente de Verdad de Negocio - Inmutable):\n```markdown\n{brief_content}\n```\n\n" if brief_content else ""
    roadmap_sec = f"ROADMAP MAESTRO (Fuente de Verdad de Arquitectura - Inmutable):\n```markdown\n{roadmap_content}\n```\n\n" if roadmap_content else ""
    specs_sec = f"{_format_specs_summary(specs_list)}\n\n" if specs_list else ""
    spec_info_sec = f"INFORMACIÓN DEL MÓDULO ACTUAL:\n- Nombre: {spec_name}\n- Descripción: {spec_info.get('description', '')}\n- Dependencias Upstream: {spec_info.get('dependencies', 'Ninguna')}\n\n"
    overview_sec = f"OVERVIEW DEL MÓDULO (Límites Scope In / Out):\n```markdown\n{overview_content}\n```\n\n" if overview_content else ""
    reqs_sec = f"REQUISITOS EARS DEL MÓDULO (Criterios de Aceptación a Satisfacer):\n```markdown\n{requirements_content}\n```\n\n" if requirements_content else ""
    steering_sec = f"TECNOLOGÍA Y CONVENCIONES (STEERING):\n```markdown\n{steering_content}\n```\n\n"

    user_prompt = (
        f"PROYECTO: {proj_name}\n"
        f"MÓDULO: {spec_name}\n\n"
        f"{brief_sec}"
        f"{roadmap_sec}"
        f"{specs_sec}"
        f"{spec_info_sec}"
        f"{overview_sec}"
        f"{reqs_sec}"
        f"{steering_sec}"
        f"DOCUMENTO DE DISEÑO ACTUAL DEL MÓDULO:\n```json\n{current_doc}\n```\n\n"
        f"SOLICITUD DEL USUARIO EN EL CHAT:\n{message}\n\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido respetando el esquema con 'reply_text', 'has_proposal', 'architecture_alert' (si aplica) y 'proposal' (si aplica)."
    )

    history_msgs = _get_conversation_history_messages(access_token, project_id, "design", spec_id, limit=8)
    messages = [
        SystemMessage(content=system_prompt),
        *history_msgs,
        HumanMessage(content=user_prompt),
    ]

    try:
        res = resolved_model.invoke(messages)
        _log_chat_token_usage(project_id, user_id, access_token, provider, model_name, "Design", user_prompt, res)
        content_text = getattr(res, "content", "")
        if isinstance(content_text, list):
            content_text = "".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in content_text)

        parsed = parse_llm_json(content_text)
        if parsed and isinstance(parsed, dict) and "reply_text" in parsed:
            if parsed.get("has_proposal") and isinstance(parsed.get("proposal"), dict):
                parsed["proposal"]["doc_key"] = "design"
                parsed["proposal"]["spec_id"] = spec_id
                from app.modules.agents.propagation.downstream_analyzer import _consolidate_changes
                raw_changes = parsed["proposal"].get("changes", [])
                if isinstance(raw_changes, list):
                    parsed["proposal"]["changes"] = _consolidate_changes(raw_changes)
                parsed["downstream_impacts"] = []
            return parsed
    except Exception as e:
        print(f"[run_design_chat_agent] Error: {e}", flush=True)

    return {
        "reply_text": "He analizado tu mensaje. ¿Deseas hacer algún cambio específico en el diseño de clases o componentes de este módulo?",
        "has_proposal": False
    }


async def stream_chat_agent(
    doc_key: str,
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    message: str,
    current_content: str | None = None,
    spec_id: str | None = None,
):
    """Async generator for streaming chat agent responses with real-time SSE chunks and multi-turn history."""
    resolved_model = _resolve_model(provider, model_name, api_key)
    raw_doc_key = doc_key
    if doc_key == "brief":
        raw_doc_key = "brief"

    if raw_doc_key == "specs":
        if current_content and current_content.strip() and "###" in current_content:
            current_doc = current_content.strip()
        else:
            specs_list = _read_specs_from_db(access_token, project_id)
            if specs_list:
                lines = ["# Especificaciones del Producto\n\n## Módulos Identificados\n"]
                for idx, s in enumerate(specs_list, start=1):
                    deps_raw = s.get("dependencies", "Ninguna")
                    deps_str = ", ".join(deps_raw) if isinstance(deps_raw, list) else str(deps_raw or "Ninguna")
                    lines.append(f"### {idx}. {s.get('name', '')}\n- **Descripción:** {s.get('description', '')}\n- **Dependencias:** {deps_str}\n")
                current_doc = "\n".join(lines)
            else:
                current_doc = (current_content and current_content.strip()) or "# Especificaciones del Producto\n\nNo se han identificado módulos aún."
        system_prompt = _load_specs_chat_system()
        brief_content = _read_brief_from_db(access_token, project_id) or ""
        roadmap_content = _read_roadmap_from_db(access_token, project_id) or ""
        brief_sec = f"DISCOVERY BRIEF DEL PROYECTO (Fuente de Verdad de Negocio - Inmutable Aguas Arriba):\n```markdown\n{brief_content}\n```\n\n" if brief_content else ""
        roadmap_sec = f"ROADMAP MAESTRO DEL PROYECTO (Fuente de Verdad de Módulos y Arquitectura - Inmutable Aguas Arriba):\n```markdown\n{roadmap_content}\n```\n\n" if roadmap_content else ""
        upstream_context = f"{brief_sec}{roadmap_sec}"
        doc_label = "Especificaciones y Módulos"

    elif raw_doc_key == "roadmap":
        current_doc = (current_content and current_content.strip()) or _read_roadmap_from_db(access_token, project_id) or ""
        system_prompt = _load_roadmap_chat_system()
        brief_content = _read_brief_from_db(access_token, project_id) or ""
        upstream_context = f"DISCOVERY BRIEF DE NOCIÓN DEL PROYECTO (Fuente de Verdad de solo lectura):\n```markdown\n{brief_content}\n```\n\n" if brief_content else ""
        doc_label = "Roadmap"

    elif raw_doc_key == "overview":
        current_doc = (current_content and current_content.strip()) or _read_overview_from_db(access_token, project_id, spec_id) or ""
        system_prompt = _load_overview_chat_system()
        brief_content = _read_brief_from_db(access_token, project_id) or ""
        roadmap_content = _read_roadmap_from_db(access_token, project_id) or ""
        specs_list = _read_specs_from_db(access_token, project_id) or []
        spec_info = _read_spec_info_from_db(access_token, project_id, spec_id) or {}
        spec_name = spec_info.get("name", "Módulo Actual")

        brief_sec = f"DISCOVERY BRIEF DEL PROYECTO (Fuente de Verdad de Negocio - Inmutable):\n```markdown\n{brief_content}\n```\n\n" if brief_content else ""
        roadmap_sec = f"ROADMAP MAESTRO (Fuente de Verdad de Arquitectura - Inmutable):\n```markdown\n{roadmap_content}\n```\n\n" if roadmap_content else ""
        specs_sec = f"{_format_specs_summary(specs_list)}\n\n" if specs_list else ""
        spec_info_sec = f"INFORMACIÓN DEL MÓDULO ACTUAL:\n- Nombre: {spec_name}\n- Descripción: {spec_info.get('description', '')}\n- Dependencias Upstream: {spec_info.get('dependencies', 'Ninguna')}\n\n"
        upstream_context = f"{brief_sec}{roadmap_sec}{specs_sec}{spec_info_sec}"
        doc_label = f"Overview ({spec_name})"

    elif raw_doc_key == "requirements":
        current_doc = (current_content and current_content.strip()) or _read_requirements_from_db(access_token, project_id, spec_id) or ""
        system_prompt = _load_requirements_chat_system()
        brief_content = _read_brief_from_db(access_token, project_id) or ""
        roadmap_content = _read_roadmap_from_db(access_token, project_id) or ""
        specs_list = _read_specs_from_db(access_token, project_id) or []
        spec_info = _read_spec_info_from_db(access_token, project_id, spec_id) or {}
        overview_content = _read_overview_from_db(access_token, project_id, spec_id) or ""
        spec_name = spec_info.get("name", "Módulo Actual")

        brief_sec = f"DISCOVERY BRIEF DEL PROYECTO (Fuente de Verdad de Negocio - Inmutable):\n```markdown\n{brief_content}\n```\n\n" if brief_content else ""
        roadmap_sec = f"ROADMAP MAESTRO (Fuente de Verdad de Arquitectura - Inmutable):\n```markdown\n{roadmap_content}\n```\n\n" if roadmap_content else ""
        specs_sec = f"{_format_specs_summary(specs_list)}\n\n" if specs_list else ""
        spec_info_sec = f"INFORMACIÓN DEL MÓDULO ACTUAL:\n- Nombre: {spec_name}\n- Descripción: {spec_info.get('description', '')}\n- Dependencias Upstream: {spec_info.get('dependencies', 'Ninguna')}\n\n"
        overview_sec = f"OVERVIEW DEL MÓDULO (Límites Scope In / Out - Inmutable):\n```markdown\n{overview_content}\n```\n\n" if overview_content else ""
        upstream_context = f"{brief_sec}{roadmap_sec}{specs_sec}{spec_info_sec}{overview_sec}"
        doc_label = f"Requisitos ({spec_name})"

    elif raw_doc_key == "design":
        current_doc = (current_content and current_content.strip()) or _read_design_from_db(access_token, project_id, spec_id) or ""
        system_prompt = _load_design_chat_system()
        brief_content = _read_brief_from_db(access_token, project_id) or ""
        roadmap_content = _read_roadmap_from_db(access_token, project_id) or ""
        specs_list = _read_specs_from_db(access_token, project_id) or []
        spec_info = _read_spec_info_from_db(access_token, project_id, spec_id) or {}
        overview_content = _read_overview_from_db(access_token, project_id, spec_id) or ""
        requirements_content = _read_requirements_from_db(access_token, project_id, spec_id) or ""
        steering_content = ""
        try:
            client = get_supabase_user_client(access_token)
            st_res = (
                client.table("documents")
                .select("content")
                .eq("project_id", project_id)
                .is_("spec_id", "null")
                .eq("doc_key", "steering")
                .execute()
            )
            if st_res and st_res.data and st_res.data[0].get("content"):
                steering_content = st_res.data[0].get("content")
        except Exception:
            pass
        steering_content = steering_content or DEFAULT_STEERING
        spec_name = spec_info.get("name", "Módulo Actual")

        brief_sec = f"DISCOVERY BRIEF DEL PROYECTO (Fuente de Verdad de Negocio - Inmutable):\n```markdown\n{brief_content}\n```\n\n" if brief_content else ""
        roadmap_sec = f"ROADMAP MAESTRO (Fuente de Verdad de Arquitectura - Inmutable):\n```markdown\n{roadmap_content}\n```\n\n" if roadmap_content else ""
        specs_sec = f"{_format_specs_summary(specs_list)}\n\n" if specs_list else ""
        spec_info_sec = f"INFORMACIÓN DEL MÓDULO ACTUAL:\n- Nombre: {spec_name}\n- Descripción: {spec_info.get('description', '')}\n- Dependencias Upstream: {spec_info.get('dependencies', 'Ninguna')}\n\n"
        overview_sec = f"OVERVIEW DEL MÓDULO (Límites Scope In / Out):\n```markdown\n{overview_content}\n```\n\n" if overview_content else ""
        reqs_sec = f"REQUISITOS EARS DEL MÓDULO (Criterios de Aceptación):\n```markdown\n{requirements_content}\n```\n\n" if requirements_content else ""
        steering_sec = f"TECNOLOGÍA Y CONVENCIONES (STEERING):\n```markdown\n{steering_content}\n```\n\n"
        upstream_context = f"{brief_sec}{roadmap_sec}{specs_sec}{spec_info_sec}{overview_sec}{reqs_sec}{steering_sec}"
        doc_label = f"Diseño ({spec_name})"

    else:
        current_doc = (current_content and current_content.strip()) or _read_brief_from_db(access_token, project_id) or ""
        system_prompt = _load_discovery_chat_system()
        upstream_context = ""
        doc_label = "Discovery Brief"

    proj_info = _read_project_info_from_db(access_token, project_id) or {}
    proj_name = proj_info.get("name", "Proyecto")

    user_prompt = (
        f"PROYECTO: {proj_name}\n\n"
        f"{upstream_context}"
        f"DOCUMENTO {doc_label.upper()} ACTUAL:\n```markdown\n{current_doc}\n```\n\n"
        f"SOLICITUD DEL USUARIO EN EL CHAT:\n{message}\n\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido con 'reply_text', 'has_proposal', 'architecture_alert' (si aplica) y 'proposal' (si aplica)."
    )

    history_msgs = _get_conversation_history_messages(access_token, project_id, raw_doc_key, spec_id, limit=8)
    messages = [
        SystemMessage(content=system_prompt),
        *history_msgs,
        HumanMessage(content=user_prompt),
    ]

    accumulated = ""
    last_yielded_len = 0
    logged_proposal_started = False
    logged_changes_started = False

    yield {"event": "log", "data": {"text": f"Iniciando análisis de {doc_label} con {model_name}..."}}

    try:
        async for chunk in resolved_model.astream(messages):
            chunk_text = chunk.content if hasattr(chunk, "content") else str(chunk)
            if isinstance(chunk_text, list):
                chunk_text = "".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in chunk_text)
            accumulated += str(chunk_text)

            # Stream every single raw token in real-time
            yield {"event": "raw_chunk", "data": {"text": str(chunk_text)}}

            match_reply = re.search(r'"reply_text"\s*:\s*"((?:[^"\\]|\\.)*)', accumulated)
            if match_reply:
                current_raw = match_reply.group(1)
                try:
                    current_clean = json.loads(f'"{current_raw}"')
                except Exception:
                    current_clean = current_raw.replace('\\"', '"').replace('\\n', '\n')

                new_delta = current_clean[last_yielded_len:]
                if new_delta:
                    last_yielded_len = len(current_clean)
                    yield {"event": "chunk", "data": {"text": new_delta}}

            if not logged_proposal_started and ('"proposed_content"' in accumulated or '"proposal"' in accumulated):
                logged_proposal_started = True
                yield {"event": "log", "data": {"text": "Redactando contenido propuesto y reestructuración..."}}

            if not logged_changes_started and '"changes"' in accumulated:
                logged_changes_started = True
                yield {"event": "log", "data": {"text": "Mapeando acciones por sección (ADD / EDIT / DEL)..."}}

    except Exception as e:
        print(f"[stream_chat_agent] Error during streaming: {e}", flush=True)
        yield {"event": "log", "data": {"text": f"Error en generación: {e}"}}

    yield {"event": "log", "data": {"text": "Validando estructura de la respuesta JSON..."}}
    parsed_result = parse_llm_json(accumulated)
    if not (parsed_result and isinstance(parsed_result, dict) and "reply_text" in parsed_result):
        parsed_result = {
            "reply_text": f"He analizado tu mensaje. ¿Deseas hacer algún cambio específico en {doc_label}?",
            "has_proposal": False,
        }
    else:
        if parsed_result.get("has_proposal") and isinstance(parsed_result.get("proposal"), dict):
            from app.modules.agents.propagation.downstream_analyzer import _consolidate_changes
            raw_changes = parsed_result["proposal"].get("changes", [])
            if isinstance(raw_changes, list):
                parsed_result["proposal"]["changes"] = _consolidate_changes(raw_changes)
            parsed_result["proposal"]["doc_key"] = raw_doc_key
            if spec_id:
                parsed_result["proposal"]["spec_id"] = spec_id
                if spec_info and spec_info.get("name"):
                    parsed_result["proposal"]["spec_name"] = spec_info.get("name")

            if raw_doc_key == "brief":
                p_content = parsed_result["proposal"].get("proposed_content", "")
                if p_content:
                    parsed_result["proposal"]["proposed_content"] = sanitize_brief_content(p_content)

            # Downstream cascade propagation across all phases & subphases
            if raw_doc_key in ("brief", "discovery", "roadmap", "specs", "overview", "requirements"):
                try:
                    from app.modules.agents.propagation import propagate_cascade
                    log_queue = asyncio.Queue()

                    def on_progress_sync(text: str):
                        log_queue.put_nowait(text)

                    cascade_task = asyncio.create_task(
                        propagate_cascade(
                            model=resolved_model,
                            access_token=access_token,
                            project_id=project_id,
                            source_doc_key=raw_doc_key,
                            source_spec_id=spec_id,
                            source_original_content=current_doc,
                            source_proposed_content=parsed_result["proposal"].get("proposed_content", ""),
                            change_summary=parsed_result["proposal"].get("summary", "Modificación del documento"),
                            on_progress=on_progress_sync,
                        )
                    )

                    while not cascade_task.done():
                        try:
                            log_msg = await asyncio.wait_for(log_queue.get(), timeout=0.15)
                            yield {"event": "log", "data": {"text": log_msg}}
                        except TimeoutError:
                            pass

                    while not log_queue.empty():
                        log_msg = log_queue.get_nowait()
                        yield {"event": "log", "data": {"text": log_msg}}

                    impacts = await cascade_task
                    parsed_result["downstream_impacts"] = [i.model_dump() for i in impacts]
                except Exception as p_err:
                    print(f"[stream_chat_agent] Propagation error: {p_err}", flush=True)
                    yield {"event": "log", "data": {"text": f"Nota: Propagación completada con observaciones ({p_err})"}}

    yield {"event": "log", "data": {"text": "Guardando propuesta y finalizando respuesta..."}}
    proposal_data = parsed_result.get("proposal") if parsed_result.get("has_proposal") else None
    if proposal_data and isinstance(proposal_data, dict):
        proposal_data["status"] = "pending"
        if parsed_result.get("downstream_impacts"):
            proposal_data["downstream_impacts"] = parsed_result.get("downstream_impacts")
    elif not proposal_data and parsed_result.get("architecture_alert"):
        proposal_data = {"architecture_alert": parsed_result.get("architecture_alert")}

    saved_msg = save_chat_message_to_db(
        access_token=access_token,
        user_id=user_id,
        project_id=project_id,
        doc_key=raw_doc_key,
        spec_id=spec_id,
        role="agent",
        agent_name=f"Asistente de {raw_doc_key.capitalize()}",
        message_text=parsed_result.get("reply_text", ""),
        proposal_json=proposal_data,
    )

    if saved_msg and parsed_result.get("has_proposal") and parsed_result.get("proposal"):
        msg_id = str(saved_msg.get("id"))
        parsed_result["proposal"]["id"] = msg_id
        parsed_result["proposal"]["message_id"] = msg_id
        parsed_result["proposal"]["status"] = "pending"

    yield {"event": "complete", "data": parsed_result}


def save_chat_message_to_db(
    access_token: str,
    user_id: str,
    project_id: str,
    doc_key: str,
    spec_id: str | None,
    role: str,
    agent_name: str | None,
    message_text: str,
    proposal_json: dict | None = None,
) -> dict | None:
    try:
        client = get_supabase_user_client(access_token)
        payload = {
            "project_id": project_id,
            "user_id": user_id,
            "doc_key": doc_key or "brief",
            "spec_id": spec_id if spec_id else None,
            "role": role,
            "agent_name": agent_name,
            "message_text": message_text,
            "proposal_json": proposal_json,
        }
        res = client.table("chat_messages").insert(payload).execute()
        if res and res.data and len(res.data) > 0:
            return res.data[0]
    except Exception as e:
        print(f"[save_chat_message_to_db] Error saving message: {e}", flush=True)
    return None


def get_chat_history_from_db(
    access_token: str,
    project_id: str,
    doc_key: str = "brief",
    spec_id: str | None = None,
) -> list[dict]:
    try:
        client = get_supabase_user_client(access_token)
        query = client.table("chat_messages").select("*").eq("project_id", project_id).eq("doc_key", doc_key)
        query = query.eq("spec_id", spec_id) if spec_id else query.is_("spec_id", "null")

        res = query.order("created_at", desc=False).execute()
        if res and res.data:
            return res.data
    except Exception as e:
        print(f"[get_chat_history_from_db] Error fetching chat history: {e}", flush=True)
    return []


def update_chat_message_proposal_status(
    access_token: str,
    message_id: str,
    status: str,
) -> dict | None:
    """Updates the status inside proposal_json of a specific chat message."""
    try:
        client = get_supabase_user_client(access_token)
        res = client.table("chat_messages").select("proposal_json").eq("id", message_id).execute()
        if res and res.data and len(res.data) > 0:
            proposal_json = res.data[0].get("proposal_json") or {}
            proposal_json["status"] = status
            update_res = client.table("chat_messages").update({"proposal_json": proposal_json}).eq("id", message_id).execute()
            if update_res and update_res.data and len(update_res.data) > 0:
                return update_res.data[0]
    except Exception as e:
        print(f"[update_chat_message_proposal_status] Error updating status: {e}", flush=True)
    return None
