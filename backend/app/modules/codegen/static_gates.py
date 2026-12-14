"""Validaciones estáticas deterministas del código generado por KOSMO.

Módulo autocontenido (solo librería estándar de Python) que sirve como fuente
única tanto para el verificador de KOSMO como para `.kosmo/check.py` dentro del
workspace de OpenCode, evitando reglas ocultas que causen reintentos a ciegas.
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

TEST_NAME_RE = re.compile(r"\btest_[A-Za-z0-9_]+\b")
TASK_HEADING_RE = re.compile(r"(?m)^###\s+(TASK-[^\n]+)\n")
TASK_FIELD_RE = re.compile(r"^-\s+\*\*(.+?):\*\*\s*(.*)$", re.MULTILINE)
TASK_PATH_RE = re.compile(r"(?<!\w)(src/[A-Za-z0-9_./{}@+\-]+)")
TASK_REQ_RE = re.compile(r"\bREQ-(\d+)\b", re.IGNORECASE)
LEGACY_BACKEND_PATHS = (
    "src/backend/app",
    "src/backend/main.py",
    "src/backend/database.py",
    "src/backend/models",
    "src/backend/routers",
    "src/backend/schemas",
    "src/backend/services",
)
LEGACY_FRONTEND_PATHS = (
    "src/frontend/src/pages",
    "src/frontend/src/components",
)
_LOGIN_CLASS_RE = re.compile(r"(login|signin|sign_in|auth|token|credential)", re.IGNORECASE)
_CREATE_CLASS_RE = re.compile(r"(register|signup|sign_up|create)", re.IGNORECASE)
_UPDATE_CLASS_RE = re.compile(r"(update|patch|edit)", re.IGNORECASE)


def read_generated_text(path: Path, max_bytes: int = 2_000_000) -> str:
    """Read a regular, bounded generated file; never follow symlinks or FIFOs."""
    try:
        info = path.lstat()
    except OSError:
        return ""
    if not stat.S_ISREG(info.st_mode) or info.st_size > max_bytes:
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _resolve_db_engine(workspace: Path | None = None) -> str:
    """Resuelve el motor objetivo ('sqlite' | 'postgres') sin acoplar .kosmo/check.py a app.*."""
    env_val = os.environ.get("KOSMO_DB_ENGINE", "").strip().lower()
    if env_val in ("sqlite", "postgres", "postgresql"):
        return "postgres" if env_val == "postgresql" else env_val
    if workspace is not None:
        meta_path = workspace / ".kosmo" / "spec_meta.json"
        if meta_path.exists():
            try:
                meta = json.loads(read_generated_text(meta_path))
                raw_meta = str(meta.get("db_engine") or "").strip().lower()
                if raw_meta in ("sqlite", "postgres", "postgresql"):
                    return "postgres" if raw_meta == "postgresql" else raw_meta
            except (OSError, ValueError, TypeError):
                pass
    try:
        from app.core.config import settings

        raw = str(getattr(settings, "codegen_db_engine", "sqlite") or "sqlite").strip().lower()
        return "postgres" if raw in ("postgres", "postgresql") else "sqlite"
    except Exception:
        return "sqlite"


def _workspace_from_backend_root(root: Path) -> Path | None:
    for candidate in (root, root.parent, root.parent.parent, root.parent.parent.parent):
        if (candidate / ".kosmo" / "spec_meta.json").exists() or (candidate / "src" / "backend").is_dir():
            return candidate
    return None


def _sqlite_compatibility_issues(workspace: Path, *, scope: str = "all") -> list[str]:
    """Detecta tipos SQL y sentencias exclusivas de PostgreSQL cuando el proyecto usa SQLite."""
    if _resolve_db_engine(workspace) != "sqlite":
        return []
    issues: list[str] = []
    backend_pkg = workspace / "src" / "backend" / "backend"
    if backend_pkg.exists():
        for py_file in sorted(backend_pkg.rglob("*.py")):
            if "tests" in py_file.parts:
                continue
            text = read_generated_text(py_file)
            if not text:
                continue
            rel = py_file.relative_to(workspace)
            if "sqlalchemy.dialects.postgresql" in text:
                issues.append(
                    f"{rel}: importa `sqlalchemy.dialects.postgresql` (incompatible con SQLite); "
                    "usa tipos SQLAlchemy portables (`sa.Uuid(as_uuid=True)`, `sa.JSON`, `sa.String`)."
                )
            if py_file.name == "models.py" and re.search(
                r"\b(?:sa\.)?Enum\([^)]*native_enum\s*=\s*False",
                text,
                re.DOTALL,
            ):
                issues.append(
                    f"{rel}: usa `Enum(..., native_enum=False)` en SQLite; "
                    "usa `sa.String(N)` y valida valores en Pydantic/servicios para evitar CHECK constraints desfasados en Alembic."
                )
            if scope in ("backend", "all"):
                if re.search(r"DROP\s+SCHEMA\b.*\bCASCADE", text, re.IGNORECASE):
                    issues.append(
                        f"{rel}: usa `DROP SCHEMA ... CASCADE` (exclusivo de PostgreSQL) incompatible con SQLite."
                    )
                if re.search(r"TRUNCATE\s+TABLE\b.*\bCASCADE", text, re.IGNORECASE):
                    issues.append(
                        f"{rel}: usa `TRUNCATE TABLE ... CASCADE` (incompatible con SQLite); usa DELETE ORM/Core."
                    )
                if "::jsonb" in text.lower() or "::uuid" in text.lower():
                    issues.append(
                        f"{rel}: usa cast SQL tipo `::jsonb`/`::uuid` exclusivo de PostgreSQL e incompatible con SQLite."
                    )

    if scope in ("backend", "all"):
        backend_tests = workspace / "src" / "backend" / "tests"
        if backend_tests.exists():
            for test_file in sorted(backend_tests.rglob("*.py")):
                text = read_generated_text(test_file)
                if not text:
                    continue
                lowered = text.lower()
                rel = test_file.relative_to(workspace)
                if (
                    re.search(r"TRUNCATE\s+(?:TABLE\s+)?[^\n]*CASCADE", text, re.IGNORECASE)
                    and "postgresql" not in lowered
                    and "sqlite" not in lowered
                ):
                    issues.append(
                        f"{rel}: ejecuta `TRUNCATE ... CASCADE` sin detectar dialecto (fallará en SQLite); "
                        "usa `DELETE` en orden inverso de `Base.metadata.sorted_tables`."
                    )
    return issues


def _backend_py_files(workspace: Path) -> list[Path]:
    backend_pkg = workspace / "src" / "backend" / "backend"
    if not backend_pkg.exists():
        return []
    return [py_file for py_file in backend_pkg.rglob("*.py") if "tests" not in py_file.parts]


def deploy_contract_fatal(workspace: Path, *, include_frontend: bool = True) -> list[str]:
    """Violaciones ESTRUCTURALES (la app no desplegaría): bloquean el push."""
    violations: list[str] = []
    backend_root = workspace / "src" / "backend"
    frontend = workspace / "src" / "frontend"

    if not (backend_root / "backend" / "__init__.py").exists():
        violations.append(
            "Falta src/backend/backend/__init__.py (el paquete Python DEBE llamarse 'backend')"
        )
    main_file = backend_root / "backend" / "main.py"
    if main_file.exists():
        main_text = read_generated_text(main_file)
        if "/health" not in main_text:
            violations.append("src/backend/backend/main.py no expone GET /health (health check de Render)")
        if "CORSMiddleware" not in main_text:
            violations.append("src/backend/backend/main.py no configura CORSMiddleware (requerido para Render)")
        if (
            re.search(r"allow_origin_regex\s*=\s*[^,\n]*onrender\\?\.com", main_text)
            and "allow_credentials=True" in main_text
        ):
            violations.append(
                "src/backend/backend/main.py usa `allow_origin_regex` wildcard `*.onrender.com` con `allow_credentials=True`; "
                "usa orígenes explícitos vía BACKEND_CORS_ORIGINS."
            )
    else:
        violations.append("No existe src/backend/backend/main.py")

    if not include_frontend:
        return violations

    api_dir = frontend / "src" / "api"
    if api_dir.exists():
        found = any(
            "import.meta.env.VITE_API_URL" in read_generated_text(api_file)
            for api_file in api_dir.glob("*.ts*")
        )
        if not found:
            violations.append(
                "El api client en src/frontend/src/api/ no usa import.meta.env.VITE_API_URL ?? '/api'"
            )
    else:
        violations.append("No existe src/frontend/src/api/ (cliente API)")

    frontend_src = frontend / "src"
    if frontend_src.exists():
        localhost_pattern = re.compile(r"https?://(localhost|127\.0\.0\.1)", re.IGNORECASE)
        bad_files = []
        for ts_file in frontend_src.rglob("*.ts*"):
            if (
                "tests" in ts_file.parts
                or "test" in ts_file.parts
                or ".test." in ts_file.name
                or ".spec." in ts_file.name
                or "node_modules" in ts_file.parts
            ):
                continue
            content = _strip_ts_comments(read_generated_text(ts_file))
            if localhost_pattern.search(content):
                bad_files.append(ts_file.name)
        if bad_files:
            violations.append(
                f"Se detectó 'localhost' o '127.0.0.1' hardcodeado en frontend ({', '.join(bad_files[:3])}). "
                "Usa apiRequest de '@/api/client' o import.meta.env.VITE_API_URL."
            )

    return violations


def deploy_contract_warnings(workspace: Path) -> list[str]:
    """Advertencias de CONFIGURACIÓN (no bloquean): se avisan y el push continúa."""
    warnings: list[str] = []
    py_files = _backend_py_files(workspace)
    if py_files:
        all_text = "\n".join(read_generated_text(py_file).lower() for py_file in py_files)
        if "cors_origins" not in all_text:
            warnings.append(
                "CORS no proviene de variable de entorno (usa settings/os.environ: BACKEND_CORS_ORIGINS)"
            )
        if "database_url" not in all_text:
            db_engine = _resolve_db_engine(workspace)
            warnings.append(
                "La BD no lee DATABASE_URL del entorno (Render usa PostgreSQL)"
                if db_engine == "postgres"
                else "La BD no lee DATABASE_URL del entorno"
            )
        # No bloqueante al publicar: schemas *Out definidos sin response_model= en routes.py del mismo módulo
        backend_pkg = workspace / "src" / "backend" / "backend"
        if backend_pkg.is_dir():
            for mod_dir in sorted(subdir for subdir in backend_pkg.iterdir() if subdir.is_dir() and subdir.name != "__pycache__"):
                schemas_py = mod_dir / "schemas.py"
                routes_py = mod_dir / "routes.py"
                if not (schemas_py.is_file() and routes_py.is_file()):
                    continue
                s_text = read_generated_text(schemas_py)
                r_text = read_generated_text(routes_py)
                if (
                    re.search(r"^\s*class\s+[A-Z]\w*Out\s*\(", s_text, re.MULTILINE)
                    and "@router." in r_text
                    and "response_model=" not in r_text
                ):
                    warnings.append(
                        f"src/backend/backend/{mod_dir.name}/routes.py: define schemas `*Out` en schemas.py pero no declara `response_model=` en sus rutas."
                    )
    else:
        warnings.append("No hay paquete Python que revisar (src/backend/backend/)")
    return warnings


def _singularize_entity(entity: str) -> str:
    if len(entity) > 4 and entity.endswith("ies"):
        return f"{entity[:-3]}y"
    if len(entity) > 4 and entity.endswith(("ches", "shes", "xes", "zes", "sses", "tuses", "puses", "buses")):
        return entity[:-2]
    if entity.endswith("s") and not entity.endswith(("ss", "us", "is")) and len(entity) > 3:
        return entity[:-1]
    return entity


def _spec_has_ui(workspace: Path, spec_id: str | None) -> bool:
    if not spec_id:
        return True
    quality_path = workspace / ".kosmo" / "specs" / spec_id / "quality.json"
    if quality_path.exists():
        try:
            data = json.loads(read_generated_text(quality_path))
            if isinstance(data, dict) and data.get("has_ui") is False:
                return False
        except (OSError, ValueError, TypeError):
            pass
    return True


def check_api_frontend_parity(workspace: Path, spec_id: str | None) -> list[str]:
    """Verifica que los recursos de negocio expuestos en backend tengan cobertura en frontend."""
    if not spec_id or not _spec_has_ui(workspace, spec_id):
        return []

    backend_pkg = workspace / "src" / "backend" / "backend"
    frontend_src = workspace / "src" / "frontend" / "src"
    if not backend_pkg.exists() or not frontend_src.exists():
        return []

    route_regex = re.compile(
        r'@(?:router|app)\.(?:get|post|put|delete|patch|options|head)\(\s*(?:r?["\'](?P<path>[^"\']*)["\'])',
        re.IGNORECASE,
    )

    infra_segments = {
        "api", "v1", "v2", "v3", "health", "docs", "redoc", "openapi", "openapi.json",
        "metrics", "auth", "setup", "me", "token", "status", "ping", "version",
        "logout", "login", "initialize", "signin", "signup", "register",
        "dashboard", "stats", "summary", "overview", "profile", "refresh",
        "settings", "config", "search",
    }

    meta_path = workspace / ".kosmo" / "spec_meta.json"
    scoped_dir: Path | None = None
    if meta_path.exists():
        try:
            meta = json.loads(read_generated_text(meta_path))
            if isinstance(meta, dict) and str(meta.get("spec_id") or "") == str(spec_id):
                slug = str(meta.get("module_slug") or "").strip()
                if slug and (backend_pkg / slug).is_dir():
                    scoped_dir = backend_pkg / slug
        except (OSError, ValueError, TypeError):
            pass

    router_prefix_re = re.compile(
        r'APIRouter\([^)]*?\bprefix\s*=\s*["\']([^"\']+)["\']',
        re.DOTALL,
    )
    include_prefix_re = re.compile(
        r'include_router\(\s*(?P<target>[a-zA-Z0-9_\.]+)[^)]*?\bprefix\s*=\s*["\'](?P<prefix>[^"\']+)["\']',
        re.DOTALL,
    )
    main_prefixes: list[str] = []
    main_py = backend_pkg / "main.py"
    if main_py.exists():
        main_content = read_generated_text(main_py)
        for include_match in include_prefix_re.finditer(main_content):
            pref = include_match.group("prefix").strip()
            if pref:
                main_prefixes.append(pref)

    scan_roots = [scoped_dir] if scoped_dir is not None else [backend_pkg]
    primary_entities: set[str] = set()
    sub_routes: set[str] = set()
    for scan_root in scan_roots:
        for backend_file in scan_root.rglob("*.py"):
            if "tests" in backend_file.parts:
                continue
            content = read_generated_text(backend_file)
            pref_match = router_prefix_re.search(content)
            local_prefix = pref_match.group(1).strip() if pref_match else ""
            if not local_prefix and scoped_dir is not None and len(main_prefixes) == 1:
                local_prefix = main_prefixes[0]
            for route_match in route_regex.finditer(content):
                raw_path = route_match.group("path")
                full_path = f"{local_prefix.rstrip('/')}/{raw_path.lstrip('/')}" if local_prefix else raw_path
                segments = [path_segment.strip().lower() for path_segment in full_path.split("/") if path_segment.strip()]
                for path_segment in segments:
                    if path_segment.startswith("{"):
                        continue
                    if path_segment not in infra_segments and len(path_segment) > 2:
                        primary_entities.add(path_segment)
                        break
                raw_segments = [path_segment.strip().lower() for path_segment in raw_path.split("/") if path_segment.strip()]
                static_raw = [
                    path_segment
                    for path_segment in raw_segments
                    if not path_segment.startswith("{") and path_segment not in {"api", "v1", "v2", "v3", "health"}
                ]
                if len(static_raw) >= 2 or (
                    len(raw_segments) >= 2 and any(raw_segment.startswith("{") for raw_segment in raw_segments[:-1]) and not raw_segments[-1].startswith("{")
                ):
                    last_seg = static_raw[-1] if static_raw else ""
                    if last_seg and len(last_seg) > 2:
                        sub_routes.add(f"/{last_seg}")

    if not primary_entities:
        return []

    consumer_texts: list[str] = []
    for frontend_file in frontend_src.rglob("*.ts*"):
        if "tests" in frontend_file.parts or "node_modules" in frontend_file.parts:
            continue
        rel_parts = frontend_file.relative_to(frontend_src).parts
        if rel_parts and rel_parts[0] == "api":
            continue
        consumer_texts.append(read_generated_text(frontend_file).lower())
    all_frontend = "\n".join(consumer_texts)

    # También considera cubiertas las sub-rutas invocadas desde `src/api/*.ts` cuando algún
    # componente/vista importa al menos un símbolo de ese cliente API.
    api_dir = frontend_src / "api"
    api_extra_texts: list[str] = []
    if api_dir.is_dir():
        export_sym_re = re.compile(
            r"export\s+(?:async\s+)?function\s+([a-zA-Z_]\w*)|export\s+const\s+([a-zA-Z_]\w*)\s*=\s*(?:async\s*)?\("
        )
        for api_file in api_dir.glob("*.ts*"):
            if api_file.name == "client.ts" or _is_test_or_vendor(api_file):
                continue
            api_text = read_generated_text(api_file)
            exported_syms = [fn_name or const_name for fn_name, const_name in export_sym_re.findall(api_text) if fn_name or const_name]
            if any(re.search(rf"\b{re.escape(symbol.lower())}\b", all_frontend) for symbol in exported_syms):
                api_extra_texts.append(api_text.lower())
    all_wired_frontend = "\n".join([all_frontend, *api_extra_texts])

    missing_entities: list[str] = []
    for entity in sorted(primary_entities):
        singular = _singularize_entity(entity)
        pattern = re.compile(
            rf'(/{entity}(\b|/|"|\'|`)|api\.{entity}|get{entity}|create{entity}|update{entity}|{entity}page|{entity}list|{entity}table|{entity}form|{entity}view|{singular}page|{singular}list|{singular}table|{singular}card|{singular}modal|{singular}view)',
            re.IGNORECASE,
        )
        if not pattern.search(all_frontend):
            missing_entities.append(entity)

    backend_only_routes: set[str] = set()
    tech_path = workspace / ".kosmo" / "specs" / spec_id / "technical_requirements.json"
    if tech_path.is_file():
        with contextlib.suppress(OSError, ValueError, TypeError):
            tech_data = json.loads(read_generated_text(tech_path))
            for requirement in tech_data.get("requirements", []) or []:
                if not isinstance(requirement, dict):
                    continue
                ui_obs = requirement.get("ui_obligations") or []
                if isinstance(ui_obs, list) and any("backend_only" in str(obligation).lower() for obligation in ui_obs):
                    for endpoint_entry in requirement.get("api_contracts") or []:
                        for endpoint_segment in re.findall(r"/([a-z0-9_-]{3,})", str(endpoint_entry).lower()):
                            backend_only_routes.add(f"/{endpoint_segment}")

    missing_sub_routes = [
        sub_route
        for sub_route in sorted(sub_routes)
        if sub_route not in backend_only_routes
        and sub_route not in all_wired_frontend
        and sub_route.lstrip("/") not in backend_only_routes
    ]

    violations: list[str] = []
    if missing_entities:
        if len(missing_entities) == len(primary_entities):
            violations.append(
                f"Paridad API-Frontend violada: El backend define endpoints para '{', '.join(missing_entities)}', "
                "pero el frontend no implementó ninguna vista, formulario, tabla ni llamadas para gestionarlos."
            )
        else:
            violations.append(
                f"Paridad API-Frontend incompleta: Faltan componentes o llamadas en frontend para las rutas de: {', '.join(missing_entities)}"
            )
    if missing_sub_routes and any("<" in consumer_text for consumer_text in consumer_texts):
        violations.append(
            "Paridad Endpoint-UI incompleta: el backend expone sub-rutas/acciones sin pantalla o botón conectado en React: "
            + ", ".join(missing_sub_routes[:8])
        )

    return violations


def check_spec_implementation(workspace: Path, spec_id: str | None, spec_name: str | None) -> list[str]:
    """Detecta si el agente salió prematuramente sin implementar los archivos del módulo."""
    if not spec_id:
        return []

    backend_pkg = workspace / "src" / "backend" / "backend"
    if not backend_pkg.exists():
        return ["No existe la carpeta del paquete Python src/backend/backend/"]

    meta_slug: str | None = None
    has_prior_specs = False
    meta_path = workspace / ".kosmo" / "spec_meta.json"
    if meta_path.exists():
        try:
            meta = json.loads(read_generated_text(meta_path))
            if isinstance(meta, dict) and str(meta.get("spec_id") or "") == str(spec_id):
                meta_slug = str(meta.get("module_slug") or "").strip() or None
        except (OSError, ValueError, TypeError):
            pass
    proj_manifest = workspace / "specs" / "project" / "manifest.json"
    if proj_manifest.exists():
        try:
            mdata = json.loads(read_generated_text(proj_manifest))
            prior_ids = {
                str(spec_entry.get("id"))
                for spec_entry in (mdata.get("specs") or [])
                if isinstance(spec_entry, dict) and spec_entry.get("implemented") and str(spec_entry.get("id")) != str(spec_id)
            }
            has_prior_specs = bool(prior_ids)
        except (OSError, ValueError, TypeError):
            pass

    base_py_files = {"__init__.py", "database.py", "main.py"}
    scoped_backend = (backend_pkg / meta_slug) if (has_prior_specs and meta_slug) else backend_pkg
    custom_py_files = (
        [
            py_file for py_file in scoped_backend.rglob("*.py")
            if py_file.name != "__init__.py" and "tests" not in py_file.parts
        ]
        if scoped_backend.exists()
        else []
    )
    if not has_prior_specs:
        custom_py_files = [py_file for py_file in custom_py_files if py_file.name not in base_py_files]

    main_py = backend_pkg / "main.py"
    has_router_included = False
    if main_py.exists():
        main_content = read_generated_text(main_py)
        has_router_included = (
            f"backend.{meta_slug}" in main_content
            if (has_prior_specs and meta_slug)
            else "include_router" in main_content
        )

    violations: list[str] = []
    if not custom_py_files and (not has_router_included or has_prior_specs):
        violations.append(
            f"El módulo funcional '{spec_name}' no fue implementado en backend: "
            "no se crearon archivos .py del módulo en src/backend/backend/ ni se registraron routers con include_router en main.py"
        )

    frontend_src = workspace / "src" / "frontend" / "src"
    if frontend_src.exists() and _spec_has_ui(workspace, spec_id):
        if has_prior_specs and meta_slug:
            scoped_fe = frontend_src / "views" / meta_slug
            slug_mentioned = any(
                meta_slug in read_generated_text(frontend_file).lower()
                for frontend_file in frontend_src.rglob("*.ts*")
                if frontend_file.is_file() and "tests" not in frontend_file.parts and "node_modules" not in frontend_file.parts
            )
            if not (scoped_fe.exists() and any(scoped_fe.rglob("*.ts*"))) and not slug_mentioned:
                violations.append(
                    f"El módulo funcional '{spec_name}' no fue implementado en frontend: "
                    f"no se crearon vistas en src/frontend/src/views/{meta_slug}/"
                )
        else:
            all_ts = [
                ts_file for ts_file in frontend_src.rglob("*.ts*")
                if ts_file.name not in ("main.tsx", "client.ts", "index.css", "vite-env.d.ts") and "tests" not in ts_file.parts
            ]
            app_tsx = frontend_src / "App.tsx"
            if len(all_ts) <= 1 and app_tsx.exists():
                app_text = read_generated_text(app_tsx)
                if (
                    "Módulos de la aplicación inicializados." in app_text
                    or "Los servicios de backend están listos y conectados." in app_text
                ):
                    violations.append(
                        f"El módulo funcional '{spec_name}' no fue implementado en frontend: "
                        "no se crearon componentes ni vistas en src/frontend/src/views/ para este módulo"
                    )

    violations.extend(check_api_frontend_parity(workspace, spec_id))
    return violations


def _strip_ts_comments(text: str) -> str:
    """Remove /* ... */ and // line comments without truncating https:// URLs."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"(^|[\s;{},(\[])//[^\n]*", r"\1", text, flags=re.MULTILINE)


