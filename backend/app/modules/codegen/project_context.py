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


def _truncate_text(value: str, limit: int) -> str:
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
    return _truncate_text("\n".join(lines), MAX_SPEC_CHARS)


def _router_prefixes_from_main(backend: Path) -> dict[str, str]:
    """Extrae el prefijo `/api/{slug}` montado en `main.py` por paquete de módulo."""
    main_py = backend / "main.py"
    if not main_py.exists() or main_py.is_symlink():
        return {}
    try:
        text = main_py.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    alias_to_module: dict[str, str] = {}
    for module_slug, alias in re.findall(
        r"from\s+backend\.([a-zA-Z0-9_]+)\.routes\s+import\s+router(?:\s+as\s+([a-zA-Z0-9_]+))?",
        text,
    ):
        alias_to_module[alias or "router"] = module_slug
    prefixes: dict[str, str] = {}
    for alias, prefix in re.findall(
        r"include_router\(\s*([a-zA-Z0-9_]+)\s*,\s*[^)]*prefix\s*=\s*[\"']([^\"']+)[\"']",
        text,
    ):
        module_slug = alias_to_module.get(alias)
        if module_slug:
            prefixes[module_slug] = prefix.rstrip("/")
    return prefixes


def _priority_sort_key(mod_name: str, priority_slugs: list[str]) -> tuple[int, str]:
    if mod_name in priority_slugs:
        return (priority_slugs.index(mod_name), mod_name)
    if any(auth_keyword in mod_name for auth_keyword in ("acceso", "auth", "usuario", "shared")):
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
            source_path
            for source_path in backend.rglob("*.py")
            if not source_path.is_symlink() and "tests" not in source_path.parts and "__pycache__" not in source_path.parts
        ]
        py_files.sort(
            key=lambda source_path: (
                _priority_sort_key(
                    source_path.relative_to(backend).parts[0] if len(source_path.relative_to(backend).parts) > 1 else "",
                    priorities,
                ),
                source_path.as_posix(),
            )
        )
        routes_per_module_cap = 28
        module_route_counts: dict[str, int] = {}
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
                    if module_route_counts.get(mod_slug, 0) >= routes_per_module_cap:
                        continue
                    module_route_counts[mod_slug] = module_route_counts.get(mod_slug, 0) + 1
                full_route = f"{prefix}{route}" if prefix and not route.startswith(prefix) else route
                routes.append(f"{method.upper()} {full_route}")
            if path.name == "models.py":
                cls_matches = list(re.finditer(r"class\s+(\w+)\s*\(\s*Base\s*\)\s*:", text))
                for match_index, match in enumerate(cls_matches):
                    cls_name = match.group(1)
                    block_end = cls_matches[match_index + 1].start() if match_index + 1 < len(cls_matches) else len(text)
                    block = text[match.end() : block_end]
                    tablename_match = re.search(r"__tablename__\s*=\s*[\"']([^\"']+)[\"']", block)
                    cols = re.findall(r"^\s+([a-zA-Z_]\w*)\s*:\s*Mapped\[", block, re.MULTILINE)[:12]
                    tbl_label = f"[{tablename_match.group(1)}]" if tablename_match else ""
                    cols_label = f"({', '.join(cols)})" if cols else ""
                    models.append(f"{cls_name}{tbl_label}{cols_label}")
            if path.name in ("security.py", "dominio.py", "dependencies.py"):
                mod_name = path.parent.name
                for dep_func_name in re.findall(
                    r"^def\s+(get_[a-zA-Z0-9_]+|autorizar[a-zA-Z0-9_]*|requerir_[a-zA-Z0-9_]+)\s*\(",
                    text,
                    re.MULTILINE,
                ):
                    auth_deps.append(f"backend.{mod_name}.{path.stem}:{dep_func_name}")
                for role_name, role_value in re.findall(
                    r"^(ROL_[A-Z0-9_]+)\b[^=\n]*=\s*[\"']([^\"']+)[\"']",
                    text,
                    re.MULTILINE,
                ):
                    role_consts.append(f"{role_name}='{role_value}'")

    if frontend.exists():
        tsx_files = [
            tsx_path
            for tsx_path in frontend.rglob("*.tsx")
            if not tsx_path.is_symlink() and "tests" not in tsx_path.parts and ".test." not in tsx_path.name
        ]
        tsx_files.sort(
            key=lambda tsx_path: (
                0 if tsx_path.name == "App.tsx" else 1,
                _priority_sort_key(
                    tsx_path.relative_to(frontend).parts[1]
                    if len(tsx_path.relative_to(frontend).parts) > 2 and tsx_path.relative_to(frontend).parts[0] == "views"
                    else "",
                    priorities,
                ),
                tsx_path.as_posix(),
            )
        )
        for path in tsx_files:
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for match in re.finditer(r"path=[\"']([^\"']+)[\"']", text):
                ui_routes.append(match.group(1))
            if any(shared_marker in path.name for shared_marker in ("componentes", "AuthContext", "guardas", "Dashboard", "Layout", "Shell")):
                rel_path = path.relative_to(frontend).as_posix()
                exported = re.findall(
                    r"export\s+(?:default\s+)?(?:function|const)\s+([A-Za-z_]\w*)",
                    text,
                )[:8]
                if exported:
                    ui_shared.append(f"{rel_path}: {', '.join(exported)}")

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
    include_current_spec_on_regeneration: bool = False,
) -> str:
    """Construye contexto de integración desde documentos de proyecto."""
    from app.modules.codegen.contracts import ArchitectureContract

    docs = documents.get("specs", {}) if isinstance(documents, dict) else {}
    spec_list = specs or []
    current_id = str(spec_id or "")
    implemented = implemented_spec_ids or set()
    previous = [
        spec for spec in spec_list
        if str(spec.get("id")) in implemented
        and (include_current_spec_on_regeneration or str(spec.get("id")) != current_id)
    ]

    # Priorizar dependencias directas de la spec actual, luego el módulo base y specs más recientes.
    current_spec = next((spec_entry for spec_entry in spec_list if str(spec_entry.get("id")) == current_id), {})
    raw_deps = {str(dep_entry).strip().lower() for dep_entry in (current_spec.get("dependencies") or []) if dep_entry}

    def _is_direct_dep(spec: dict[str, Any]) -> bool:
        spec_identifier = str(spec.get("id") or "").strip().lower()
        spec_name = str(spec.get("name") or "").strip().lower()
        return spec_identifier in raw_deps or spec_name in raw_deps

    direct_deps = [spec_entry for spec_entry in previous if _is_direct_dep(spec_entry)]
    other_prev = [spec_entry for spec_entry in previous if not _is_direct_dep(spec_entry)]
    ordered_previous = [*direct_deps, *reversed(other_prev)]
    priority_slugs = [
        ArchitectureContract.for_spec(str(spec_entry.get("name") or ""), str(spec_entry.get("id") or "")).module_slug
        for spec_entry in ordered_previous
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

    return _truncate_text(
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
    """Construye contexto de integración para una spec nueva o en regeneración."""
    return build_project_context_from_docs(
        task.documents,
        task.specs,
        task.implemented_spec_ids,
        task.spec_id,
        workspace,
        max_chars=max_chars,
        include_current_spec_on_regeneration=bool(getattr(task, "is_regeneration", False)),
    )
