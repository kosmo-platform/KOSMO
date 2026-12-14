"""Planificación técnica headless previa a la generación de código: Contrato Técnico (`technical_requirements`) y Plan de Tareas (`tasks`).

Incluye resolución del slot `code` con fallback del catálogo, continuación automática ante
cortes por `max_tokens`, síntesis chunked por lotes para specs grandes y respaldo multi-modelo.
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage

from app.core.provider_catalog import (
    LLM_PROVIDERS,
    default_model_for,
    is_opencode_model_supported,
    models_for,
    opencode_default_model_for,
    opencode_models_for,
)
from app.modules.agents.config_service import AgentConfigService
from app.modules.codegen.contracts import ArchitectureContract, workspace_file_summary
from app.modules.codegen.project_context import build_project_context_from_docs
from app.modules.codegen.regeneration_changes import (
    SpecRegenerationChanges,
    format_regeneration_changes_for_prompt,
)
from app.modules.codegen.schemas import CodegenError
from app.modules.codegen.tasks_contract import (
    normalize_task_plan,
    tasks_as_json,
    validate_task_plan,
)
from app.modules.codegen.technical_requirements import (
    DOC_KEY as TECHNICAL_REQUIREMENTS_DOC_KEY,
)
from app.modules.codegen.technical_requirements import (
    _extract_json as extract_technical_json,
)
from app.modules.codegen.technical_requirements import (
    build_batch_messages as build_technical_batch_messages,
)
from app.modules.codegen.technical_requirements import (
    build_global_metadata_messages as build_technical_global_messages,
)
from app.modules.codegen.technical_requirements import (
    build_messages as build_technical_requirements_messages,
)
from app.modules.codegen.technical_requirements import (
    build_recovery_contract,
    chunk_requirement_sections,
    merge_technical_contract_parts,
    split_requirement_sections,
    validate_requirements_batch,
    validate_technical_requirements_document,
    with_generation_state,
)
from app.modules.codegen.traceability import build_traceability

logger = logging.getLogger("codegen")

MIN_GENERATED_TASKS_LENGTH = 30

_COLD_START_DEFAULT_MODELS: dict[str, str] = {
    "openai": "gpt-4o",
    "google": "gemini-2.5-flash",
    "anthropic": "claude-sonnet-4-5",
    "deepseek": "deepseek-chat",
}


def resolve_code_agent_provider_and_model(
    user_id: str, project_id: str, api_keys: dict[str, str]
) -> tuple[str, str]:
    """Resuelve proveedor y modelo configurados para el slot `code` con fallback al catálogo."""
    configs = AgentConfigService().get_or_default(user_id, project_id)
    slot = configs.get("code") or {}
    provider = (slot.get("provider") or "").strip()
    model = (slot.get("model") or "").strip()

    if not provider or not api_keys.get(provider):
        provider = next((provider_name for provider_name in LLM_PROVIDERS if api_keys.get(provider_name)), "")
        model = ""

    if not provider:
        return "", ""

    catalog_models = models_for(provider)
    catalog_default = default_model_for(provider)
    if not catalog_models and not catalog_default:
        available_models: list[str] = []
        default_choice = ""
    else:
        available_models = [
            catalog_model for catalog_model in catalog_models if is_opencode_model_supported(provider, catalog_model)
        ] or opencode_models_for(provider)
        default_choice = (
            catalog_default
            if catalog_default and is_opencode_model_supported(provider, catalog_default)
            else (available_models[0] if available_models else opencode_default_model_for(provider))
        )

    if model and (
        (available_models and model not in available_models)
        or not is_opencode_model_supported(provider, model)
    ):
        model = default_choice
    if not model:
        model = default_choice or _COLD_START_DEFAULT_MODELS.get(provider, "")
    return provider, model


def invoke_with_continuation(
    chat_model: Any,
    messages: list[Any],
    tracker: Any,
    *,
    json_mode: bool = False,
    max_continuations: int = 2,
) -> str:
    """Invoca un LLM y reanuda automáticamente si el proveedor corta la salida por límite de tokens."""
    from app.modules.agents.common.content_sanitizers import (
        extract_response_text,
        is_model_output_truncated,
        strip_markdown_code_fences,
    )

    def _strip_edge_fence(text: str) -> str:
        sanitized_response_text = re.sub(r"^\s*```(?:json|markdown|md)?[ \t]*\r?\n?", "", text)
        return re.sub(r"\r?\n?```\s*$", "", sanitized_response_text)

    response = chat_model.invoke(messages, config={"callbacks": [tracker]})
    accumulated_response_text = extract_response_text(response)
    if json_mode:
        accumulated_response_text = _strip_edge_fence(accumulated_response_text)

    for _ in range(max_continuations):
        truncated, _ = is_model_output_truncated(response)
        if not truncated or not accumulated_response_text.strip():
            break
        anchor = accumulated_response_text[-400:]
        fmt_hint = (
            "Continúa exactamente la salida JSON válida hasta cerrar '}' sin abrir otro objeto ni usar bloques ```."
            if json_mode
            else "Continúa exactamente las tareas pendientes en el mismo formato Markdown hasta terminar el plan."
        )
        cont_prompt = (
            "Tu respuesta anterior alcanzó el límite de tokens de salida y fue interrumpida.\n"
            f"El texto generado hasta ahora termina exactamente así:\n«««\n{anchor}\n»»»\n\n"
            f"{fmt_hint}\n"
            "NO repitas el texto previo ni agregues preámbulos."
        )
        cont_messages = [
            *messages,
            AIMessage(content=accumulated_response_text),
            HumanMessage(content=cont_prompt),
        ]
        response = chat_model.invoke(cont_messages, config={"callbacks": [tracker]})
        new_chunk = extract_response_text(response)
        if json_mode:
            new_chunk = _strip_edge_fence(new_chunk)
        if not new_chunk.strip():
            break
        for overlap in range(min(120, len(accumulated_response_text), len(new_chunk)), 11, -1):
            if accumulated_response_text.endswith(new_chunk[:overlap]):
                new_chunk = new_chunk[overlap:]
                break
        if json_mode or accumulated_response_text.endswith(("\n", " ")) or new_chunk.startswith(("\n", " ")):
            accumulated_response_text += new_chunk
        else:
            accumulated_response_text = f"{accumulated_response_text.rstrip()}\n{new_chunk.lstrip()}"

    return (
        _strip_edge_fence(accumulated_response_text)
        if json_mode
        else strip_markdown_code_fences(accumulated_response_text)
    ).strip()


def raise_if_fatal_provider_error(exc: Exception) -> None:
    """Aborta de inmediato ante errores fatales del proveedor (p. ej. 401/402)."""
    from app.modules.codegen.engine import _extract_error_status_code, classify_provider_error

    classified = classify_provider_error(str(exc), _extract_error_status_code(exc))
    if classified:
        err_code, err_msg = classified
        raise CodegenError(err_code, err_msg, 400) from exc


def generate_tasks_plan(
    project_id: str,
    user_id: str,
    spec_id: str,
    spec_name: str | None,
    spec_description: str,
    spec_dependencies: list[str],
    overview_text: str,
    requirements_text: str,
    steering_text: str,
    provider: str,
    model: str,
    api_key: str,
    design_files: str = "",
    design_classes: str = "",
    architecture_contract: str = "",
    incremental_context: str = "",
    technical_requirements: str = "",
    validation_errors: list[str] | None = None,
) -> str | None:
    """Sintetiza el plan Markdown `tasks` para una spec."""
    try:
        from app.modules.agents.common.model_factory import get_chat_model
        from app.modules.agents.prompts.tasks_prompts import build_tasks_prompt_messages
        from app.modules.agents.token_tracking_service import TokenUsageLoggerCallback

        chat_model = get_chat_model(provider, model, api_key, temperature=0.0)
        messages = build_tasks_prompt_messages(
            spec_info={
                "name": spec_name or "Módulo",
                "id": spec_id,
                "description": spec_description,
                "dependencies": ", ".join(spec_dependencies) or "Ninguna",
            },
            overview_text=overview_text,
            requirements_text=requirements_text,
            design_files=design_files,
            design_classes=design_classes,
            steering_text=steering_text,
            architecture_contract=architecture_contract,
            incremental_context=incremental_context,
            technical_requirements=technical_requirements,
            validation_errors=validation_errors,
        )
        tracker = TokenUsageLoggerCallback(
            project_id=project_id,
            user_id=user_id,
            feature="code_generation",
            stage="Tareas",
            agent_role="Planificador",
            provider=provider,
            model=model,
        )
        sanitized_content = invoke_with_continuation(
            chat_model, messages, tracker, json_mode=False, max_continuations=3
        )

        if len(sanitized_content) >= MIN_GENERATED_TASKS_LENGTH:
            return sanitized_content
        return None
    except Exception as exc:
        raise_if_fatal_provider_error(exc)
        logger.warning("[CodegenService] No se pudo derivar tareas para spec %s: %s", spec_id, exc)
        return None


def invoke_technical_messages(
    *,
    project_id: str,
    user_id: str,
    spec_id: str,
    provider: str,
    model: str,
    api_key: str,
    messages: list[Any],
    validation_errors: list[str] | None = None,
    max_continuations: int = 2,
) -> str | None:
    """Invoca al LLM Arquitecto para un prompt JSON de contrato técnico."""
    try:
        from app.modules.agents.common.model_factory import get_chat_model
        from app.modules.agents.token_tracking_service import TokenUsageLoggerCallback

        final_messages = list(messages)
        if validation_errors:
            final_messages.append(
                HumanMessage(
                    content=(
                        "Corrige obligatoriamente estos errores de la salida anterior:\n"
                        + "\n".join(f"- {issue}" for issue in validation_errors)
                    )
                )
            )
        chat_model = get_chat_model(provider, model, api_key, temperature=0.0)
        tracker = TokenUsageLoggerCallback(
            project_id=project_id,
            user_id=user_id,
            feature="code_generation",
            stage="ContratoTecnico",
            agent_role="Arquitecto",
            provider=provider,
            model=model,
        )
        return invoke_with_continuation(
            chat_model,
            final_messages,
            tracker,
            json_mode=True,
            max_continuations=max_continuations,
        )
    except Exception as exc:
        raise_if_fatal_provider_error(exc)
        logger.warning("[CodegenService] No se pudo generar contrato técnico para spec %s: %s", spec_id, exc)
        return None


def generate_technical_contract(
    *,
    project_id: str,
    user_id: str,
    spec_id: str,
    spec_name: str | None,
    requirements_text: str,
    overview_text: str,
    design_files: str,
    design_classes: str,
    steering_text: str,
    provider: str,
    model: str,
    api_key: str,
    incremental_context: str,
    validation_errors: list[str] | None = None,
    content_language: str = "es",
) -> str | None:
    """Construye prompt completo y sintetiza un contrato técnico monolítico."""
    contract = ArchitectureContract.for_spec(spec_name, spec_id)
    messages = build_technical_requirements_messages(
        spec_name=spec_name,
        requirements_text=requirements_text,
        overview_text=overview_text,
        design_files=design_files,
        design_classes=design_classes,
        steering_text=steering_text,
        contract=contract,
        incremental_context=incremental_context,
        content_language=content_language,
    )
    return invoke_technical_messages(
        project_id=project_id,
        user_id=user_id,
        spec_id=spec_id,
        provider=provider,
        model=model,
        api_key=api_key,
        messages=messages,
        validation_errors=validation_errors,
    )


def generate_chunked_technical_contract(
    *,
    project_id: str,
    user_id: str,
    spec_id: str,
    spec_name: str | None,
    preamble: str,
    sections: list[tuple[str, str]],
    requirements_text: str,
    overview_text: str,
    design_files: str,
    design_classes: str,
    steering_text: str,
    provider: str,
    model: str,
    api_key: str,
    contract: ArchitectureContract,
    incremental_context: str,
    content_language: str = "es",
) -> tuple[dict[str, Any], list[str]]:
    """Genera contrato técnico por lotes paralelos (metadatos globales + chunks de 4 REQ)."""
    global_doc: dict[str, Any] | None = None
    global_errors: list[str] = []
    global_msgs = build_technical_global_messages(
        spec_name=spec_name,
        requirements_text=requirements_text,
        overview_text=overview_text,
        design_files=design_files,
        design_classes=design_classes,
        steering_text=steering_text,
        contract=contract,
        incremental_context=incremental_context,
        content_language=content_language,
    )
    from app.modules.codegen.technical_requirements import sanitize_e2e_ui_flows

    for _ in range(2):
        raw_global = (
            invoke_technical_messages(
                project_id=project_id,
                user_id=user_id,
                spec_id=spec_id,
                provider=provider,
                model=model,
                api_key=api_key,
                messages=global_msgs,
                validation_errors=global_errors or None,
                max_continuations=1,
            )
            or ""
        )
        parsed_global = extract_technical_json(raw_global)
        if isinstance(parsed_global, dict):
            global_doc = parsed_global
            e2e_errs = sanitize_e2e_ui_flows(
                parsed_global,
                incremental_context=incremental_context,
                autofix_emails=True,
            )
            if not e2e_errs:
                break
            global_errors = [
                "Corrige únicamente los siguientes errores en `ui.flows` manteniendo el mismo JSON global:",
                *e2e_errs,
            ]
            continue
        global_errors = ["La respuesta global anterior no fue un JSON válido. Devuelve únicamente el JSON global."]

    has_ui = bool(
        global_doc
        and ((global_doc.get("quality") or {}).get("has_ui") or (global_doc.get("ui") or {}).get("routes"))
    )
    if global_doc is None:
        has_ui = "src/frontend" in (design_files or "")

    batches = chunk_requirement_sections(sections, batch_size=4)

    def _process_batch(batch: list[tuple[str, str]]) -> tuple[dict[str, dict[str, Any]], list[str]]:
        expected_ids = {requirement_id for requirement_id, _ in batch}
        batch_requirements_by_id: dict[str, dict[str, Any]] = {}
        batch_issues: list[str] = []
        batch_msgs = build_technical_batch_messages(
            spec_name=spec_name,
            preamble=preamble,
            batch_sections=batch,
            overview_text=overview_text,
            design_files=design_files,
            design_classes=design_classes,
            steering_text=steering_text,
            contract=contract,
            incremental_context=incremental_context,
            has_ui=has_ui,
            content_language=content_language,
        )
        for _ in range(3):
            raw_batch = (
                invoke_technical_messages(
                    project_id=project_id,
                    user_id=user_id,
                    spec_id=spec_id,
                    provider=provider,
                    model=model,
                    api_key=api_key,
                    messages=batch_msgs,
                    validation_errors=batch_issues or None,
                )
                or ""
            )
            by_id, batch_issues = validate_requirements_batch(raw_batch, expected_ids, has_ui=has_ui)
            for requirement_id, requirement_item in by_id.items():
                if requirement_id in expected_ids:
                    batch_requirements_by_id[requirement_id] = requirement_item
            if not batch_issues:
                break
        return batch_requirements_by_id, batch_issues

    merged_reqs: dict[str, dict[str, Any]] = {}
    unresolved_issues: list[str] = []
    with ThreadPoolExecutor(max_workers=min(4, max(1, len(batches)))) as pool:
        for batch_reqs, batch_issues in pool.map(_process_batch, batches):
            merged_reqs.update(batch_reqs)
            unresolved_issues.extend(batch_issues)

    ordered_ids = [requirement_id for requirement_id, _ in sections]
    missing_ids = [requirement_id for requirement_id in ordered_ids if requirement_id not in merged_reqs]
    if missing_ids:
        recovery_contract = build_recovery_contract(requirements_text, contract)
        recovery_items_by_id = {
            str(item.get("id")): item
            for item in recovery_contract.get("requirements", [])
            if isinstance(item, dict) and item.get("id")
        }
        for requirement_id in missing_ids:
            if requirement_id in recovery_items_by_id:
                merged_reqs[requirement_id] = recovery_items_by_id[requirement_id]
        unresolved_issues.append("Requisitos en recuperación tras lote: " + ", ".join(missing_ids))

    merged_doc = merge_technical_contract_parts(
        global_doc,
        merged_reqs,
        ordered_ids,
        contract,
        is_recovery=bool(missing_ids),
    )
    validated_doc, final_issues = validate_technical_requirements_document(
        json.dumps(merged_doc, ensure_ascii=False), requirements_text
    )
    return (validated_doc or merged_doc), (final_issues or unresolved_issues)


def candidate_planning_models(
    *,
    user_id: str,
    project_id: str,
    primary_provider: str,
    primary_model: str,
    api_keys: dict[str, str],
) -> list[tuple[str, str, str]]:
    """Ordena modelos LangChain para síntesis oculta: primario, slots del usuario y otros proveedores."""
    candidates: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str]] = set()

    def _add_candidate(provider_candidate: str, model_candidate: str) -> None:
        provider_name = (provider_candidate or "").strip().lower()
        model_name = (model_candidate or "").strip()
        key = api_keys.get(provider_name, "")
        if not provider_name or not model_name or not key or (provider_name, model_name) in seen:
            return
        active_catalog = models_for(provider_name)
        if active_catalog and model_name not in active_catalog:
            return
        seen.add((provider_name, model_name))
        candidates.append((provider_name, model_name, key))

    _add_candidate(primary_provider, primary_model)

    with contextlib.suppress(Exception):
        configs = AgentConfigService().get_or_default(user_id, project_id)
        for slot_key in (
            "requirements.creator",
            "roadmap.creator",
            "overview.creator",
            "discovery.creator",
        ):
            slot_cfg = configs.get(slot_key) if isinstance(configs, dict) else None
            if isinstance(slot_cfg, dict):
                _add_candidate(str(slot_cfg.get("provider") or ""), str(slot_cfg.get("model") or ""))

    with contextlib.suppress(Exception):
        normalized_primary_provider = (primary_provider or "").strip().lower()
        for configured_provider in api_keys:
            if (configured_provider or "").strip().lower() == normalized_primary_provider:
                continue
            fallback_model = default_model_for(configured_provider)
            if fallback_model:
                _add_candidate(configured_provider, fallback_model)

    return candidates


def _try_reuse_existing_technical_contract(
    *,
    project_id: str,
    spec_id: str,
    spec_documents: dict[str, Any],
    requirements_text: str,
) -> bool:
    """Valida y reutiliza un contrato técnico previo si sigue vigente y no es de recuperación."""
    existing_technical_contract_json = str(spec_documents.get(TECHNICAL_REQUIREMENTS_DOC_KEY) or "")
    if not existing_technical_contract_json:
        return False

    from app.modules.codegen.technical_requirements import is_recovery_contract

    existing_contract_data, contract_validation_errors = validate_technical_requirements_document(
        existing_technical_contract_json, requirements_text
    )
    if (
        not contract_validation_errors
        and existing_contract_data is not None
        and not is_recovery_contract(existing_contract_data)
    ):
        contract_with_generation_state = with_generation_state(
            existing_contract_data,
            requirements_text=requirements_text,
            tasks_text=str(spec_documents.get("tasks") or "") or None,
        )
        serialized_contract_state_json = json.dumps(
            contract_with_generation_state, ensure_ascii=False, indent=2
        )
        if serialized_contract_state_json != existing_technical_contract_json:
            from app.modules.agents.tools import _save_document

            _save_document(
                project_id,
                TECHNICAL_REQUIREMENTS_DOC_KEY,
                serialized_contract_state_json,
                spec_id,
            )
            spec_documents[TECHNICAL_REQUIREMENTS_DOC_KEY] = serialized_contract_state_json
        spec_documents["technical_requirements_valid"] = True
        return True

    logger.warning(
        "[CodegenService] Contrato técnico existente inválido para spec %s: %s",
        spec_id,
        "; ".join(contract_validation_errors),
    )
    return False


def _generate_chunked_with_backups(
    *,
    shared_args: dict[str, Any],
    spec_id: str,
    provider: str,
    model: str,
    api_key: str,
    candidates: list[tuple[str, str, str]],
) -> tuple[dict[str, Any] | None, list[str]]:
    """Genera contrato técnico por lotes con reintento en cadena sobre modelos de respaldo."""
    from app.modules.codegen.technical_requirements import is_recovery_contract

    technical_contract_data, contract_validation_errors = generate_chunked_technical_contract(
        **shared_args,
        provider=provider,
        model=model,
        api_key=api_key,
    )
    if technical_contract_data and not contract_validation_errors:
        return technical_contract_data, contract_validation_errors

    for backup_provider, backup_model, backup_key in candidates[1:]:
        if (
            technical_contract_data
            and not contract_validation_errors
            and not is_recovery_contract(technical_contract_data)
        ):
            break
        backup_contract_data, backup_issues = generate_chunked_technical_contract(
            **shared_args,
            provider=backup_provider,
            model=backup_model,
            api_key=backup_key,
        )
        if backup_contract_data and (
            not backup_issues
            or (
                not is_recovery_contract(backup_contract_data)
                and (not technical_contract_data or is_recovery_contract(technical_contract_data))
            )
        ):
            technical_contract_data, contract_validation_errors = backup_contract_data, backup_issues
            logger.info(
                "[CodegenService] Contrato técnico por lotes recuperado con respaldo %s/%s para spec %s.",
                backup_provider,
                backup_model,
                spec_id,
            )

    if contract_validation_errors:
        logger.warning(
            "[CodegenService] Contrato técnico por lotes con observaciones para spec %s: %s",
            spec_id,
            "; ".join(contract_validation_errors[:6]),
        )
    return technical_contract_data, contract_validation_errors


def _generate_monolithic_with_backups(
    *,
    shared_args: dict[str, Any],
    spec_id: str,
    requirements_text: str,
    contract: ArchitectureContract,
    provider: str,
    model: str,
    api_key: str,
    candidates: list[tuple[str, str, str]],
) -> tuple[dict[str, Any], list[str]]:
    """Genera contrato técnico monolítico (<=4 requisitos) con reintentos, respaldos y recuperación."""
    contract_validation_errors: list[str] = []
    technical_contract_data: dict[str, Any] | None = None

    for _attempt in range(3):
        raw_contract_response = (
            generate_technical_contract(
                **shared_args,
                provider=provider,
                model=model,
                api_key=api_key,
                validation_errors=contract_validation_errors or None,
            )
            or ""
        )
        technical_contract_data, contract_validation_errors = validate_technical_requirements_document(
            raw_contract_response, requirements_text
        )
        if not contract_validation_errors:
            break
        stripped_raw = raw_contract_response.strip()
        if stripped_raw.startswith("{") and not stripped_raw.endswith("}"):
            contract_validation_errors = [
                "TU JSON ANTERIOR SE TRUNCÓ POR LÍMITE DE TOKENS DE SALIDA (8192/límite del modelo). "
                "Debes resumir de forma telegráfica (máx 10 palabras por ítem, máx 3 flujos E2E, "
                "sin texto narrativo) para que TODO el JSON quepa completo y cierre con '}'.",
                *contract_validation_errors,
            ]

    if not technical_contract_data or contract_validation_errors:
        for backup_provider, backup_model, backup_key in candidates[1:]:
            backup_raw_text = (
                generate_technical_contract(
                    **shared_args,
                    provider=backup_provider,
                    model=backup_model,
                    api_key=backup_key,
                    validation_errors=contract_validation_errors or None,
                )
                or ""
            )
            backup_contract_data, backup_issues = validate_technical_requirements_document(
                backup_raw_text, requirements_text
            )
            if backup_contract_data and not backup_issues:
                technical_contract_data, contract_validation_errors = backup_contract_data, backup_issues
                logger.info(
                    "[CodegenService] Contrato técnico recuperado con respaldo %s/%s para spec %s.",
                    backup_provider,
                    backup_model,
                    spec_id,
                )
                break

    if not technical_contract_data or contract_validation_errors:
        technical_contract_data = build_recovery_contract(requirements_text, contract)
        logger.warning(
            "[CodegenService] Contrato técnico en modo recuperación para spec %s: %s",
            spec_id,
            "; ".join(contract_validation_errors[:6]) or "respuesta vacía",
        )
    return technical_contract_data, contract_validation_errors


def _repair_e2e_flows_if_needed(
    *,
    technical_contract_data: dict[str, Any],
    monolithic_args: dict[str, Any],
    project_id: str,
    user_id: str,
    spec_id: str,
    spec_name: str | None,
    requirements_text: str,
    overview_text: str,
    design_files: str,
    design_classes: str,
    steering_text: str,
    provider: str,
    model: str,
    api_key: str,
    contract: ArchitectureContract,
    incremental_context: str,
    is_chunked: bool,
) -> dict[str, Any]:
    """Sanea correos reservados y reintenta una única reparación E2E si detecta defectos."""
    from app.modules.codegen.technical_requirements import (
        is_recovery_contract,
        sanitize_e2e_ui_flows,
    )

    if not technical_contract_data or is_recovery_contract(technical_contract_data):
        return technical_contract_data

    e2e_issues = sanitize_e2e_ui_flows(
        technical_contract_data,
        incremental_context=incremental_context,
        autofix_emails=True,
    )
    if not e2e_issues:
        return technical_contract_data

    if not is_chunked:
        repaired_raw = (
            generate_technical_contract(
                **monolithic_args,
                provider=provider,
                model=model,
                api_key=api_key,
                validation_errors=e2e_issues,
            )
            or ""
        )
        repaired_contract_data, repaired_issues = validate_technical_requirements_document(
            repaired_raw, requirements_text
        )
        if repaired_contract_data and not repaired_issues:
            repaired_e2e_issues = sanitize_e2e_ui_flows(
                repaired_contract_data,
                incremental_context=incremental_context,
                autofix_emails=True,
            )
            if not repaired_e2e_issues:
                return repaired_contract_data
    else:
        repair_global_msgs = build_technical_global_messages(
            spec_name=spec_name,
            requirements_text=requirements_text,
            overview_text=overview_text,
            design_files=design_files,
            design_classes=design_classes,
            steering_text=steering_text,
            contract=contract,
            incremental_context=incremental_context,
        )
        repaired_global_raw = (
            invoke_technical_messages(
                project_id=project_id,
                user_id=user_id,
                spec_id=spec_id,
                provider=provider,
                model=model,
                api_key=api_key,
                messages=repair_global_msgs,
                validation_errors=e2e_issues,
                max_continuations=1,
            )
            or ""
        )
        repaired_global = extract_technical_json(repaired_global_raw)
        if isinstance(repaired_global, dict) and isinstance(repaired_global.get("ui"), dict):
            repaired_e2e_issues = sanitize_e2e_ui_flows(
                repaired_global,
                incremental_context=incremental_context,
                autofix_emails=True,
            )
            if len(repaired_e2e_issues) < len(e2e_issues):
                technical_contract_data["ui"] = repaired_global["ui"]
                if isinstance(repaired_global.get("quality"), dict):
                    e2e_metadata = repaired_global["quality"].get("e2e")
                    if isinstance(e2e_metadata, dict) and isinstance(
                        technical_contract_data.get("quality"), dict
                    ):
                        technical_contract_data["quality"]["e2e"] = e2e_metadata
                e2e_issues = repaired_e2e_issues

    if e2e_issues:
        logger.warning(
            "[CodegenService] Observaciones E2E en contrato técnico para spec %s: %s",
            spec_id,
            "; ".join(e2e_issues[:4]),
        )
    return technical_contract_data


def _contract_for_planning(
    spec_name: str | None,
    spec_id: str | None,
    regeneration_spec_changes: list[SpecRegenerationChanges] | None = None,
) -> ArchitectureContract:
    extra_slugs = tuple(
        change_entry.module_slug
        for change_entry in (regeneration_spec_changes or [])
        if change_entry.spec_id != spec_id
    )
    return ArchitectureContract.for_spec(
        spec_name,
        spec_id,
        extra_module_slugs=extra_slugs,
    )


def _frozen_specs_for_changes(
    specs: list[dict[str, Any]] | None,
    implemented_spec_ids: set[str] | None,
    regeneration_spec_changes: list[SpecRegenerationChanges] | None,
) -> list[tuple[str, str]]:
    changed_ids = {change_entry.spec_id for change_entry in (regeneration_spec_changes or [])}
    implemented = implemented_spec_ids or set()
    frozen: list[tuple[str, str]] = []
    for spec_entry in specs or []:
        sid = str(spec_entry.get("id") or "")
        if not sid or sid not in implemented or sid in changed_ids:
            continue
        sname = str(spec_entry.get("name") or sid)
        slug = ArchitectureContract.for_spec(sname, sid).module_slug
        frozen.append((sname, slug))
    return frozen


def ensure_technical_requirements(
    *,
    project_id: str,
    user_id: str,
    spec_id: str,
    spec_name: str | None,
    spec_description: str,
    spec_dependencies: list[str],
    documents: dict[str, Any],
    provider: str,
    model: str,
    api_keys: dict[str, str],
    specs: list[dict[str, Any]] | None = None,
    implemented_spec_ids: set[str] | None = None,
    workspace: Path | None = None,
    content_language: str = "es",
    is_regeneration: bool = False,
    regeneration_spec_changes: list[SpecRegenerationChanges] | None = None,
) -> None:
    """Garantiza un contrato técnico validado en BD (`technical_requirements`) para la spec."""
    del spec_description, spec_dependencies
    spec_documents = documents.get("specs", {}).setdefault(spec_id, {})
    requirements_text = str(spec_documents.get("requirements") or "").strip()
    if not requirements_text:
        return
    contract = _contract_for_planning(spec_name, spec_id, regeneration_spec_changes)
    frontier_changes = next(
        (change_entry for change_entry in (regeneration_spec_changes or []) if change_entry.spec_id == spec_id),
        None,
    )
    should_reuse_contract = (not is_regeneration) or (
        frontier_changes is None or not frontier_changes.has_changes
    )
    if should_reuse_contract and _try_reuse_existing_technical_contract(
        project_id=project_id,
        spec_id=spec_id,
        spec_documents=spec_documents,
        requirements_text=requirements_text,
    ):
        return

    api_key = api_keys.get(provider, "")
    if not api_key:
        spec_documents["technical_requirements_valid"] = False
        return

    from app.modules.agents.tools import _save_document

    overview_text = str(spec_documents.get("overview") or "")
    steering_text = str(documents.get("project", {}).get("steering") or "")
    design_files = str(spec_documents.get("design_files") or "")
    design_classes = str(spec_documents.get("design") or "")
    incremental_context = contract.render_existing_context(specs or [], implemented_spec_ids or set())
    if workspace is not None:
        incremental_context += workspace_file_summary(workspace)
    incremental_context += "\n" + build_project_context_from_docs(
        documents,
        specs,
        implemented_spec_ids,
        spec_id,
        workspace,
        include_current_spec_on_regeneration=is_regeneration,
    )
    if is_regeneration and regeneration_spec_changes:
        frozen_specs = _frozen_specs_for_changes(specs, implemented_spec_ids, regeneration_spec_changes)
        changes_section = format_regeneration_changes_for_prompt(
            regeneration_spec_changes,
            frozen_specs=frozen_specs,
        )
        incremental_context = (
            changes_section
            + "\n\nREGENERATION CONTRACT DIRECTIVE: Requirements/Overview changes supersede any conflicting section in previous Design. "
            "Preserve contracts of UNCHANGED requirements and update/add/remove contracts strictly per the requested specification changes.\n\n"
            + incremental_context
        )
    preamble, req_sections = split_requirement_sections(requirements_text)
    candidates = candidate_planning_models(
        user_id=user_id,
        project_id=project_id,
        primary_provider=provider,
        primary_model=model,
        api_keys=api_keys,
    )

    shared_chunk_args: dict[str, Any] = {
        "project_id": project_id,
        "user_id": user_id,
        "spec_id": spec_id,
        "spec_name": spec_name,
        "preamble": preamble,
        "sections": req_sections,
        "requirements_text": requirements_text,
        "overview_text": overview_text,
        "design_files": design_files,
        "design_classes": design_classes,
        "steering_text": steering_text,
        "contract": contract,
        "incremental_context": incremental_context,
        "content_language": content_language,
    }
    monolithic_args: dict[str, Any] = {
        "project_id": project_id,
        "user_id": user_id,
        "spec_id": spec_id,
        "spec_name": spec_name,
        "requirements_text": requirements_text,
        "overview_text": overview_text,
        "design_files": design_files,
        "design_classes": design_classes,
        "steering_text": steering_text,
        "incremental_context": incremental_context,
        "content_language": content_language,
    }

    is_chunked = len(req_sections) > 4
    if is_chunked:
        technical_contract_data, contract_validation_errors = _generate_chunked_with_backups(
            shared_args=shared_chunk_args,
            spec_id=spec_id,
            provider=provider,
            model=model,
            api_key=api_key,
            candidates=candidates,
        )
    else:
        technical_contract_data, contract_validation_errors = _generate_monolithic_with_backups(
            shared_args=monolithic_args,
            spec_id=spec_id,
            requirements_text=requirements_text,
            contract=contract,
            provider=provider,
            model=model,
            api_key=api_key,
            candidates=candidates,
        )

    assert technical_contract_data is not None
    technical_contract_data = _repair_e2e_flows_if_needed(
        technical_contract_data=technical_contract_data,
        monolithic_args=monolithic_args,
        project_id=project_id,
        user_id=user_id,
        spec_id=spec_id,
        spec_name=spec_name,
        requirements_text=requirements_text,
        overview_text=overview_text,
        design_files=design_files,
        design_classes=design_classes,
        steering_text=steering_text,
        provider=provider,
        model=model,
        api_key=api_key,
        contract=contract,
        incremental_context=incremental_context,
        is_chunked=is_chunked,
    )

    spec_inputs_text = (
        f"{str(requirements_text or '').strip()}\n---\n"
        f"{str(overview_text or '').strip()}\n---\n"
        f"{str(design_classes or '').strip()}"
    )
    technical_contract_data = with_generation_state(
        technical_contract_data,
        requirements_text=str(requirements_text or "").strip(),
        spec_inputs_text=spec_inputs_text,
    )
    raw_contract_response = json.dumps(technical_contract_data, ensure_ascii=False, indent=2)
    _save_document(project_id, TECHNICAL_REQUIREMENTS_DOC_KEY, raw_contract_response, spec_id)
    spec_documents[TECHNICAL_REQUIREMENTS_DOC_KEY] = raw_contract_response
    spec_documents["technical_requirements_valid"] = not bool(contract_validation_errors)
    logger.info("[CodegenService] Contrato técnico persistido para spec %s", spec_id)


def ensure_headless_tasks(
    project_id: str,
    user_id: str,
    spec_id: str,
    spec_name: str | None,
    spec_description: str,
    spec_dependencies: list[str],
    documents: dict[str, Any],
    provider: str,
    model: str,
    api_keys: dict[str, str],
    specs: list[dict[str, Any]] | None = None,
    implemented_spec_ids: set[str] | None = None,
    workspace: Path | None = None,
    content_language: str = "es",
    is_regeneration: bool = False,
    regeneration_spec_changes: list[SpecRegenerationChanges] | None = None,
) -> None:
    """Garantiza y valida un plan Markdown de tareas en BD para la spec."""
    del content_language
    spec_documents = documents.get("specs", {}).get(spec_id, {})
    requirements_text = str(spec_documents.get("requirements") or "").strip()
    if not requirements_text:
        return

    contract = _contract_for_planning(spec_name, spec_id, regeneration_spec_changes)
    frontier_changes = next(
        (change_entry for change_entry in (regeneration_spec_changes or []) if change_entry.spec_id == spec_id),
        None,
    )
    required_reqs: set[str] | None = None
    if is_regeneration:
        if frontier_changes is not None:
            required_reqs = {
                req_id for req_id, _ in frontier_changes.added_requirements
            } | {
                req_id for req_id, _, _ in frontier_changes.modified_requirements
            }
        else:
            required_reqs = set()

    existing_tasks = str(spec_documents.get("tasks") or "")
    task_plan_validation_errors: list[str] = []
    if existing_tasks and not is_regeneration:
        normalized_existing_tasks_plan = normalize_task_plan(existing_tasks, contract)
        task_plan_validation_errors = validate_task_plan(normalized_existing_tasks_plan, requirements_text, contract)
        if not task_plan_validation_errors:
            from app.modules.agents.tools import _save_document

            spec_documents["tasks"] = normalized_existing_tasks_plan
            spec_documents["tasks_json"] = tasks_as_json(normalized_existing_tasks_plan)
            spec_documents["tasks_valid"] = True
            existing_technical_contract_json = str(spec_documents.get(TECHNICAL_REQUIREMENTS_DOC_KEY) or "")
            if existing_technical_contract_json:
                with contextlib.suppress(ValueError, TypeError, json.JSONDecodeError):
                    technical_contract_data = json.loads(existing_technical_contract_json)
                    spec_inputs_text = (
                        f"{requirements_text}\n---\n{str(spec_documents.get('overview') or '').strip()}"
                        f"\n---\n{str(spec_documents.get('design') or '').strip()}"
                    )
                    technical_contract_data = with_generation_state(
                        technical_contract_data,
                        requirements_text=requirements_text,
                        tasks_text=normalized_existing_tasks_plan,
                        spec_inputs_text=spec_inputs_text,
                    )
                    trace = build_traceability(
                        workspace,
                        technical_contract_data,
                        normalized_existing_tasks_plan,
                        check_artifacts=False,
                    )
                    technical_contract_data["traceability"] = trace.as_dict()
                    technical_contract_data["traceability_valid"] = not trace.issues
                    updated_technical_contract_json = json.dumps(technical_contract_data, ensure_ascii=False, indent=2)
                    _save_document(project_id, TECHNICAL_REQUIREMENTS_DOC_KEY, updated_technical_contract_json, spec_id)
                    spec_documents[TECHNICAL_REQUIREMENTS_DOC_KEY] = updated_technical_contract_json
            return
        logger.warning(
            "[CodegenService] Plan de tareas existente inválido para spec %s: %s",
            spec_id,
            "; ".join(task_plan_validation_errors),
        )

    api_key = api_keys.get(provider, "")
    if not api_key:
        spec_documents["tasks_valid"] = False
        logger.warning("[CodegenService] Sin proveedor para regenerar tareas de spec %s", spec_id)
        return

    from app.modules.agents.tools import _save_document

    overview_text = str(spec_documents.get("overview") or "")
    steering_text = str(documents.get("project", {}).get("steering") or "")
    design_files = str(spec_documents.get("design_files") or "")
    design_classes = str(spec_documents.get("design") or "")
    technical_requirements = str(spec_documents.get(TECHNICAL_REQUIREMENTS_DOC_KEY) or "")
    architecture_contract = contract.render_for_prompt()
    incremental_context = contract.render_existing_context(specs or [], implemented_spec_ids or set())
    if workspace is not None:
        incremental_context += workspace_file_summary(workspace)
    incremental_context += "\n" + build_project_context_from_docs(
        documents,
        specs,
        implemented_spec_ids,
        spec_id,
        workspace,
        include_current_spec_on_regeneration=is_regeneration,
    )
    if is_regeneration and regeneration_spec_changes:
        frozen_specs = _frozen_specs_for_changes(specs, implemented_spec_ids, regeneration_spec_changes)
        changes_section = format_regeneration_changes_for_prompt(
            regeneration_spec_changes,
            frozen_specs=frozen_specs,
        )
        incremental_context = (
            changes_section
            + "\n\nINCREMENTAL TASK PLANNING RULES (MANDATORY):\n"
            "- Code already exists in `src/`. Do NOT emit tasks to scaffold or rewrite UNCHANGED requirements.\n"
            "- Emit focused `### TASK-XX:` items ONLY for ADDED, MODIFIED, or REMOVED specification changes above "
            "(plus a new forward Alembic migration task if models/columns change, and regression test tasks).\n"
            "- Reference existing files in `src/` to edit (`edit` existing models, routes, views, tests).\n\n"
            + incremental_context
        )
    validation_errors: list[str] | None = task_plan_validation_errors or None
    tasks_content: str | None = existing_tasks
    candidates = candidate_planning_models(
        user_id=user_id,
        project_id=project_id,
        primary_provider=provider,
        primary_model=model,
        api_keys=api_keys,
    )

    for _attempt in range(3):
        tasks_content = generate_tasks_plan(
            project_id=project_id,
            user_id=user_id,
            spec_id=spec_id,
            spec_name=spec_name,
            spec_description=spec_description,
            spec_dependencies=spec_dependencies,
            overview_text=overview_text,
            requirements_text=requirements_text,
            steering_text=steering_text,
            provider=provider,
            model=model,
            api_key=api_key,
            design_files=design_files,
            design_classes=design_classes,
            architecture_contract=architecture_contract,
            incremental_context=incremental_context,
            technical_requirements=technical_requirements,
            validation_errors=validation_errors,
        )
        if not tasks_content:
            validation_errors = [
                "La respuesta anterior llegó vacía o truncada; consolida en 14-18 tareas muy breves (<=4 líneas c/u)."
            ]
            continue
        tasks_content = normalize_task_plan(tasks_content, contract)
        task_plan_validation_errors = validate_task_plan(
            tasks_content,
            requirements_text,
            contract,
            required_requirement_ids=required_reqs,
        )
        if not task_plan_validation_errors:
            break
        if len(tasks_content) >= 18000:
            task_plan_validation_errors = [
                "EL PLAN ANTERIOR FUE DEMASIADO EXTENSO (riesgo de truncado en 8192 tokens). "
                "Reduce a máximo 18 tareas consolidadas y <=4 líneas breves por tarea.",
                *task_plan_validation_errors,
            ]
        validation_errors = task_plan_validation_errors

    if not tasks_content or task_plan_validation_errors:
        for backup_provider, backup_model, backup_key in candidates[1:]:
            backup_tasks_text = generate_tasks_plan(
                project_id=project_id,
                user_id=user_id,
                spec_id=spec_id,
                spec_name=spec_name,
                spec_description=spec_description,
                spec_dependencies=spec_dependencies,
                overview_text=overview_text,
                requirements_text=requirements_text,
                steering_text=steering_text,
                provider=backup_provider,
                model=backup_model,
                api_key=backup_key,
                design_files=design_files,
                design_classes=design_classes,
                architecture_contract=architecture_contract,
                incremental_context=incremental_context,
                technical_requirements=technical_requirements,
                validation_errors=validation_errors,
            )
            if not backup_tasks_text:
                continue
            backup_tasks_text = normalize_task_plan(backup_tasks_text, contract)
            backup_issues = validate_task_plan(
                backup_tasks_text,
                requirements_text,
                contract,
                required_requirement_ids=required_reqs,
            )
            if not backup_issues:
                tasks_content = backup_tasks_text
                task_plan_validation_errors = []
                logger.info(
                    "[CodegenService] Plan de tareas generado con respaldo %s/%s para spec %s.",
                    backup_provider,
                    backup_model,
                    spec_id,
                )
                break
            if not tasks_content:
                tasks_content = backup_tasks_text
                task_plan_validation_errors = backup_issues

    if not tasks_content:
        spec_documents["tasks_valid"] = False
        logger.warning("[CodegenService] No se pudo regenerar el plan de tareas de spec %s", spec_id)
        return

    _save_document(project_id, "tasks", tasks_content, spec_id)
    spec_documents["tasks"] = tasks_content
    spec_documents["tasks_json"] = tasks_as_json(tasks_content)
    spec_documents["tasks_valid"] = not task_plan_validation_errors
    existing_technical_contract_json = str(spec_documents.get(TECHNICAL_REQUIREMENTS_DOC_KEY) or "")
    if existing_technical_contract_json:
        with contextlib.suppress(ValueError, TypeError, json.JSONDecodeError):
            technical_contract_data = json.loads(existing_technical_contract_json)
            technical_contract_data = with_generation_state(
                technical_contract_data,
                requirements_text=requirements_text,
                tasks_text=tasks_content,
            )
            trace = build_traceability(
                workspace,
                technical_contract_data,
                tasks_content,
                check_artifacts=False,
            )
            technical_contract_data["traceability"] = trace.as_dict()
            technical_contract_data["traceability_valid"] = not trace.issues
            updated_technical_contract_json = json.dumps(technical_contract_data, ensure_ascii=False, indent=2)
            _save_document(project_id, TECHNICAL_REQUIREMENTS_DOC_KEY, updated_technical_contract_json, spec_id)
            spec_documents[TECHNICAL_REQUIREMENTS_DOC_KEY] = updated_technical_contract_json
    if task_plan_validation_errors:
        logger.warning(
            "[CodegenService] Plan de tareas guardado con observaciones para spec %s: %s",
            spec_id,
            "; ".join(task_plan_validation_errors[:8]),
        )
    else:
        logger.info("[CodegenService] Plan de tareas validado y guardado para spec %s", spec_id)