def security_scan_text(path: Path, text: str) -> str:
    """Extrae solo código ejecutable; ignora comentarios, docstrings y tests."""
    if path.suffix == ".py":
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return text
        docstrings: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(
                node,
                (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef),
            ):
                body = getattr(node, "body", [])
                if (
                    body
                    and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)
                ):
                    docstrings.add(id(body[0].value))
        fragments: list[str] = []
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docstrings
            ):
                fragments.append(node.value)
            elif isinstance(node, (ast.Name, ast.arg)):
                fragments.append(node.id if isinstance(node, ast.Name) else node.arg)
            elif isinstance(node, ast.Attribute):
                fragments.append(node.attr)
        return "\n".join(fragments)
    return _strip_ts_comments(text)


def _read_quality(workspace: Path, spec_id: str | None) -> dict[str, Any] | None:
    if not spec_id:
        return None
    quality_path = workspace / ".kosmo" / "specs" / spec_id / "quality.json"
    if not quality_path.exists():
        return None
    try:
        data = json.loads(read_generated_text(quality_path))
    except (OSError, ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def security_contract_issues(workspace: Path, spec_id: str | None) -> list[str]:
    """Impide publicar autenticación basada en cabeceras o localStorage del cliente."""
    quality = _read_quality(workspace, spec_id)
    if not quality:
        return []
    security = quality.get("security") if isinstance(quality.get("security"), dict) else {}
    if not (quality.get("has_auth") or security.get("enabled")):
        return []
    forbidden = re.compile(r"x[-_]actor[-_](?:rol|role|id)", re.IGNORECASE)
    roots = [workspace / "src" / "backend", workspace / "src" / "frontend" / "src"]
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix not in {".py", ".ts", ".tsx"}:
                continue
            parts = set(path.parts)
            if parts & {"node_modules", ".venv", "dist", "__pycache__", "tests"}:
                continue
            if path.name.startswith("test_") or ".test." in path.name or ".spec." in path.name:
                continue
            text = read_generated_text(path)
            if not text:
                continue
            match = forbidden.search(security_scan_text(path, text))
            if match:
                return [
                    f"{path.relative_to(workspace)} usa autorización por cabecera cliente "
                    f"({match.group(0)}); la autenticación debe validarse en el backend."
                ]
    return []


def _int_from_expr(expr: ast.AST, constants: dict[str, int]) -> int | None:
    if isinstance(expr, ast.Constant) and isinstance(expr.value, int) and not isinstance(expr.value, bool):
        return expr.value
    if isinstance(expr, ast.Name) and expr.id in constants:
        return constants[expr.id]
    return None


def _min_length_from_call(call: ast.Call, constants: dict[str, int]) -> int | None:
    for keyword in call.keywords:
        if keyword.arg == "min_length":
            return _int_from_expr(keyword.value, constants)
    return None


def _min_length_from_annotation(annotation: ast.AST | None, constants: dict[str, int]) -> int | None:
    if annotation is None:
        return None
    if isinstance(annotation, ast.Call):
        return _min_length_from_call(annotation, constants)
    if isinstance(annotation, ast.Subscript):
        # Annotated[str, Field(min_length=8)] / Annotated[str, StringConstraints(min_length=8)]
        slice_node = annotation.slice
        items = slice_node.elts if isinstance(slice_node, ast.Tuple) else [slice_node]
        for item in items:
            if isinstance(item, ast.Call):
                found = _min_length_from_call(item, constants)
                if found is not None:
                    return found
    return None


def _is_optional_annotation(annotation: ast.AST | None) -> bool:
    if annotation is None:
        return False
    text = ast.unparse(annotation)
    return "Optional[" in text or "| None" in text or "None |" in text


def _class_has_password_length_validator(cls_node: ast.ClassDef, constants: dict[str, int]) -> bool:
    for stmt in cls_node.body:
        if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        targets_password = False
        for dec in stmt.decorator_list:
            if isinstance(dec, ast.Call):
                func_name = getattr(dec.func, "id", "") or getattr(dec.func, "attr", "")
                if func_name in {"field_validator", "validator"}:
                    for arg in dec.args:
                        if isinstance(arg, ast.Constant) and arg.value == "password":
                            targets_password = True
        if not targets_password:
            continue
        src = ast.unparse(stmt)
        if re.search(r"len\([^)]*\)\s*(?:<|<=)\s*8\b|len\([^)]*\)\s*(?:>=|>)\s*(?:8|7)\b", src):
            return True
        for node in ast.walk(stmt):
            if isinstance(node, ast.Compare):
                for comp in node.comparators:
                    val = _int_from_expr(comp, constants)
                    if val is not None and val >= 8 and "len(" in ast.unparse(node.left):
                        return True
    return False


def _is_orm_column(node: ast.AnnAssign) -> bool:
    ann = ast.unparse(node.annotation) if node.annotation else ""
    if "Mapped[" in ann:
        return True
    if isinstance(node.value, ast.Call):
        func_name = getattr(node.value.func, "id", "") or getattr(node.value.func, "attr", "")
        if func_name in {"mapped_column", "Column"}:
            return True
    return False


def password_minimum_issue(root: Path) -> str | None:
    """Detecta campos `password` sin mínimo de 8 caracteres en Pydantic.

    Acepta `Field(min_length>=8)`, `Annotated[..., Field(min_length>=8)]`,
    `constr(min_length>=8)` y `@field_validator('password')`.
    Si al menos un esquema de creación/registro ya exige >= 8 caracteres, no
    penaliza esquemas de login/autenticación ni campos opcionales de actualización.
    """
    candidates: list[tuple[Path, int, str, bool, int | None, bool]] = []

    for path in sorted(root.rglob("*.py")):
        if "tests" in path.parts or path.name.startswith("test_"):
            continue
        text = read_generated_text(path)
        if not text:
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue

        module_constants: dict[str, int] = {}
        for stmt in tree.body:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                val = _int_from_expr(stmt.value, module_constants)
                if val is not None:
                    module_constants[stmt.targets[0].id] = val

        for cls_node in (node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)):
            cls_name = cls_node.name
            has_validator = _class_has_password_length_validator(cls_node, module_constants)
            is_login = bool(_LOGIN_CLASS_RE.search(cls_name) and not _CREATE_CLASS_RE.search(cls_name))
            is_update = bool(_UPDATE_CLASS_RE.search(cls_name))
            for stmt in cls_node.body:
                if not (
                    isinstance(stmt, ast.AnnAssign)
                    and isinstance(stmt.target, ast.Name)
                    and stmt.target.id == "password"
                ):
                    continue
                if _is_orm_column(stmt):
                    continue
                min_length: int | None = None
                if isinstance(stmt.value, ast.Call):
                    min_length = _min_length_from_call(stmt.value, module_constants)
                if min_length is None:
                    min_length = _min_length_from_annotation(stmt.annotation, module_constants)
                is_optional_update = is_update and (
                    _is_optional_annotation(stmt.annotation)
                    or (isinstance(stmt.value, ast.Constant) and stmt.value.value is None)
                )
                exempt_if_creation_exists = is_login or is_optional_update
                candidates.append(
                    (path.relative_to(root), stmt.lineno, cls_name, exempt_if_creation_exists, min_length, has_validator)
                )

    if not candidates:
        return None

    has_strong_schema = any(
        has_validator or (min_length is not None and min_length >= 8)
        for _rel, _line, _cls, exempt, min_length, has_validator in candidates
        if not exempt
    )

    for relative_path, lineno, cls_name, exempt, min_length, has_validator in candidates:
        if has_validator or (min_length is not None and min_length >= 8):
            continue
        if exempt and has_strong_schema and min_length is None:
            continue
        if exempt and has_strong_schema and min_length is not None and min_length < 8:
            # Si ya existe un schema fuerte de registro/creación y este es Login/Update, permitirlo.
            continue
        return (
            f"{relative_path}:{lineno} (clase {cls_name}): el campo password no exige mínimo de 8 caracteres "
            "en Pydantic (usa `password: str = Field(..., min_length=8)`)."
        )
    return None


