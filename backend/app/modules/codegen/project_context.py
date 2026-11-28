"""Contexto incremental compacto para generación de nuevas specs.

Combina dos fuentes:
- contratos técnicos de specs ya implementadas (intención y acuerdos);
- APIs, modelos y rutas que existen realmente en el workspace (estado actual).

El contrato de la spec actual se inyecta completo por separado. Este módulo
solo aporta contexto de integración y evita que OpenCode tenga que leer todos
los contratos y archivos anteriores.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.modules.codegen.schemas import CodegenTask

MAX_SPEC_CHARS = 2200
MAX_TOTAL_CHARS = 18000


def _clip(value: str, limit: int) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _unique(values: list[str], *, limit: int = 40) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        normalized = str(value or "").strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
        if len(result) >= limit:
            break
    return result


def _contract_summary(spec: dict[str, Any], raw: str) -> str:
    try:
        contract = json.loads(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        return ""
    if not isinstance(contract, dict):
        return ""

    apis: list[str] = []
    data_rules: list[str] = []
    security_rules: list[str] = []
    business_goals: list[str] = []
    tests: list[str] = []
    for requirement in contract.get("requirements", []) or []:
        if not isinstance(requirement, dict):
            continue
        goal = str(requirement.get("business_goal") or "").strip()
        if goal:
            business_goals.append(f"{requirement.get('id', 'REQ')}: {goal}")
        apis.extend(str(item) for item in (requirement.get("api_contracts") or []))
        data_rules.extend(str(item) for item in (requirement.get("data_rules") or []))
        security_rules.extend(str(item) for item in (requirement.get("security_rules") or []))
        tests.extend(str(item) for item in (requirement.get("required_tests") or []))

    quality = contract.get("quality") if isinstance(contract.get("quality"), dict) else {}
    ui = contract.get("ui") if isinstance(contract.get("ui"), dict) else {}
    ui_routes = [str(item) for item in (ui.get("routes") or [])]
    has_auth = bool(quality.get("has_auth"))
    has_ui = bool(quality.get("has_ui"))

    lines = [f"### {spec.get('name') or 'Módulo'} (`{spec.get('id')}`)"]
    if business_goals:
        lines.append("- Objetivos: " + "; ".join(_unique(business_goals, limit=6)))
    if apis:
        lines.append("- API: " + "; ".join(_unique(apis, limit=16)))
    if data_rules:
        lines.append("- Datos/reglas: " + "; ".join(_unique(data_rules, limit=10)))
    if has_auth and security_rules:
        lines.append("- Seguridad: " + "; ".join(_unique(security_rules, limit=8)))
    if has_ui and ui_routes:
        lines.append("- UI: " + "; ".join(_unique(ui_routes, limit=12)))
    if quality:
        flags = [
            f"UI={'sí' if has_ui else 'no'}",
            f"API={'sí' if quality.get('has_api') else 'no'}",
            f"BD={'sí' if quality.get('has_database') else 'no'}",
            f"auth={'sí' if has_auth else 'no'}",
            f"E2E={'sí' if (quality.get('e2e') or {}).get('required') else 'no'}",
        ]
        lines.append("- Quality: " + ", ".join(flags))
    return _clip("\n".join(lines), MAX_SPEC_CHARS)


def _router_prefixes_from_main(backend: Path) -> dict[str, str]:
    """Extrae el prefijo `/api/{slug}` montado en `main.py` por paquete de módulo."""
    main_py = backend / "main.py"
    if not main_py.exists() or main_py.is_symlink():
        return {}
    try:
        text = main_py.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    alias_to_mod: dict[str, str] = {}
    for mod, alias in re.findall(
        r"from\s+backend\.([a-zA-Z0-9_]+)\.routes\s+import\s+router(?:\s+as\s+([a-zA-Z0-9_]+))?",
        text,
    ):
        alias_to_mod[alias or "router"] = mod
    prefixes: dict[str, str] = {}
    for alias, prefix in re.findall(
        r"include_router\(\s*([a-zA-Z0-9_]+)\s*,\s*[^)]*prefix\s*=\s*[\"']([^\"']+)[\"']",
        text,
    ):
        mod = alias_to_mod.get(alias)
        if mod:
            prefixes[mod] = prefix.rstrip("/")
    return prefixes


def _priority_sort_key(mod_name: str, priority_slugs: list[str]) -> tuple[int, str]:
    if mod_name in priority_slugs:
        return (priority_slugs.index(mod_name), mod_name)
    if any(k in mod_name for k in ("acceso", "auth", "usuario", "shared")):
        return (len(priority_slugs), mod_name)
    return (len(priority_slugs) + 1, mod_name)


def _code_summary(workspace: Path | None, *, priority_slugs: list[str] | None = None) -> str:
    if workspace is None or not workspace.exists():
        return ""

    backend = workspace / "src" / "backend" / "backend"
    frontend = workspace / "src" / "frontend" / "src"
    priorities = list(priority_slugs or [])
    routes: list[str] = []
    models: list[str] = []
    auth_deps: list[str] = []
    role_consts: list[str] = []
    ui_routes: list[str] = []
    ui_shared: list[str] = []

    route_re = re.compile(
        r"@(?:router|app)\.(get|post|put|patch|delete|options|head)\(\s*[\"']([^\"']+)",
        re.IGNORECASE,
    )
    if backend.exists():
        router_prefixes = _router_prefixes_from_main(backend)
        py_files = [
            p
            for p in backend.rglob("*.py")
            if not p.is_symlink() and "tests" not in p.parts and "__pycache__" not in p.parts
        ]
        py_files.sort(
            key=lambda p: (
                _priority_sort_key(
                    p.relative_to(backend).parts[0] if len(p.relative_to(backend).parts) > 1 else "",
                    priorities,
                ),
                p.as_posix(),
            )
        )
        per_mod_route_cap = 28
        per_mod_counts: dict[str, int] = {}
        for path in py_files:
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            rel_parts = path.relative_to(backend).parts
            mod_slug = rel_parts[0] if len(rel_parts) > 1 else ""
            prefix = router_prefixes.get(mod_slug, "")
            for method, route in route_re.findall(text):
                if mod_slug:
                    if per_mod_counts.get(mod_slug, 0) >= per_mod_route_cap:
                        continue
                    per_mod_counts[mod_slug] = per_mod_counts.get(mod_slug, 0) + 1
                full_route = f"{prefix}{route}" if prefix and not route.startswith(prefix) else route
                routes.append(f"{method.upper()} {full_route}")
            if path.name == "models.py":
                cls_matches = list(re.finditer(r"class\s+(\w+)\s*\(\s*Base\s*\)\s*:", text))
                for idx, match in enumerate(cls_matches):
                    cls_name = match.group(1)
                    end = cls_matches[idx + 1].start() if idx + 1 < len(cls_matches) else len(text)
                    block = text[match.end() : end]
                    tbl_m = re.search(r"__tablename__\s*=\s*[\"']([^\"']+)[\"']", block)
                    cols = re.findall(r"^\s+([a-zA-Z_]\w*)\s*:\s*Mapped\[", block, re.MULTILINE)[:12]
                    tbl_label = f"[{tbl_m.group(1)}]" if tbl_m else ""
                    cols_label = f"({', '.join(cols)})" if cols else ""
                    models.append(f"{cls_name}{tbl_label}{cols_label}")
            if path.name in ("security.py", "dominio.py", "dependencies.py"):
                mod_name = path.parent.name
                for fn in re.findall(
                    r"^def\s+(get_[a-zA-Z0-9_]+|autorizar[a-zA-Z0-9_]*|requerir_[a-zA-Z0-9_]+)\s*\(",
                    text,
                    re.MULTILINE,
                ):
                    auth_deps.append(f"backend.{mod_name}.{path.stem}:{fn}")
                for const, val in re.findall(
                    r"^(ROL_[A-Z0-9_]+)\b[^=\n]*=\s*[\"']([^\"']+)[\"']",
                    text,
                    re.MULTILINE,
                ):
                    role_consts.append(f"{const}='{val}'")

    if frontend.exists():
        tsx_files = [
            p
            for p in frontend.rglob("*.tsx")
            if not p.is_symlink() and "tests" not in p.parts and ".test." not in p.name
        ]
        tsx_files.sort(
            key=lambda p: (
                0 if p.name == "App.tsx" else 1,
                _priority_sort_key(
                    p.relative_to(frontend).parts[1]
                    if len(p.relative_to(frontend).parts) > 2 and p.relative_to(frontend).parts[0] == "views"
                    else "",
                    priorities,
                ),
                p.as_posix(),
            )
        )
        for path in tsx_files:
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for match in re.finditer(r"path=[\"']([^\"']+)[\"']", text):
                ui_routes.append(match.group(1))
            if any(k in path.name for k in ("componentes", "AuthContext", "guardas", "Dashboard", "Layout", "Shell")):
                rel = path.relative_to(frontend).as_posix()
                exported = re.findall(
                    r"export\s+(?:default\s+)?(?:function|const)\s+([A-Za-z_]\w*)",
                    text,
                )[:8]
                if exported:
                    ui_shared.append(f"{rel}: {', '.join(exported)}")

    if not routes and not models and not ui_routes and not auth_deps and not ui_shared:
        return ""

    lines = ["### Estado real del código"]
    if routes:
        lines.append("- Endpoints existentes: " + "; ".join(_unique(routes, limit=120)))
    if models:
        lines.append("- Modelos existentes: " + "; ".join(_unique(models, limit=60)))
    if auth_deps:
        lines.append("- Auth/Dependencias compartidas: " + "; ".join(_unique(auth_deps, limit=20)))
    if role_consts:
        lines.append("- Roles definidos: " + ", ".join(_unique(role_consts, limit=16)))
    if ui_routes:
        lines.append("- Rutas frontend existentes: " + "; ".join(_unique(ui_routes, limit=60)))
    if ui_shared:
        lines.append("- UI compartida reutilizable: " + "; ".join(_unique(ui_shared, limit=16)))
    return "\n".join(lines)


def build_project_context_from_docs(
    documents: dict[str, Any],
    specs: list[dict[str, Any]] | None,
    implemented_spec_ids: set[str] | None,
    spec_id: str | None,
    workspace: Path | None = None,
    *,
    max_chars: int = MAX_TOTAL_CHARS,
) -> str:
    """Construye contexto de integración desde documentos de proyecto."""
    from app.modules.codegen.contracts import ArchitectureContract

    docs = documents.get("specs", {}) if isinstance(documents, dict) else {}
    spec_list = specs or []
    current_id = str(spec_id or "")
    implemented = implemented_spec_ids or set()
    previous = [
        spec for spec in spec_list
        if str(spec.get("id")) in implemented and str(spec.get("id")) != current_id
    ]

    # Priorizar dependencias directas de la spec actual, luego el módulo base y specs más recientes.
    current_spec = next((s for s in spec_list if str(s.get("id")) == current_id), {})
    raw_deps = {str(d).strip().lower() for d in (current_spec.get("dependencies") or []) if d}

    def _is_direct_dep(spec: dict[str, Any]) -> bool:
        sid = str(spec.get("id") or "").strip().lower()
        sname = str(spec.get("name") or "").strip().lower()
        return sid in raw_deps or sname in raw_deps

    direct_deps = [s for s in previous if _is_direct_dep(s)]
    other_prev = [s for s in previous if not _is_direct_dep(s)]
    ordered_previous = [*direct_deps, *reversed(other_prev)]
    priority_slugs = [
        ArchitectureContract.for_spec(str(s.get("name") or ""), str(s.get("id") or "")).module_slug
        for s in ordered_previous
    ]

    sections: list[str] = []
    # Solo resumimos el código en disco cuando existen specs previas aprobadas;
    # si es la primera spec (p. ej. tras reset con restos previos), no inducir a
    # reutilizar ni preservar código no aprobado.
    if ordered_previous:
        code_summary = _code_summary(workspace, priority_slugs=priority_slugs)
        if code_summary:
            sections.append(code_summary)

    for spec in ordered_previous:
        raw = str((docs.get(str(spec.get("id")), {}) or {}).get("technical_requirements") or "")
        summary = _contract_summary(spec, raw)
        if summary:
            sections.append(summary)

    if not sections:
        return (
            "=== CONTEXTO DEL PROYECTO ===\n"
            "No hay specs implementadas ni código existente. Esta es la primera spec; "
            "no inventes autenticación, roles, integraciones externas ni datos de otras áreas."
        )

    return _clip(
        "=== CONTEXTO DEL PROYECTO (specs previas + código actual) ===\n"
        "Usa este contexto para integrarte. No reimplementes módulos existentes ni "
        "modifiques archivos de specs previas salvo que la tarea actual lo indique. "
        "Si el contrato previo y el código actual difieren, usa el código para la "
        "integración y reporta la discrepancia en tu resumen.\n\n"
        + "\n\n".join(sections),
        max_chars,
    )



def build_project_context(
    task: CodegenTask,
    workspace: Path | None = None,
    *,
    max_chars: int = MAX_TOTAL_CHARS,
) -> str:
    """Construye contexto de integración para una spec nueva."""
    return build_project_context_from_docs(
        task.documents,
        task.specs,
        task.implemented_spec_ids,
        task.spec_id,
        workspace,
        max_chars=max_chars,
    )