def _sibling_route_auth_issues(root: Path) -> list[str]:
    """Detecta rutas de negocio desprotegidas en `routes.py` cuando el módulo ya usa auth `Depends(...)`."""
    auth_dep_re = re.compile(r"\b(?:require_[a-zA-Z0-9_]+|get_current_[a-zA-Z0-9_]+)\b")
    exempt_prefix = ("/health", "/setup", "/auth", "/login", "/register", "/token", "/public", "/webhook")
    issues: list[str] = []
    for path in sorted(root.rglob("routes.py")):
        if "tests" in path.parts:
            continue
        text = read_generated_text(path)
        if not text or not auth_dep_re.search(text):
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        # Si el router entero tiene `dependencies=[Depends(...)]`, no reportar falsos positivos.
        if re.search(r"APIRouter\s*\([^)]*dependencies\s*=", text):
            continue
        unprotected: list[str] = []
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            route_paths: list[str] = []
            for decorator in node.decorator_list:
                if (
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and decorator.func.attr in {"get", "post", "put", "patch", "delete"}
                    and decorator.args
                    and isinstance(decorator.args[0], ast.Constant)
                    and isinstance(decorator.args[0].value, str)
                ):
                    route_paths.append(decorator.args[0].value)
            if not route_paths:
                continue
            if all(route_path == "/" or route_path.startswith(exempt_prefix) for route_path in route_paths):
                continue
            fn_src = ast.unparse(node.args)
            if not auth_dep_re.search(fn_src):
                unprotected.append(f"{node.name} ({route_paths[0]})")
        if unprotected:
            issues.append(
                f"{path.relative_to(root)}: endpoints de negocio sin dependencia de autenticación/rol "
                f"({', '.join(unprotected[:5])}); agrega `Depends(get_current_user)` o `Depends(require_...)`."
            )
    return issues


def _dev_session_env_gate_issues(root: Path) -> list[str]:
    """Prohíbe endpoints `/auth/dev-session` abiertos en producción sin guard de entorno."""
    for path in sorted(root.rglob("*.py")):
        if "tests" in path.parts or path.name.startswith("test_"):
            continue
        text = read_generated_text(path)
        if not text:
            continue
        if "/dev-session" in text or "dev_session" in text:
            has_gate = bool(
                re.search(r"ALLOW_DEV_SESSION|KOSMO_E2E|ENVIRONMENT|APP_ENV", text)
            )
            if not has_gate:
                return [
                    f"{path.relative_to(root)}: `/auth/dev-session` está expuesto sin restricción de entorno. "
                    "Bloquéalo salvo que `ALLOW_DEV_SESSION == '1'` o entorno no productivo (`ENVIRONMENT != 'production'`)."
                ]
    return []


def _frontend_dev_session_issues(workspace: Path, *, has_login: bool) -> list[str]:
    """Evita auto-login silencioso vía `/auth/dev-session` en frontend cuando existe login real o tras 403."""
    fe_src = workspace / "src" / "frontend" / "src"
    if not fe_src.is_dir():
        return []
    issues: list[str] = []
    for path in sorted(fe_src.rglob("*.ts*")):
        if not path.is_file() or _is_test_or_vendor(path):
            continue
        text = read_generated_text(path)
        if not text or "/dev-session" not in text:
            continue
        if has_login or re.search(r"\b403\b", text):
            issues.append(
                f"{path.relative_to(workspace)}: el frontend llama a `/auth/dev-session` automáticamente "
                "cuando existe login real o ante un 401/403 (anula el cierre de sesión y eleva cuentas suspendidas). "
                "Elimina el fallback a `/auth/dev-session` y usa `/login` ante 401 o estado bloqueado ante 403."
            )
    return issues


def auth_contract_issues(workspace: Path, spec_id: str | None) -> list[str]:
    """Si se crean credenciales, debe existir un login utilizable."""
    quality = _read_quality(workspace, spec_id)
    if not quality:
        return []
    security = quality.get("security") if isinstance(quality.get("security"), dict) else {}
    if not (quality.get("has_auth") or security.get("enabled")):
        return []
    root = workspace / "src" / "backend" / "backend"
    if not root.exists():
        return []
    has_credentials = False
    has_login = False
    credential_pattern = re.compile(r"\bpassword(?:[_-]?hash)?\b|contrase[nñ]a", re.IGNORECASE)
    login_pattern = re.compile(
        r"\b(login|signin|sign[_-]?in|iniciar[_ -]?sesion)\b|/auth/login|/login|/token\b|oauth2passwordrequestform",
        re.IGNORECASE,
    )
    for path in root.rglob("*.py"):
        if "tests" in path.parts or path.name.startswith("test_"):
            continue
        raw = read_generated_text(path)
        if not raw:
            continue
        text = security_scan_text(path, raw)
        if credential_pattern.search(text):
            has_credentials = True
        if login_pattern.search(text):
            has_login = True
    issues: list[str] = []
    if has_credentials and not has_login:
        issues.append(
            "La spec crea credenciales/contraseñas pero no expone un login. "
            "Implementa autenticación con login y tests, o elimina la contraseña si el alcance es solo setup."
        )
    if has_credentials:
        pwd_issue = password_minimum_issue(root)
        if pwd_issue:
            issues.append(pwd_issue)
    issues.extend(_sibling_route_auth_issues(root))
    issues.extend(_dev_session_env_gate_issues(root))
    issues.extend(_frontend_dev_session_issues(workspace, has_login=has_login))
    return issues


def _regex_max_length(pattern_str: str) -> int | None:
    """Estima la longitud máxima aceptada por un regex simple `^...$` con `{m,M}`."""
    quantifier_match = re.search(r"\{\s*\d+\s*,\s*(\d+)\s*\}", pattern_str)
    if not quantifier_match:
        return None
    main_max = int(quantifier_match.group(1))
    before = pattern_str[: quantifier_match.start()]
    # Quita delimitadores de clase/anclas iniciales y cuenta cuantificadores/prefijos previos (ej. `^\+?` -> +1)
    stripped = before.lstrip("^")
    # Remueve la clase `[...]` inmediatamente asociada al `{m,M}` principal
    stripped = re.sub(r"(?:\[[^\]]*\]|\\.|[^\[])$", "", stripped)
    extra = 0
    for token_match in re.finditer(r"(?:\[[^\]]*\]|\\.|[^\\{}])(?:\{\s*\d+\s*(?:,\s*(\d+)\s*)?\}|([?+*]))?", stripped):
        token_text = token_match.group(0)
        if not token_text:
            continue
        if token_match.group(1):
            extra += int(token_match.group(1))
        elif token_match.group(2) in ("*", "+"):
            return None
        else:
            extra += 1
    return main_max + extra


def _pydantic_column_length_issues(root: Path) -> list[str]:
    """Detecta desajustes por módulo entre schemas Pydantic y Column(String(N)) del mismo paquete."""
    col_lengths_by_mod: dict[Path, dict[str, int]] = {}
    for model_file in sorted(root.rglob("models.py")):
        if "tests" in model_file.parts:
            continue
        text = read_generated_text(model_file)
        if not text:
            continue
        mod_cols = col_lengths_by_mod.setdefault(model_file.parent, {})
        for match in re.finditer(
            r"^\s*([a-zA-Z_]\w*)\s*=\s*(?:mapped_column|Column)\([^)]*\bString\(\s*(\d+)\s*\)",
            text,
            re.MULTILINE,
        ):
            mod_cols[match.group(1)] = int(match.group(2))
    if not col_lengths_by_mod:
        return []

    issues: list[str] = []
    for schema_file in sorted(root.rglob("schemas.py")):
        if "tests" in schema_file.parts:
            continue
        col_lengths = col_lengths_by_mod.get(schema_file.parent)
        if not col_lengths:
            continue
        text = read_generated_text(schema_file)
        if not text:
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue

        # Mapa genérico de constantes regex `X = r"..."` calculando longitud total (incluyendo prefijos como `\+?`)
        regex_max: dict[str, int] = {}
        for stmt in tree.body:
            if (
                isinstance(stmt, ast.Assign)
                and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
                and stmt.targets[0].id.isupper()
                and isinstance(stmt.value, ast.Constant)
                and isinstance(stmt.value.value, str)
            ):
                estimated_len = _regex_max_length(stmt.value.value)
                if estimated_len is not None:
                    regex_max[stmt.targets[0].id] = estimated_len

        validator_regex: dict[str, set[str]] = {}
        for cls_node in (ast_node for ast_node in ast.walk(tree) if isinstance(ast_node, ast.ClassDef)):
            for stmt in cls_node.body:
                if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                target_fields: list[str] = []
                for decorator in stmt.decorator_list:
                    if isinstance(decorator, ast.Call):
                        decorator_name = getattr(decorator.func, "id", "") or getattr(decorator.func, "attr", "")
                        if decorator_name in {"field_validator", "validator"}:
                            target_fields.extend(
                                arg.value
                                for arg in decorator.args
                                if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
                            )
                if not target_fields:
                    continue
                fn_src = ast.unparse(stmt)
                used_pats = {pat for pat in regex_max if re.search(rf"\b{re.escape(pat)}\b", fn_src)}
                for target_field in target_fields:
                    validator_regex.setdefault(target_field, set()).update(used_pats)

        for field_name, col_len in col_lengths.items():
            # 1) Validators Pydantic que referencian cualquier patrón regex `{m,M}` con M > String(N)
            for pat_name in sorted(validator_regex.get(field_name, set())):
                pat_max = regex_max[pat_name]
                if pat_max > col_len:
                    issues.append(
                        f"{schema_file.relative_to(root)}: `{pat_name}` aplicado a `{field_name}` permite hasta {pat_max} "
                        f"caracteres pero en models.py es `String({col_len})` (causará DataError 500 en PostgreSQL)."
                    )
            # 2) Patrón con token semántico compartido con la columna (ej. SKU_PATTERN <-> product_sku, PHONE_RE <-> phone)
            field_tokens = {token for token in field_name.lower().split("_") if len(token) >= 3}
            for pat_name, pat_max in regex_max.items():
                if pat_name in validator_regex.get(field_name, set()):
                    continue
                pat_tokens = {token for token in pat_name.lower().split("_") if len(token) >= 3 and token not in {"pattern", "regex"}}
                if (field_tokens & pat_tokens) and pat_max > col_len:
                    issues.append(
                        f"{schema_file.relative_to(root)}: `{pat_name}` permite hasta {pat_max} caracteres "
                        f"pero `{field_name}` en models.py es `String({col_len})` (causará DataError 500 en PostgreSQL)."
                    )
            # 3) Field(max_length=M) > String(N) o inline pattern={m,M} con M > N
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.AnnAssign)
                    and isinstance(node.target, ast.Name)
                    and node.target.id == field_name
                    and isinstance(node.value, ast.Call)
                ):
                    for keyword_arg in node.value.keywords:
                        if (
                            keyword_arg.arg == "max_length"
                            and isinstance(keyword_arg.value, ast.Constant)
                            and isinstance(keyword_arg.value.value, int)
                            and keyword_arg.value.value > col_len
                        ):
                            issues.append(
                                f"{schema_file.relative_to(root)}:{node.lineno}: `{field_name}` declara "
                                f"`max_length={keyword_arg.value.value}` mayor que `String({col_len})` en models.py."
                            )
                        if keyword_arg.arg == "pattern":
                            pat_val = keyword_arg.value.value if isinstance(keyword_arg.value, ast.Constant) and isinstance(keyword_arg.value.value, str) else None
                            estimated_len = (
                                _regex_max_length(pat_val)
                                if pat_val is not None
                                else (regex_max.get(keyword_arg.value.id) if isinstance(keyword_arg.value, ast.Name) else None)
                            )
                            if estimated_len is not None and estimated_len > col_len:
                                issues.append(
                                    f"{schema_file.relative_to(root)}:{node.lineno}: el patrón de `{field_name}` permite hasta "
                                    f"{estimated_len} caracteres (> `String({col_len})` en models.py)."
                                )
    return issues


def _collect_model_index_and_flag_issues(
    root: Path,
    *,
    resolved_engine: str,
    protected_flags: tuple[str, ...],
) -> tuple[list[str], dict[Path, set[str]]]:
    issues: list[str] = []
    flags_by_mod: dict[Path, set[str]] = {}
    for model_file in sorted(root.rglob("models.py")):
        if "tests" in model_file.parts:
            continue
        text = read_generated_text(model_file)
        if not text:
            continue
        mod_flags = flags_by_mod.setdefault(model_file.parent, set())
        for flag in protected_flags:
            if flag in text:
                mod_flags.add(flag)
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        nullable_cols: set[str] = set()
        for node in ast.walk(tree):
            target_name: str | None = None
            call_node: ast.Call | None = None
            if (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, ast.Call)
            ):
                target_name = node.targets[0].id
                call_node = node.value
            elif (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and isinstance(node.value, ast.Call)
            ):
                target_name = node.target.id
                call_node = node.value
            if target_name and call_node is not None:
                call_name = getattr(call_node.func, "id", "") or getattr(call_node.func, "attr", "")
                if call_name in {"Column", "mapped_column"} and any(
                    keyword_arg.arg == "nullable" and isinstance(keyword_arg.value, ast.Constant) and keyword_arg.value.value is True
                    for keyword_arg in call_node.keywords
                ):
                    nullable_cols.add(target_name)

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            call_name = getattr(node.func, "id", "") or getattr(node.func, "attr", "")
            if call_name != "Index":
                continue
            is_unique = any(
                keyword_arg.arg == "unique" and isinstance(keyword_arg.value, ast.Constant) and keyword_arg.value.value is True
                for keyword_arg in node.keywords
            )
            has_nulls_nd = any(
                keyword_arg.arg == "postgresql_nulls_not_distinct"
                and isinstance(keyword_arg.value, ast.Constant)
                and keyword_arg.value.value is True
                for keyword_arg in node.keywords
            )
            if not is_unique or has_nulls_nd or resolved_engine != "postgres":
                continue
            idx_cols = {
                arg.value
                for arg in node.args
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
            }
            if idx_cols & nullable_cols:
                cols_list = ", ".join(sorted(idx_cols & nullable_cols))
                issues.append(
                    f"{model_file.relative_to(root)}:{node.lineno}: índice único con columnas nullable ({cols_list}) sin "
                    "`postgresql_nulls_not_distinct=True` permite duplicados NULL en PostgreSQL."
                )
    return issues, flags_by_mod


def _service_layer_integrity_issues(
    root: Path,
    *,
    flags_by_mod: dict[Path, set[str]],
    protected_flags: tuple[str, ...],
) -> list[str]:
    issues: list[str] = []
    for svc_file in sorted(root.rglob("services.py")):
        if "tests" in svc_file.parts:
            continue
        text = read_generated_text(svc_file)
        if not text:
            continue
        mod_flags = flags_by_mod.get(svc_file.parent, set()).copy()
        for flag in protected_flags:
            if flag in text:
                mod_flags.add(flag)
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        # 0) Evitar `assert` en lógica de negocio (services.py): se desactiva con `python -O` y produce 500
        if svc_file.name == "services.py":
            for assert_node in ast.walk(tree):
                if isinstance(assert_node, ast.Assert):
                    issues.append(
                        f"{svc_file.relative_to(root)}:{assert_node.lineno}: evita usar `assert` en lógica de negocio "
                        "(se omite con `python -O` y devuelve 500); usa validación explícita y `HTTPException`."
                    )
                    break
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            fn_src = ast.unparse(node)
            if_tests = [ast.unparse(if_node.test) for if_node in ast.walk(node) if isinstance(if_node, ast.If)]

            # 1) Cualquier función de transición/desactivación que carga un registro existente y pone `*.is_active = False`
            # debe validar previamente que ese registro siga activo (ya sea por `if ... is_active` o filtro SQL `.is_active`)
            sets_inactive = bool(re.search(r"\b[a-zA-Z_]\w*\.is_active\s*=\s*False\b", fn_src))
            has_where_active = bool(re.search(r"\.is_active\s*(?:==|\.is_\()", fn_src))
            is_transition_fn = bool(
                re.search(
                    r"(?:reassign|reasign|replace|reemplaz|cancel|close|cerrar|complet|anular|deactivat|desactiv|suspend|archiv|return|devolv|renew|renov)",
                    node.name,
                    re.IGNORECASE,
                )
            )
            if sets_inactive and is_transition_fn and not has_where_active and not any("is_active" in cond for cond in if_tests):
                issues.append(
                    f"{svc_file.relative_to(root)}:{node.lineno} (`{node.name}`): desactiva una entidad (`is_active = False`) "
                    "sin validar que estuviera activa; impide operar sobre registros ya cerrados/inactivos."
                )

            # 2) Operaciones masivas/sync que mutan atributos críticos (`.role =`, `.status =`, `.account_status =`)
            # sin verificar flags de registros protegidos presentes en el mismo módulo
            mutates_critical = bool(re.search(r"\.(?:role|status|account_status)\s*=", fn_src))
            is_bulk_fn = bool(re.search(r"(?:sync|bulk|batch|import|upsert)", node.name, re.IGNORECASE))
            if (
                mod_flags
                and is_bulk_fn
                and mutates_critical
                and not any(any(flag in cond for flag in mod_flags) for cond in if_tests)
            ):
                flags_str = "/".join(sorted(mod_flags))
                issues.append(
                    f"{svc_file.relative_to(root)}:{node.lineno} (`{node.name}`): modifica rol/estado en lote sin proteger "
                    f"registros marcados con `{flags_str}`."
                )
    return issues


def _get_route_commit_issues(root: Path) -> list[str]:
    issues: list[str] = []
    # 3) Detectar GET handlers que llaman servicios get_or_create con `db.add` + `db.commit` sin `IntegrityError`
    for route_file in sorted(root.rglob("routes.py")):
        if "tests" in route_file.parts:
            continue
        r_text = read_generated_text(route_file)
        if not r_text:
            continue
        try:
            r_tree = ast.parse(r_text)
        except SyntaxError:
            continue
        get_called_funcs: set[str] = set()
        for node in ast.walk(r_tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            is_get = any(
                isinstance(decorator, ast.Call) and getattr(decorator.func, "attr", "") == "get"
                for decorator in node.decorator_list
            )
            if is_get:
                for call in ast.walk(node):
                    if isinstance(call, ast.Call):
                        cname = getattr(call.func, "attr", "") or getattr(call.func, "id", "")
                        if cname:
                            get_called_funcs.add(cname)
        if not get_called_funcs:
            continue
        for svc_file in sorted(route_file.parent.glob("*.py")):
            if svc_file.name in {"models.py", "schemas.py", "routes.py"}:
                continue
            s_text = read_generated_text(svc_file)
            if not s_text:
                continue
            try:
                s_tree = ast.parse(s_text)
            except SyntaxError:
                continue
            for s_node in ast.walk(s_tree):
                if (
                    isinstance(s_node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and s_node.name in get_called_funcs
                ):
                    s_src = ast.unparse(s_node)
                    if ".add(" in s_src and ".commit(" in s_src and "IntegrityError" not in s_src:
                        issues.append(
                            f"{svc_file.relative_to(root)}:{s_node.lineno} (`{s_node.name}`): llamado desde un GET y ejecuta "
                            "`add()` + `commit()` sin capturar `IntegrityError` ante peticiones concurrentes."
                        )
    return issues


def _python_module_safety_issues(root: Path) -> list[str]:
    issues: list[str] = []
    # 4) Cookies cross-site, Column SET NULL + nullable=False y get_current_user_optional sin try/except
    for py_file in sorted(root.rglob("*.py")):
        if "tests" in py_file.parts or py_file.name.startswith("test_"):
            continue
        p_text = read_generated_text(py_file)
        if not p_text:
            continue
        if "delete_cookie" in p_text and "samesite" in p_text:
            for delete_cookie_match in re.finditer(r"\.delete_cookie\(([^)]*)\)", p_text, re.DOTALL):
                if "samesite" not in delete_cookie_match.group(1) or "secure" not in delete_cookie_match.group(1):
                    issues.append(
                        f"{py_file.relative_to(root)}: `delete_cookie(...)` no replica `samesite`/`secure` usados en `set_cookie`, "
                        "por lo que el logout puede fallar en cookies cross-origin HTTPS."
                    )
                    break

        # 5) nullable=False incompatible con ondelete="SET NULL" en Column(...)
        if py_file.name == "models.py" and "SET NULL" in p_text:
            with contextlib.suppress(SyntaxError):
                tree = ast.parse(p_text)
                for node in ast.walk(tree):
                    if not isinstance(node, ast.Call):
                        continue
                    fn_name = (
                        node.func.attr
                        if isinstance(node.func, ast.Attribute)
                        else (node.func.id if isinstance(node.func, ast.Name) else "")
                    )
                    if fn_name != "Column":
                        continue
                    col_src = ast.unparse(node)
                    if re.search(r"ondelete\s*=\s*['\"]SET NULL['\"]", col_src) and re.search(
                        r"nullable\s*=\s*False\b", col_src
                    ):
                        issues.append(
                            f"{py_file.relative_to(root)}:{node.lineno}: define `nullable=False` junto con `ondelete=\"SET NULL\"`; "
                            "haz la columna nullable=True o usa `RESTRICT`/`CASCADE`."
                        )
                        break

        # 6) get_current_user_optional no debe propagar 401 al decodificar token inválido/expirado
        if "def get_current_user_optional" in p_text:
            with contextlib.suppress(SyntaxError):
                tree = ast.parse(p_text)
                for func_node in ast.walk(tree):
                    if isinstance(func_node, (ast.FunctionDef, ast.AsyncFunctionDef)) and func_node.name == "get_current_user_optional":
                        fn_src = ast.unparse(func_node)
                        if "decode" in fn_src and not any(isinstance(subnode, ast.Try) for subnode in ast.walk(func_node)):
                            issues.append(
                                f"{py_file.relative_to(root)}:{func_node.lineno} (`get_current_user_optional`): "
                                "decodifica el token sin `try/except`; captura tokens inválidos/expirados y devuelve `None`."
                            )
                        break
    return issues


def _backend_integrity_issues(root: Path, *, db_engine: str | None = None) -> list[str]:
    """Detecta fallos genéricos por módulo de concurrencia, unicidad con NULLs e invariantes."""
    workspace = _workspace_from_backend_root(root)
    resolved_engine = db_engine or _resolve_db_engine(workspace)
    protected_flags = ("is_primary_admin", "is_system", "is_protected", "is_immutable", "is_locked")

    issues, flags_by_mod = _collect_model_index_and_flag_issues(
        root, resolved_engine=resolved_engine, protected_flags=protected_flags
    )
    issues.extend(
        _service_layer_integrity_issues(
            root, flags_by_mod=flags_by_mod, protected_flags=protected_flags
        )
    )
    issues.extend(_get_route_commit_issues(root))
    issues.extend(_python_module_safety_issues(root))
    return issues


def _frontend_hygiene_issues(workspace: Path, quality: dict[str, Any]) -> list[str]:
    """Detecta workarounds sintéticos, errores HTTP silenciados, bootstrap roto de cookies y tests sin negativos."""
    frontend_root = workspace / "src" / "frontend"
    frontend_src = frontend_root / "src"
    if not frontend_src.exists():
        return []
    issues: list[str] = []
    # 0) Manifiesto E2E duplicado fuera de .kosmo/e2e/manifest.json (ej. src/frontend/e2e-manifest.json)
    for dup_manifest in sorted(frontend_root.rglob("e2e-manifest.json")):
        if dup_manifest.is_file() and "node_modules" not in dup_manifest.parts:
            issues.append(
                f"{dup_manifest.relative_to(workspace)}: elimina el manifiesto E2E duplicado; "
                "el único manifiesto ejecutado por KOSMO es `.kosmo/e2e/manifest.json`."
            )
            break
    prod_files = [
        frontend_file for frontend_file in sorted(frontend_src.rglob("*.ts*"))
        if frontend_file.is_file() and not _is_test_or_vendor(frontend_file)
    ]
    for path in prod_files:
        text = _strip_ts_comments(read_generated_text(path))
        if not text:
            continue
        # 1) Síntesis falsa de campos obligatorios (ej. fabricar emails cuando el campo viene vacío)
        if re.search(
            r"\b(?:derive|fake|dummy|synth)[A-Z]\w*Email\b|@(?:institucional|demo|fake)\.edu\b|email\s*:\s*[^,\n]*\.trim\(\)\s*\|\|",
            text,
        ):
            issues.append(
                f"{path.relative_to(workspace)}: sintetiza valores dummy para un campo obligatorio vacío (`email`); "
                "envía el valor ingresado para que aplique la validación real."
            )
        # 2) Silenciamiento genérico de errores HTTP con `.catch(() => null/[]/{})`
        if re.search(r"\.\s*catch\(\s*\(\s*\)\s*=>\s*(?:null|undefined|\[\]|\(\{\}\))\s*\)", text):
            issues.append(
                f"{path.relative_to(workspace)}: silencia errores HTTP con `.catch(() => ...)` ocultando fallos reales "
                "(`401`/`403`/`404`) detrás de un estado vacío engañoso."
            )
        # 3) Bootstrap de sesión que descarta cookies HttpOnly si no hay token en localStorage/sessionStorage
        if (
            ("/auth/session" in text or "/auth/me" in text or "session" in path.name.lower())
            and re.search(
                r"if\s*\(\s*!(?:get\w*Token|token)\s*(?:\(\s*\))?\s*\)\s*\{[^}]*return\s*;",
                text,
                re.DOTALL,
            )
        ):
            issues.append(
                f"{path.relative_to(workspace)}: omite validar la sesión en el backend cuando `localStorage` está vacío, "
                "rompiendo sesiones válidas por cookie `HttpOnly`."
            )
        # 4) Limpieza de token almacenado al recibir error en refresh/401
        if (
            re.search(r"\bset(?:Auth|Session)?Token\b", text)
            and re.search(r"catch\s*(?:\([^)]*\))?\s*\{[^}]*\bsetUser\s*\(\s*null\s*\)[^}]*\}", text, re.DOTALL)
        ):
            for catch_match in re.finditer(r"catch\s*(?:\([^)]*\))?\s*\{([^}]*)\}", text, re.DOTALL):
                body = catch_match.group(1)
                if "setUser(null)" in body and not re.search(r"set(?:Auth|Session)?Token\s*\(\s*null\s*\)|removeItem\(", body):
                    issues.append(
                        f"{path.relative_to(workspace)}: limpia `user` en `catch` pero olvida limpiar el token almacenado "
                        "(`setAuthToken(null)`), dejando tokens expirados activos."
                    )
                    break

    e2e = quality.get("e2e") if isinstance(quality.get("e2e"), dict) else {}
    if quality.get("frontend_component_tests") and (quality.get("has_auth") or e2e.get("required")):
        test_texts = [
            read_generated_text(test_file)
            for test_file in sorted(frontend_src.rglob("*.test.ts*"))
            if test_file.is_file() and "node_modules" not in test_file.parts
        ]
        combined_tests = "\n".join(test_texts)
        if test_texts and not re.search(
            r"\b(?:401|403|409|422|mockRejectedValue|toBeDisabled|error|Error|denied|Denegado|invalid|inv[aá]lid)\b",
            combined_tests,
        ):
            issues.append(
                "src/frontend/src/: los tests de componentes solo prueban caminos felices; "
                "agrega al menos casos negativos (`422`/`403`/`409` o botones deshabilitados)."
            )
    return issues


def _is_test_or_vendor(path: Path) -> bool:
    name = path.name
    return (
        "node_modules" in path.parts
        or "tests" in path.parts
        or ".test." in name
        or ".spec." in name
    )


def _node_env_issues(workspace: Path) -> list[str]:
    issues: list[str] = []
    frontend_root = workspace / "src" / "frontend"
    package_json = frontend_root / "package.json"
    if package_json.exists():
        try:
            scripts = json.loads(read_generated_text(package_json)).get("scripts", {})
        except (OSError, ValueError, TypeError, AttributeError):
            scripts = {}
        if isinstance(scripts, dict) and any(
            "NODE_ENV=" in str(command) for command in scripts.values()
        ):
            issues.append(
                "src/frontend/package.json: los scripts deben ser portables (evita prefijos POSIX NODE_ENV=)."
            )
    setup_candidates = (
        [
            file_path
            for file_path in (frontend_root / "src").rglob("*.ts*")
            if file_path.is_file()
            and (file_path.name == "setup.ts" or "test" in file_path.parts)
            and "node_modules" not in file_path.parts
        ]
        if (frontend_root / "src").exists()
        else []
    )
    for candidate in [*frontend_root.glob("vitest.config.*"), *setup_candidates]:
        if candidate.is_file() and re.search(
            r"process\.env\.NODE_ENV\s*=", read_generated_text(candidate)
        ):
            issues.append(
                f"{candidate.relative_to(workspace)}: no asignes `process.env.NODE_ENV` en setup o config; el runner ya define el entorno."
            )
            break
    return issues


def _dead_api_export_issues(workspace: Path) -> list[str]:
    frontend_src = workspace / "src" / "frontend" / "src"
    api_dir = frontend_src / "api"
    if not api_dir.is_dir():
        return []
    consumer_texts: list[str] = []
    for path in frontend_src.rglob("*.ts*"):
        if not path.is_file() or _is_test_or_vendor(path):
            continue
        if path.relative_to(frontend_src).parts[0] == "api":
            continue
        consumer_texts.append(read_generated_text(path))
    if not consumer_texts:
        return []
    combined_consumers = "\n".join(consumer_texts)
    export_re = re.compile(
        r"export\s+(?:async\s+)?function\s+([a-zA-Z_]\w*)|export\s+const\s+([a-zA-Z_]\w*)\s*=\s*(?:async\s*)?\("
    )
    unused: list[str] = []
    for api_file in sorted(api_dir.glob("*.ts*")):
        if api_file.name == "client.ts" or _is_test_or_vendor(api_file):
            continue
        text = read_generated_text(api_file)
        for fn_name, const_name in export_re.findall(text):
            symbol = fn_name or const_name
            if symbol and not re.search(rf"\b{re.escape(symbol)}\b", combined_consumers):
                unused.append(f"{api_file.name}:{symbol}")
    if unused:
        return [
            "Funciones exportadas en src/frontend/src/api/ sin uso en ninguna vista o componente: "
            + ", ".join(unused[:8])
        ]
    return []


def _orphan_route_issues(workspace: Path) -> list[str]:
    frontend_src = workspace / "src" / "frontend" / "src"
    app_tsx = frontend_src / "App.tsx"
    if not app_tsx.is_file():
        return []
    app_text = read_generated_text(app_tsx)
    route_matches = re.findall(
        r'<Route\b[^>]*\bpath\s*=\s*["\'](/[^"\']+)["\'][^>]*\belement\s*=\s*\{(?![^}]*<Navigate)',
        app_text,
    )
    business_routes = [route_path for route_path in dict.fromkeys(route_matches) if route_path not in {"/", "*"}]
    if len(business_routes) < 2:
        return []
    non_app_texts = [
        read_generated_text(path)
        for path in frontend_src.rglob("*.tsx")
        if path.is_file() and not _is_test_or_vendor(path) and path != app_tsx
    ]
    combined = "\n".join(non_app_texts)
    if not any(nav_token in combined for nav_token in ("<Link", "<NavLink", "navigate(")):
        return []
    orphans: list[str] = []
    for route in business_routes:
        static_prefix = route.split("/:", 1)[0]
        if static_prefix and static_prefix not in combined:
            orphans.append(route)
    issues: list[str] = []
    if orphans:
        issues.append(
            "Rutas declaradas en App.tsx sin enlaces visibles ni navegación desde las vistas: "
            + ", ".join(orphans[:6])
        )

    # En proyectos multi-módulo, cada módulo registrado en App.tsx debe conservar al menos un enlace
    # de entrada desde fuera de su propia carpeta (AppShell/Navbar/Sidebar/DashboardPage o config nav.ts).
    views_dir = frontend_src / "views"
    if views_dir.is_dir():
        module_dirs = sorted(entry_dir for entry_dir in views_dir.iterdir() if entry_dir.is_dir())
        if len(module_dirs) >= 2:
            auth_prefixes = ("/setup", "/login", "/restablecer", "/register", "/forgot-password")
            all_routes = re.findall(
                r'<Route\b[^>]*\bpath\s*=\s*["\'](/[^"\']+)["\'][^>]*\belement\s*=\s*\{([^}]+)\}',
                app_text,
            )
            all_src_files = [
                source_file
                for source_file in frontend_src.rglob("*.ts*")
                if source_file.is_file() and not _is_test_or_vendor(source_file) and source_file != app_tsx
            ]
            # Recopilar rutas de entrada por módulo para poder identificar hubs globales de navegación
            # (incluyendo el caso habitual donde Spec 1 aloja DashboardPage/AppShell dentro de su carpeta).
            module_entry_routes: dict[str, tuple[Path, list[str]]] = {}
            for mod_dir in module_dirs:
                slug = mod_dir.name
                slug_re = re.escape(slug)
                imported_from_module: set[str] = set(
                    re.findall(
                        rf"""import\s+([A-Za-z_]\w*)\s+from\s+['"][^'"]*views/{slug_re}/[^'"]+['"]""",
                        app_text,
                    )
                )
                for named_block in re.findall(
                    rf"""import\s+\{{([^}}]+)\}}\s+from\s+['"][^'"]*views/{slug_re}/[^'"]+['"]""",
                    app_text,
                ):
                    for part in named_block.split(","):
                        token = part.strip()
                        if not token:
                            continue
                        alias = token.split(" as ")[-1].strip()
                        if re.fullmatch(r"[A-Za-z_]\w*", alias):
                            imported_from_module.add(alias)
                imported_from_module.update(
                    re.findall(
                        rf"""(?:const|let|var)\s+([A-Za-z_]\w*)\s*=\s*(?:React\.)?lazy\s*\(\s*\(\)\s*=>\s*import\(\s*['"][^'"]*views/{slug_re}/[^'"]+['"]""",
                        app_text,
                    )
                )
                if not imported_from_module:
                    continue
                entry_routes = [
                    path
                    for path, elem in all_routes
                    if "/:" not in path
                    and path not in {"/", "*"}
                    and not any(path.startswith(auth_prefix) for auth_prefix in auth_prefixes)
                    and any(re.search(rf"\b{re.escape(comp)}\b", elem) for comp in imported_from_module)
                ]
                if entry_routes:
                    module_entry_routes[slug] = (mod_dir, entry_routes)

            src_text_cache = {source_file: read_generated_text(source_file) for source_file in all_src_files}
            for slug, (mod_dir, entry_routes) in module_entry_routes.items():
                other_module_routes = [
                    route_path
                    for other_slug, (_other_dir, other_routes) in module_entry_routes.items()
                    if other_slug != slug
                    for route_path in other_routes
                ]
                nav_texts: list[str] = []
                for source_file, text in src_text_cache.items():
                    if mod_dir not in source_file.parents:
                        nav_texts.append(text)
                    elif other_module_routes and any(route_path in text for route_path in other_module_routes):
                        # Archivo dentro del propio módulo que actúa como shell/dashboard multi-módulo
                        nav_texts.append(text)
                nav_combined = "\n".join(nav_texts)
                has_global_nav = any(
                    nav_token in nav_combined for nav_token in ("<Link", "<NavLink", "navigate(", "to:", "path:")
                )
                if has_global_nav and not any(route_path in nav_combined for route_path in entry_routes):
                    issues.append(
                        f"El módulo `{slug}` no tiene enlace de entrada desde la navegación global ni el Dashboard "
                        f"(AppShell/Navbar/Sidebar/DashboardPage); enlaza al menos: {', '.join(entry_routes[:3])}"
                    )
    return issues


def _has_name_attr_in_source(combined: str, field_name: str) -> bool:
    if (
        f'name="{field_name}"' in combined
        or f"name='{field_name}'" in combined
        or f"name={{'{field_name}'}}" in combined
        or f'name={{"{field_name}"}}' in combined
    ):
        return True
    # Acepta componentes wrapper que propagan `name={prop}` o `...register('campo')`.
    has_dynamic_name_prop = bool(
        re.search(r"\bname=\{(?!['\"])[^}]+\}|\{\s*\.\.\.\s*register\s*\(", combined)
    )
    return has_dynamic_name_prop and (
        f'"{field_name}"' in combined or f"'{field_name}'" in combined
    )


def _manifest_testid_issues(workspace: Path, manifest_value: dict[str, Any]) -> list[str]:
    frontend_root = workspace / "src" / "frontend"
    frontend_src = frontend_root / "src"
    if not frontend_src.is_dir():
        return []
    source_texts = [
        read_generated_text(source_file)
        for source_file in frontend_src.rglob("*.ts*")
        if source_file.is_file() and not _is_test_or_vendor(source_file)
    ]
    if (frontend_root / "index.html").is_file():
        source_texts.append(read_generated_text(frontend_root / "index.html"))
    combined = "\n".join(source_texts)
    testid_re = re.compile(r"""data-testid\s*=\s*['"]?([A-Za-z0-9_.:@/-]+)['"]?""")
    name_attr_re = re.compile(
        r"""(?:input|select|textarea)\[name\s*=\s*['"]?([A-Za-z0-9_.:-]+)['"]?\]"""
    )
    missing: list[str] = []
    missing_names: list[str] = []
    for flow in manifest_value.get("flows", []) or []:
        if not isinstance(flow, dict):
            continue
        for step in flow.get("steps", []) or []:
            if not isinstance(step, dict):
                continue
            raw_selector = step.get("selector")
            selector = raw_selector if isinstance(raw_selector, str) else ""
            step_testids = testid_re.findall(selector)
            direct_testid = step.get("testId") or (
                raw_selector.get("testId") if isinstance(raw_selector, dict) else None
            )
            if isinstance(direct_testid, str) and direct_testid.strip():
                step_testids.append(direct_testid.strip())
            for testid in step_testids:
                if testid in combined:
                    continue
                parts = testid.split("-")
                matched_dynamic = any(
                    f"{'-'.join(parts[:prefix_len])}-${{" in combined
                    for prefix_len in range(2, len(parts) + 1)
                )
                if not matched_dynamic:
                    missing.append(testid)
            for field_name in name_attr_re.findall(selector):
                if not _has_name_attr_in_source(combined, field_name):
                    missing_names.append(field_name)
    issues: list[str] = []
    if missing:
        unique_missing = list(dict.fromkeys(missing))
        issues.append(
            "Selectores `data-testid` exigidos por `.kosmo/e2e/manifest.json` no encontrados en el frontend: "
            + ", ".join(unique_missing[:8])
        )
    if missing_names:
        unique_names = list(dict.fromkeys(missing_names))
        issues.append(
            "Atributos `name=` en inputs/selects exigidos por `.kosmo/e2e/manifest.json` no encontrados en el frontend: "
            + ", ".join(unique_names[:8])
        )
    return issues


def _frontend_quality_contract_issues(
    workspace: Path, quality: dict[str, Any], *, scope: str
) -> list[str]:
    issues: list[str] = []
    if quality.get("strict_typescript"):
        tsconfig = workspace / "src" / "frontend" / "tsconfig.json"
        if tsconfig.exists():
            try:
                options = json.loads(read_generated_text(tsconfig)).get("compilerOptions", {})
            except (OSError, ValueError, TypeError, AttributeError):
                options = {}
            if options.get("strict") is not True:
                issues.append(
                    "src/frontend/tsconfig.json: el contrato exige TypeScript estricto (`\"strict\": true`)."
                )
    if quality.get("frontend_component_tests"):
        frontend = workspace / "src" / "frontend" / "src"
        test_files = [
            path
            for path in frontend.rglob("*")
            if path.is_file()
            and path.suffix in {".ts", ".tsx"}
            and (".test." in path.name or ".spec." in path.name)
            and "node_modules" not in path.parts
        ] if frontend.exists() else []
        has_component_test = False
        for path in test_files:
            text = read_generated_text(path)
            if "render(" in text or "render (" in text:
                has_component_test = True
                break
        if not has_component_test:
            issues.append(
                "src/frontend/src/: el contrato exige tests de componentes frontend con `render()`."
            )
    if quality.get("has_ui"):
        issues.extend(_node_env_issues(workspace))
        issues.extend(_dead_api_export_issues(workspace))
        issues.extend(_orphan_route_issues(workspace))
        issues.extend(_frontend_hygiene_issues(workspace, quality))
        if scope == "frontend":
            e2e_cfg = quality.get("e2e") if isinstance(quality.get("e2e"), dict) else {}
            manifest_file = workspace / ".kosmo" / "e2e" / "manifest.json"
            if e2e_cfg.get("required") and manifest_file.exists():
                try:
                    m_val = json.loads(read_generated_text(manifest_file))
                except (OSError, ValueError, TypeError):
                    m_val = None
                if isinstance(m_val, dict):
                    issues.extend(_manifest_testid_issues(workspace, m_val))
    return issues


def _backend_quality_contract_issues(workspace: Path) -> list[str]:
    issues: list[str] = []
    backend_pkg = workspace / "src" / "backend" / "backend"
    if backend_pkg.exists():
        issues.extend(_pydantic_column_length_issues(backend_pkg))
        issues.extend(_backend_integrity_issues(backend_pkg))
    issues.extend(_sqlite_compatibility_issues(workspace, scope="backend"))
    backend_tests = workspace / "src" / "backend" / "tests"
    if not backend_tests.exists():
        return issues

    conftest_py = backend_tests / "conftest.py"
    if (workspace / "src" / "backend" / "alembic.ini").exists() and conftest_py.exists():
        conf_text = read_generated_text(conftest_py)
        if (
            "sqlite" in conf_text.lower()
            and not any(
                env_name in conf_text
                for env_name in ("TEST_DATABASE_URL", "KOSMO_POSTGRES_DEV_URL", "DATABASE_URL")
            )
        ) or (
            re.search(r'os\.environ\[["\']DATABASE_URL["\']\]\s*=', conf_text)
            and "TEST_DATABASE_URL" not in conf_text
        ):
            db_engine = _resolve_db_engine(workspace)
            issues.append(
                "src/backend/tests/conftest.py hardcodea `sqlite` e ignora `TEST_DATABASE_URL`/`KOSMO_POSTGRES_DEV_URL`; "
                "lee la URL del entorno y usa SQLite solo como fallback."
                if db_engine == "postgres"
                else "src/backend/tests/conftest.py hardcodea `sqlite` e ignora `TEST_DATABASE_URL`/`DATABASE_URL`; "
                "lee la URL del entorno y usa un archivo SQLite temporal como fallback."
            )
    uses_uuid_col = False
    if backend_pkg.exists():
        uses_uuid_col = any(
            "as_uuid=True" in read_generated_text(model_file)
            for model_file in backend_pkg.rglob("models.py")
            if "tests" not in model_file.parts
        )
    for test_file in backend_tests.rglob("*.py"):
        text = read_generated_text(test_file)
        if "/tmp/" in text or "\\tmp\\" in text:
            issues.append(
                f"{test_file.relative_to(workspace)} usa una ruta /tmp fija; usa `tmp_path` o `tempfile` para compatibilidad Windows/Mac/Linux."
            )
            break
        if uses_uuid_col and re.search(
            r"\bdb\.get\(\s*[A-Z]\w*\s*,\s*(?!uuid\.UUID\b)[a-zA-Z_]\w*(?:\.json\(\))?\[['\"]id['\"]\]\s*\)",
            text,
        ):
            issues.append(
                f"{test_file.relative_to(workspace)} pasa un `str` de JSON directo a `db.get(..., ...['id'])` "
                "sobre columnas `Uuid(as_uuid=True)` (fallará en SQLite fallback); envuélvelo en `uuid.UUID(...)`."
            )
            break
    return issues


def _e2e_manifest_contract_issues(workspace: Path, quality: dict[str, Any]) -> list[str]:
    e2e = quality.get("e2e") if isinstance(quality.get("e2e"), dict) else {}
    if not e2e.get("required"):
        return []
    issues: list[str] = []
    runner = workspace / ".kosmo" / "e2e" / "runner.mjs"
    real_runner = workspace / ".kosmo" / "e2e" / "run-real.sh"
    manifest = workspace / ".kosmo" / "e2e" / "manifest.json"
    if not runner.exists() or not real_runner.exists():
        issues.append("El contrato exige E2E real, pero falta el runner o el orquestador run-real.sh.")
    if not manifest.exists():
        issues.append("El contrato exige E2E real, pero falta el manifiesto de flujos UI.")
        return issues

    try:
        manifest_value = json.loads(read_generated_text(manifest))
    except (OSError, ValueError, TypeError):
        manifest_value = {}
    static_ids: set[str] = set()
    for flow in manifest_value.get("flows", []) if isinstance(manifest_value, dict) else []:
        if not isinstance(flow, dict):
            continue
        for step in flow.get("steps", []) or []:
            if not isinstance(step, dict):
                continue
            path = str(step.get("path") or step.get("url") or "")
            static_ids.update(
                value
                for value in re.findall(
                    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b",
                    path,
                )
                if value != "00000000-0000-0000-0000-000000000000"
            )
    if static_ids:
        issues.append(
            "Los flujos E2E usan UUIDs estáticos. Deben navegar desde listados o IDs creados por el flujo; no reutilices IDs de mocks."
        )
    flows = manifest_value.get("flows", []) if isinstance(manifest_value, dict) else []
    declared_flows = {str(flow) for flow in (e2e.get("flows") or [])}
    actual_flows = {
        str(flow.get("id")) for flow in flows if isinstance(flow, dict) and flow.get("id")
    }
    if declared_flows and not declared_flows.issubset(actual_flows):
        issues.append(
            "El contrato de calidad declara flujos E2E que no existen en manifest.json: "
            + ", ".join(sorted(declared_flows - actual_flows))
        )
    allowed_actions = {
        "goto", "fill", "click", "select", "check", "uncheck",
        "expect_text", "expect_visible", "expect_url", "expect_path", "wait", "api",
    }
    for flow in flows:
        if not isinstance(flow, dict):
            issues.append("Cada flujo E2E debe ser un objeto JSON.")
            continue
        flow_id = str(flow.get("id") or "(sin id)")
        steps = flow.get("steps") or []
        if not steps:
            issues.append(f"El flujo E2E {flow_id} no tiene pasos.")
        if not any(
            isinstance(step, dict)
            and step.get("action") in {"expect_visible", "expect_text"}
            for step in steps
        ):
            issues.append(
                f"El flujo E2E {flow_id} no tiene una verificación visible; agrega expect_visible/expect_text."
            )
        unknown = sorted({
            str(step.get("action"))
            for step in steps
            if isinstance(step, dict) and step.get("action") not in allowed_actions
        })
        if unknown:
            issues.append(f"El flujo E2E {flow_id} usa acciones no soportadas: {', '.join(unknown)}.")
    if isinstance(manifest_value, dict):
        issues.extend(_manifest_testid_issues(workspace, manifest_value))
    return issues


def quality_contract_issues(
    workspace: Path,
    spec_id: str | None,
    *,
    scope: str = "all",
) -> list[str]:
    """Gates flexibles derivados del contrato de calidad de la spec."""
    if not spec_id:
        return []
    quality_path = workspace / ".kosmo" / "specs" / spec_id / "quality.json"
    if not quality_path.exists():
        return []
    try:
        quality = json.loads(read_generated_text(quality_path))
    except (OSError, ValueError, TypeError):
        return ["El contrato de calidad no es JSON válido."]
    if not isinstance(quality, dict):
        return ["El contrato de calidad debe ser un objeto JSON."]
    issues: list[str] = []

    if scope in ("all", "frontend"):
        issues.extend(_frontend_quality_contract_issues(workspace, quality, scope=scope))
    if scope in ("all", "backend"):
        issues.extend(_backend_quality_contract_issues(workspace))
    if scope == "all":
        issues.extend(_e2e_manifest_contract_issues(workspace, quality))
    return issues


def legacy_path_issues(workspace: Path, *, scope: str = "all") -> list[str]:
    """Detecta archivos en rutas de compatibilidad prohibidas por el contrato."""
    issues: list[str] = []
    targets: list[str] = []
    if scope in ("all", "backend", "schemas"):
        targets.extend(LEGACY_BACKEND_PATHS)
    if scope in ("all", "frontend"):
        targets.extend(LEGACY_FRONTEND_PATHS)
    for legacy_rel_path in targets:
        candidate = workspace / legacy_rel_path
        if candidate.is_file() or (candidate.is_dir() and any(candidate.rglob("*"))):
            issues.append(
                f"Ruta de compatibilidad prohibida '{legacy_rel_path}': mueve la implementación a la ruta canónica del módulo."
            )
    return issues


def _meaningful_assertion(body: str, *, frontend: bool = False) -> bool:
    if frontend:
        arguments = re.findall(r"expect\s*\(([^)]*)\)", body)
        return bool(arguments) and any(
            argument.strip().lower() not in {"true", "1", "false", "0"}
            for argument in arguments
        )
    if re.search(r"self\.assert\w+\s*\(", body):
        return True
    assertions = re.findall(r"(?m)^\s*assert\s+([^\n]+)", body)
    expressions = {match.strip().lower() for match in assertions if match.strip()}
    if any(expression not in {"true", "1", "not false"} for expression in expressions):
        return True
    return bool(re.search(r"pytest\.raises\s*\(", body))


def _frontend_test_body(name: str, text: str) -> str | None:
    match = re.search(rf"\b(?:test|it)\s*\(\s*['\"`]{re.escape(name)}['\"`]", text)
    if not match:
        return None
    rest = text[match.end() :]
    arrow_idx = rest.find("=>")
    if arrow_idx < 0:
        return rest
    after_arrow = rest[arrow_idx + 2 :].lstrip()
    if not after_arrow.startswith("{"):
        return after_arrow.split("\n", 1)[0]
    opening = match.end() + arrow_idx + 2 + (len(rest[arrow_idx + 2 :]) - len(after_arrow))
    depth = 0
    quote: str | None = None
    escaped = False
    for index in range(opening, len(text)):
        current_char = text[index]
        if escaped:
            escaped = False
            continue
        if quote:
            if current_char == "\\" and quote != "`":
                escaped = True
            elif current_char == quote:
                quote = None
            continue
        if current_char in ("'", '"', "`"):
            quote = current_char
        elif current_char == "{":
            depth += 1
        elif current_char == "}":
            depth -= 1
            if depth == 0:
                return text[opening : index + 1]
    return text[opening:]


def collect_generated_test_sources(workspace: Path | None) -> dict[str, str]:
    """Recolecta fuentes de pruebas generadas en backend/frontend excluyendo dependencias."""
    if workspace is None or not workspace.exists():
        return {}
    texts: dict[str, str] = {}
    for root in (
        workspace / "src" / "backend" / "tests",
        workspace / "src" / "backend" / "backend" / "tests",
        workspace / "src" / "frontend" / "src",
        workspace / "src" / "frontend" / "tests",
    ):
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix not in {".py", ".ts", ".tsx"}:
                continue
            if any(part in {"node_modules", ".venv", "dist"} for part in path.parts):
                continue
            content = read_generated_text(path)
            if content:
                texts[path.as_posix()] = content
    return texts


def _find_test(name: str, texts: dict[str, str]) -> tuple[bool, bool]:
    for text in texts.values():
        definition = re.search(
            rf"(?m)^(?P<indent>[ \t]*)(?:async\s+)?def\s+{re.escape(name)}\s*\([^)]*\)\s*(?:->[^:\n]+)?:",
            text,
        )
        if definition:
            start = definition.end()
            indent = definition.group("indent")
            following = re.search(
                rf"(?m)^{re.escape(indent)}(?:(?:async\s+)?(?:def|class)\s+|@)",
                text[start:],
            )
            body = text[start : start + following.start()] if following else text[start:]
            return True, _meaningful_assertion(body)
        frontend_body = _frontend_test_body(name, text)
        if frontend_body is not None:
            return True, _meaningful_assertion(frontend_body, frontend=True)
    return False, False


def _regeneration_plan_traceability_issues(workspace: Path) -> list[str]:
    """Verifica trazabilidad sobre `.kosmo/regeneration_plan.md` y tests de specs modificadas."""
    plan_path = workspace / ".kosmo" / "regeneration_plan.md"
    if not plan_path.exists():
        return []
    plan_text = read_generated_text(plan_path)
    issues: list[str] = []
    heading_re = re.compile(r"(?m)^###\s+((?:REGEN-)?TASK-[^\n]+)\n")
    matches = list(heading_re.finditer(plan_text))
    for match_idx, match in enumerate(matches):
        block_end = matches[match_idx + 1].start() if match_idx + 1 < len(matches) else len(plan_text)
        task_id = match.group(1).split(":", 1)[0].strip()
        block = plan_text[match.end() : block_end]
        fields = {
            field_key.strip().lower(): field_val.strip()
            for field_key, field_val in TASK_FIELD_RE.findall(block)
        }
        action = (fields.get("acción") or fields.get("accion") or fields.get("action") or "").lower()
        if any(token in action for token in ("delete", "eliminar", "remove", "borrar", "migration", "migracion", "migración")):
            continue
        archivo = fields.get("archivo", "") or fields.get("archivos", "")
        paths = sorted({p.rstrip(".,;:)`") for p in TASK_PATH_RE.findall(archivo)}) or sorted(
            {p.rstrip(".,;:)`") for p in TASK_PATH_RE.findall(block)}
        )
        for rel_path in paths:
            candidate = workspace / rel_path.rstrip("/")
            if rel_path.endswith("/"):
                if not candidate.is_dir():
                    issues.append(f"{task_id}: falta el directorio declarado '{rel_path}'.")
            elif not candidate.exists():
                issues.append(f"{task_id}: no existe el archivo declarado '{rel_path}'.")
    return issues


def standalone_traceability_issues(workspace: Path, spec_id: str | None) -> list[str]:
    """Valida trazabilidad requisito->tarea->archivo->test usando solo archivos en disco."""
    if not spec_id:
        return []
    regen_plan_path = workspace / ".kosmo" / "regeneration_plan.md"
    is_regen_plan_mode = regen_plan_path.exists()
    tech_path = workspace / ".kosmo" / "specs" / spec_id / "technical_requirements.json"
    tasks_path = workspace / "specs" / spec_id / "tasks.md"

    issues: list[str] = []
    if is_regen_plan_mode:
        issues.extend(_regeneration_plan_traceability_issues(workspace))

    spec_ids_to_check = [spec_id]
    if is_regen_plan_mode:
        changes_brief_path = workspace / ".kosmo" / "regeneration_changes.md"
        if changes_brief_path.exists():
            brief_text = read_generated_text(changes_brief_path)
            for changed_sid in re.findall(r"--- CHANGES FOR SPEC '[^']+' \(`([^`]+)`", brief_text):
                if changed_sid and changed_sid not in spec_ids_to_check:
                    spec_ids_to_check.append(changed_sid)

    test_texts = collect_generated_test_sources(workspace)
    if not is_regen_plan_mode and not tech_path.exists():
        return []

    if not is_regen_plan_mode:
        try:
            tech = json.loads(read_generated_text(tech_path))
        except (OSError, ValueError, TypeError):
            return ["El contrato técnico oculto no es un JSON válido."]

        requirements: dict[str, dict[str, Any]] = {}
        for item in tech.get("requirements", []) or []:
            if isinstance(item, dict) and item.get("id"):
                requirements[str(item["id"]).upper()] = item

        tasks_text = read_generated_text(tasks_path) if tasks_path.exists() else ""
        covered_reqs: set[str] = set()
        if tasks_text:
            matches = list(TASK_HEADING_RE.finditer(tasks_text))
            for match_idx, match in enumerate(matches):
                block_end = matches[match_idx + 1].start() if match_idx + 1 < len(matches) else len(tasks_text)
                task_id = match.group(1).strip()
                block = tasks_text[match.end():block_end]
                fields = {field_key.strip(): field_val.strip() for field_key, field_val in TASK_FIELD_RE.findall(block)}
                raw_reqs = " ".join([fields.get("Requisito Satisfecho", ""), fields.get("Requisitos", ""), block])
                req_ids = {f"REQ-{int(req_num):02d}" for req_num in TASK_REQ_RE.findall(raw_reqs)}
                covered_reqs.update(req_ids)
                archivo = fields.get("Archivo", "") or fields.get("Archivos", "")
                paths = sorted({declared_path.rstrip(".,;:)") for declared_path in TASK_PATH_RE.findall(archivo)}) or sorted(
                    {declared_path.rstrip(".,;:)") for declared_path in TASK_PATH_RE.findall(block)}
                )
                for rel_path in paths:
                    candidate = workspace / rel_path.rstrip("/")
                    if rel_path.endswith("/"):
                        if not candidate.is_dir():
                            issues.append(f"{task_id}: falta el directorio declarado '{rel_path}'.")
                    elif not candidate.exists():
                        issues.append(f"{task_id}: no existe el archivo declarado '{rel_path}'.")

        for req_id, item in requirements.items():
            if tasks_text and req_id not in covered_reqs:
                issues.append(f"Trazabilidad: {req_id} sin tarea asociada en specs/{spec_id}/tasks.md.")
            tests = sorted({name for raw in item.get("required_tests") or [] for name in TEST_NAME_RE.findall(str(raw))})
            for test_name in tests:
                exists, assertive = _find_test(test_name, test_texts)
                if not exists:
                    issues.append(f"Trazabilidad: {test_name} requerido por {req_id} no encontrado en tests.")
                elif not assertive:
                    issues.append(f"Trazabilidad: {test_name} no contiene una assertion verificable.")
        return issues

    for sid in spec_ids_to_check:
        sid_tech_path = workspace / ".kosmo" / "specs" / sid / "technical_requirements.json"
        if not sid_tech_path.exists():
            continue
        try:
            tech = json.loads(read_generated_text(sid_tech_path))
        except (OSError, ValueError, TypeError):
            issues.append(f"El contrato técnico oculto de {sid} no es un JSON válido.")
            continue
        for item in tech.get("requirements", []) or []:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            req_id = str(item["id"]).upper()
            tests = sorted({name for raw in item.get("required_tests") or [] for name in TEST_NAME_RE.findall(str(raw))})
            for test_name in tests:
                exists, assertive = _find_test(test_name, test_texts)
                if not exists:
                    issues.append(f"Trazabilidad ({sid}): {test_name} requerido por {req_id} no encontrado en tests.")
                elif not assertive:
                    issues.append(f"Trazabilidad ({sid}): {test_name} no contiene una assertion verificable.")
    return issues


def backend_startup_health_and_cors_script() -> str:
    """Script inline cerrado para validar arranque de FastAPI + /health + CORS."""
    return (
        "import os, socket, threading, time, urllib.error, urllib.request, uvicorn\n"
        "dev_url = (os.environ.get('KOSMO_POSTGRES_DEV_URL') or os.environ.get('DATABASE_URL') or '').strip()\n"
        "if dev_url.startswith('postgres://'):\n"
        "    dev_url = 'postgresql+psycopg://' + dev_url[len('postgres://'):]\n"
        "elif dev_url.startswith('postgresql://'):\n"
        "    dev_url = 'postgresql+psycopg://' + dev_url[len('postgresql://'):]\n"
        "os.environ['DATABASE_URL'] = dev_url or 'sqlite:///:memory:'\n"
        "from backend.main import app\n"
        "s = socket.socket(); s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]; s.close()\n"
        "server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='error'))\n"
        "thread_err = []\n"
        "def _serve():\n"
        "    try:\n"
        "        server.run()\n"
        "    except BaseException as exc:\n"
        "        thread_err.append(exc)\n"
        "t = threading.Thread(target=_serve, daemon=True)\n"
        "t.start()\n"
        "probe_origin = next((o.strip() for o in os.environ.get('BACKEND_CORS_ORIGINS', '').split(',') if o.strip()), 'http://localhost:5173')\n"
        "try:\n"
        "    last_err = None\n"
        "    for _ in range(50):\n"
        "        if thread_err:\n"
        "            raise thread_err[0]\n"
        "        try:\n"
        "            req = urllib.request.Request(\n"
        "                f'http://127.0.0.1:{port}/health',\n"
        "                headers={'Origin': probe_origin},\n"
        "            )\n"
        "            with urllib.request.urlopen(req, timeout=3) as resp:\n"
        "                assert resp.status == 200, f'status={resp.status}'\n"
        "                cors = resp.headers.get('Access-Control-Allow-Origin')\n"
        "                assert cors in (probe_origin, '*'), f'cors={cors} (expected {probe_origin})'\n"
        "                last_err = None\n"
        "                break\n"
        "        except (AssertionError, urllib.error.HTTPError):\n"
        "            raise\n"
        "        except Exception as exc:\n"
        "            last_err = exc\n"
        "            time.sleep(0.1)\n"
        "    if last_err is not None:\n"
        "        raise last_err\n"
        "finally:\n"
        "    server.should_exit = True\n"
        "    t.join(timeout=1.5)\n"
        "print('Backend smoke & CORS probe passed!')\n"
    )


def frontend_dist_browser_check_script() -> str:
    """Script inline para ejecutar un smoke test con Playwright y Chromium sobre ./dist."""
    return (
        "let chromium;\n"
        "let lastPwErr = '';\n"
        "for (const mod of [\n"
        "  'playwright-core',\n"
        "  '/usr/lib/node_modules/playwright-core',\n"
        "  'playwright',\n"
        "  '/usr/lib/node_modules/playwright',\n"
        "]) {\n"
        "  try {\n"
        "    ({ chromium } = require(mod));\n"
        "    if (chromium) break;\n"
        "  } catch (e) {\n"
        "    lastPwErr = e && e.message ? e.message : String(e);\n"
        "  }\n"
        "}\n"
        "if (!chromium) {\n"
        "  console.log('[INFO] Playwright omitido: paquete no disponible (' + lastPwErr + ')');\n"
        "  process.exit(0);\n"
        "}\n"
        "const fs = require('fs');\n"
        "if (!fs.existsSync('./dist/index.html')) {\n"
        "  console.log('[INFO] Playwright omitido: dist/index.html no existe');\n"
        "  process.exit(0);\n"
        "}\n"
        "let server;\n"
        "try {\n"
        "  server = Bun.serve({\n"
        "    port: 0,\n"
        "    fetch(req) {\n"
        "      const url = new URL(req.url);\n"
        "      if (url.pathname.startsWith('/api')) {\n"
        "        return new Response('[]', { status: 200, headers: { 'Content-Type': 'application/json' } });\n"
        "      }\n"
        "      let p = './dist' + url.pathname;\n"
        "      if (url.pathname === '/' || !fs.existsSync(p)) p = './dist/index.html';\n"
        "      return new Response(Bun.file(p));\n"
        "    }\n"
        "  });\n"
        "} catch (e) {\n"
        "  console.log('[INFO] Playwright omitido: servidor Bun no pudo iniciar:', e.message);\n"
        "  process.exit(0);\n"
        "}\n"
        "(async () => {\n"
        "  let browser;\n"
        "  try {\n"
        "    browser = await chromium.launch({\n"
        "      headless: true,\n"
        "      args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage']\n"
        "    });\n"
        "  } catch (err) {\n"
        "    server.stop();\n"
        "    console.log('[INFO] Playwright omitido: chromium no disponible en entorno (' + err.message + ')');\n"
        "    process.exit(0);\n"
        "  }\n"
        "  try {\n"
        "    const page = await browser.newPage();\n"
        "    const errors = [];\n"
        "    page.on('pageerror', (err) => errors.push(err.message));\n"
        "    page.on('console', (msg) => {\n"
        "      if (msg.type() === 'error') {\n"
        "        const text = msg.text();\n"
        "        if (!text.includes('Failed to load resource') && !text.includes('ERR_CONNECTION_REFUSED') && !text.includes('fetch')) {\n"
        "          errors.push(text);\n"
        "        }\n"
        "      }\n"
        "    });\n"
        "    await page.goto('http://127.0.0.1:' + server.port, { waitUntil: 'domcontentloaded', timeout: 10000 });\n"
        "    await new Promise(r => setTimeout(r, 800));\n"
        "    const rootHtml = await page.$eval('#root', el => el.innerHTML).catch(() => '');\n"
        "    const bodyText = await page.$eval('body', el => el.innerText).catch(() => '');\n"
        "    if (errors.length > 0) {\n"
        "      console.error('Errores en ejecución de frontend capturados por Playwright:\\n' + errors.join('\\n'));\n"
        "      process.exit(1);\n"
        "    }\n"
        "    if (!rootHtml.trim() && !bodyText.trim()) {\n"
        "      console.error('Pantalla en blanco detectada por Playwright: el frontend no renderizó contenido en el navegador.');\n"
        "      process.exit(1);\n"
        "    }\n"
        "    console.log('Playwright smoke passed: Frontend montó en Chromium sin errores de ejecución en consola.');\n"
        "    process.exit(0);\n"
        "  } catch (err) {\n"
        "    console.error('Fallo en prueba Playwright:', err.message);\n"
        "    process.exit(1);\n"
        "  } finally {\n"
        "    if (browser) await browser.close();\n"
        "    server.stop();\n"
        "  }\n"
        "})();\n"
    )


def _smoke_python(backend_dir: Path) -> str:
    for python_rel_path in (".venv/bin/python", ".venv/bin/python3", ".venv/Scripts/python.exe"):
        candidate = backend_dir / python_rel_path
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return sys.executable or "python3"


def run_smoke(workspace: Path) -> dict[str, list[str]]:
    """Ejecuta smoke backend y smoke frontend (Playwright) de forma cerrada y determinista."""
    errors: list[str] = []
    warnings: list[str] = []

    backend_dir = workspace / "src" / "backend"
    if (backend_dir / "backend" / "main.py").exists():
        python_executable = _smoke_python(backend_dir)
        try:
            smoke_process = subprocess.run(
                [python_executable, "-c", backend_startup_health_and_cors_script()],
                cwd=backend_dir,
                env=os.environ.copy(),
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if smoke_process.returncode != 0:
                tail = (smoke_process.stderr or smoke_process.stdout or "").strip()[-800:]
                errors.append(f"smoke backend falló: {tail or f'exit={smoke_process.returncode}'}")
        except subprocess.TimeoutExpired:
            errors.append("smoke backend: timeout tras 30s")
        except OSError as exc:
            errors.append(f"smoke backend no pudo ejecutarse: {exc}")

    frontend_dir = workspace / "src" / "frontend"
    if (frontend_dir / "package.json").exists():
        if not (frontend_dir / "dist" / "index.html").exists():
            errors.append(
                "src/frontend/dist/index.html no existe; ejecuta `bun run build` antes de `--stage smoke`."
            )
        else:
            bun_bin = shutil.which("bun")
            if not bun_bin:
                warnings.append("Bun no disponible en PATH; smoke frontend (playwright) omitido.")
            else:
                smoke_env = os.environ.copy()
                if "PLAYWRIGHT_BROWSERS_PATH" not in smoke_env and Path("/opt/playwright").exists():
                    smoke_env["PLAYWRIGHT_BROWSERS_PATH"] = "/opt/playwright"
                try:
                    smoke_process = subprocess.run(
                        [bun_bin, "-e", frontend_dist_browser_check_script()],
                        cwd=frontend_dir,
                        env=smoke_env,
                        capture_output=True,
                        text=True,
                        timeout=30,
                        check=False,
                    )
                    output = f"{smoke_process.stdout or ''}\n{smoke_process.stderr or ''}".strip()
                    if smoke_process.returncode != 0:
                        errors.append(f"smoke frontend (playwright) falló: {output[-800:] or f'exit={smoke_process.returncode}'}")
                    elif "[INFO] Playwright omitido:" in output:
                        warnings.append(output.splitlines()[-1])
                except subprocess.TimeoutExpired:
                    errors.append("smoke frontend (playwright): timeout tras 30s")
                except OSError as exc:
                    warnings.append(f"smoke frontend (playwright) omitido: {exc}")

    return {"errors": errors, "warnings": warnings}


def run_stage(
    workspace: Path,
    spec_id: str | None = None,
    spec_name: str | None = None,
    *,
    stage: str = "all",
) -> dict[str, list[str]]:
    """Ejecuta las validaciones estáticas (y smoke opcional) para una etapa del flujo."""
    if stage == "smoke":
        return run_smoke(workspace)
    if spec_id is None or spec_name is None:
        meta_path = workspace / ".kosmo" / "spec_meta.json"
        if meta_path.exists():
            try:
                meta = json.loads(read_generated_text(meta_path))
                spec_id = spec_id or meta.get("spec_id")
                spec_name = spec_name or meta.get("spec_name")
            except (OSError, ValueError, TypeError):
                pass

    errors: list[str] = []
    warnings: list[str] = []

    if stage == "schemas":
        backend_pkg = workspace / "src" / "backend" / "backend"
        if backend_pkg.exists():
            pwd_issue = password_minimum_issue(backend_pkg)
            if pwd_issue:
                errors.append(pwd_issue)
            errors.extend(_pydantic_column_length_issues(backend_pkg))
        errors.extend(_sqlite_compatibility_issues(workspace, scope="schemas"))
        errors.extend(security_contract_issues(workspace, spec_id))
        errors.extend(legacy_path_issues(workspace, scope="schemas"))
    elif stage == "backend":
        errors.extend(deploy_contract_fatal(workspace, include_frontend=False))
        errors.extend(_sqlite_compatibility_issues(workspace, scope="backend"))
        errors.extend(security_contract_issues(workspace, spec_id))
        errors.extend(auth_contract_issues(workspace, spec_id))
        errors.extend(quality_contract_issues(workspace, spec_id, scope="backend"))
        errors.extend(legacy_path_issues(workspace, scope="backend"))
        warnings.extend(deploy_contract_warnings(workspace))
    elif stage == "frontend":
        errors.extend(deploy_contract_fatal(workspace, include_frontend=True))
        errors.extend(security_contract_issues(workspace, spec_id))
        errors.extend(quality_contract_issues(workspace, spec_id, scope="frontend"))
        errors.extend(check_api_frontend_parity(workspace, spec_id))
        errors.extend(legacy_path_issues(workspace, scope="frontend"))
    else:
        errors.extend(deploy_contract_fatal(workspace, include_frontend=True))
        errors.extend(_sqlite_compatibility_issues(workspace, scope="all"))
        errors.extend(check_spec_implementation(workspace, spec_id, spec_name))
        errors.extend(quality_contract_issues(workspace, spec_id, scope="all"))
        errors.extend(security_contract_issues(workspace, spec_id))
        errors.extend(auth_contract_issues(workspace, spec_id))
        errors.extend(legacy_path_issues(workspace, scope="all"))
        errors.extend(standalone_traceability_issues(workspace, spec_id))
        warnings.extend(deploy_contract_warnings(workspace))

    return {"errors": list(dict.fromkeys(errors)), "warnings": list(dict.fromkeys(warnings))}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validador estático de reglas KOSMO en el workspace.")
    parser.add_argument(
        "--stage",
        choices=("schemas", "backend", "frontend", "smoke", "all"),
        default="all",
        help="Etapa de validación incremental a ejecutar.",
    )
    parser.add_argument("--workspace", default=".", help="Ruta raíz del workspace.")
    parser.add_argument("--spec-id", default=None, help="ID de la especificación activa.")
    parser.add_argument("--spec-name", default=None, help="Nombre de la especificación activa.")
    args = parser.parse_args(argv)

    workspace = Path(args.workspace).resolve()
    result = run_stage(workspace, spec_id=args.spec_id, spec_name=args.spec_name, stage=args.stage)
    for warn in result["warnings"]:
        print(f"[WARN] {warn}")
    if result["errors"]:
        print(f"[KOSMO CHECK FAIL - stage={args.stage}] {len(result['errors'])} problema(s):")
        for err in result["errors"]:
            print(f" - {err}")
        return 1
    print(f"[KOSMO CHECK OK - stage={args.stage}] 0 errores.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
