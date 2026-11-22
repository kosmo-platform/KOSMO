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


def _backend_py_files(workspace: Path) -> list[Path]:
    pkg = workspace / "src" / "backend" / "backend"
    if not pkg.exists():
        return []
    return [p for p in pkg.rglob("*.py") if "tests" not in p.parts]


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
    else:
        violations.append("No existe src/backend/backend/main.py")

    if not include_frontend:
        return violations

    api_dir = frontend / "src" / "api"
    if api_dir.exists():
        found = any(
            "import.meta.env.VITE_API_URL" in read_generated_text(f)
            for f in api_dir.glob("*.ts*")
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
        all_text = "\n".join(read_generated_text(p).lower() for p in py_files)
        if "cors_origins" not in all_text:
            warnings.append(
                "CORS no proviene de variable de entorno (usa settings/os.environ: BACKEND_CORS_ORIGINS)"
            )
        if "database_url" not in all_text:
            warnings.append(
                "La BD no lee DATABASE_URL del entorno (Render usa PostgreSQL)"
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
        for im in include_prefix_re.finditer(main_content):
            pref = im.group("prefix").strip()
            if pref:
                main_prefixes.append(pref)

    scan_roots = [scoped_dir] if scoped_dir is not None else [backend_pkg]
    primary_entities: set[str] = set()
    sub_routes: set[str] = set()
    for scan_root in scan_roots:
        for p in scan_root.rglob("*.py"):
            if "tests" in p.parts:
                continue
            content = read_generated_text(p)
            pref_match = router_prefix_re.search(content)
            local_prefix = pref_match.group(1).strip() if pref_match else ""
            if not local_prefix and scoped_dir is not None and len(main_prefixes) == 1:
                local_prefix = main_prefixes[0]
            for m in route_regex.finditer(content):
                raw_path = m.group("path")
                full_path = f"{local_prefix.rstrip('/')}/{raw_path.lstrip('/')}" if local_prefix else raw_path
                segments = [seg.strip().lower() for seg in full_path.split("/") if seg.strip()]
                for seg in segments:
                    if seg.startswith("{"):
                        continue
                    if seg not in infra_segments and len(seg) > 2:
                        primary_entities.add(seg)
                        break
                raw_segments = [seg.strip().lower() for seg in raw_path.split("/") if seg.strip()]
                static_raw = [
                    seg for seg in raw_segments if not seg.startswith("{") and seg not in {"api", "v1", "v2", "v3", "health"}
                ]
                if len(static_raw) >= 2 or (
                    len(raw_segments) >= 2 and any(s.startswith("{") for s in raw_segments[:-1]) and not raw_segments[-1].startswith("{")
                ):
                    last_seg = static_raw[-1] if static_raw else ""
                    if last_seg and len(last_seg) > 2:
                        sub_routes.add(f"/{last_seg}")

    if not primary_entities:
        return []

    consumer_texts: list[str] = []
    for f in frontend_src.rglob("*.ts*"):
        if "tests" in f.parts or "node_modules" in f.parts:
            continue
        rel_parts = f.relative_to(frontend_src).parts
        if rel_parts and rel_parts[0] == "api":
            continue
        consumer_texts.append(read_generated_text(f).lower())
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
            exported_syms = [fn or const for fn, const in export_sym_re.findall(api_text) if fn or const]
            if any(re.search(rf"\b{re.escape(sym.lower())}\b", all_frontend) for sym in exported_syms):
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
            for req in tech_data.get("requirements", []) or []:
                if not isinstance(req, dict):
                    continue
                ui_obs = req.get("ui_obligations") or []
                if isinstance(ui_obs, list) and any("backend_only" in str(x).lower() for x in ui_obs):
                    for ep in req.get("api_contracts") or []:
                        for seg in re.findall(r"/([a-z0-9_-]{3,})", str(ep).lower()):
                            backend_only_routes.add(f"/{seg}")

    missing_sub_routes = [
        sr
        for sr in sorted(sub_routes)
        if sr not in backend_only_routes
        and sr not in all_wired_frontend
        and sr.lstrip("/") not in backend_only_routes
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
    if missing_sub_routes and any("<" in txt for txt in consumer_texts):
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
                str(s.get("id"))
                for s in (mdata.get("specs") or [])
                if isinstance(s, dict) and s.get("implemented") and str(s.get("id")) != str(spec_id)
            }
            has_prior_specs = bool(prior_ids)
        except (OSError, ValueError, TypeError):
            pass

    base_py_files = {"__init__.py", "database.py", "main.py"}
    scoped_backend = (backend_pkg / meta_slug) if (has_prior_specs and meta_slug) else backend_pkg
    custom_py_files = (
        [
            p for p in scoped_backend.rglob("*.py")
            if p.name != "__init__.py" and "tests" not in p.parts
        ]
        if scoped_backend.exists()
        else []
    )
    if not has_prior_specs:
        custom_py_files = [p for p in custom_py_files if p.name not in base_py_files]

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
                meta_slug in read_generated_text(f).lower()
                for f in frontend_src.rglob("*.ts*")
                if f.is_file() and "tests" not in f.parts and "node_modules" not in f.parts
            )
            if not (scoped_fe.exists() and any(scoped_fe.rglob("*.ts*"))) and not slug_mentioned:
                violations.append(
                    f"El módulo funcional '{spec_name}' no fue implementado en frontend: "
                    f"no se crearon vistas en src/frontend/src/views/{meta_slug}/"
                )
        else:
            all_ts = [
                p for p in frontend_src.rglob("*.ts*")
                if p.name not in ("main.tsx", "client.ts", "index.css", "vite-env.d.ts") and "tests" not in p.parts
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
        has_val or (min_len is not None and min_len >= 8)
        for _rel, _line, _cls, exempt, min_len, has_val in candidates
        if not exempt
    )

    for rel, lineno, cls_name, exempt, min_len, has_val in candidates:
        if has_val or (min_len is not None and min_len >= 8):
            continue
        if exempt and has_strong_schema and min_len is None:
            continue
        if exempt and has_strong_schema and min_len is not None and min_len < 8:
            # Si ya existe un schema fuerte de registro/creación y este es Login/Update, permitirlo.
            continue
        return (
            f"{rel}:{lineno} (clase {cls_name}): el campo password no exige mínimo de 8 caracteres "
            "en Pydantic (usa `password: str = Field(..., min_length=8)`)."
        )
    return None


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
            p
            for p in (frontend_root / "src").rglob("*.ts*")
            if p.is_file() and (p.name == "setup.ts" or "test" in p.parts) and "node_modules" not in p.parts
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
    business_routes = [r for r in dict.fromkeys(route_matches) if r not in {"/", "*"}]
    if len(business_routes) < 2:
        return []
    non_app_texts = [
        read_generated_text(path)
        for path in frontend_src.rglob("*.tsx")
        if path.is_file() and not _is_test_or_vendor(path) and path != app_tsx
    ]
    combined = "\n".join(non_app_texts)
    if not any(tok in combined for tok in ("<Link", "<NavLink", "navigate(")):
        return []
    orphans: list[str] = []
    for route in business_routes:
        static_prefix = route.split("/:", 1)[0]
        if static_prefix and static_prefix not in combined:
            orphans.append(route)
    if orphans:
        return [
            "Rutas declaradas en App.tsx sin enlaces visibles ni navegación desde las vistas: "
            + ", ".join(orphans[:6])
        ]
    return []


def _manifest_testid_issues(workspace: Path, manifest_value: dict[str, Any]) -> list[str]:
    frontend_root = workspace / "src" / "frontend"
    frontend_src = frontend_root / "src"
    if not frontend_src.is_dir():
        return []
    source_texts = [
        read_generated_text(p)
        for p in frontend_src.rglob("*.ts*")
        if p.is_file() and not _is_test_or_vendor(p)
    ]
    if (frontend_root / "index.html").is_file():
        source_texts.append(read_generated_text(frontend_root / "index.html"))
    combined = "\n".join(source_texts)
    testid_re = re.compile(r"""data-testid\s*=\s*['"]?([A-Za-z0-9_.:@/-]+)['"]?""")
    missing: list[str] = []
    for flow in manifest_value.get("flows", []) or []:
        if not isinstance(flow, dict):
            continue
        for step in flow.get("steps", []) or []:
            if not isinstance(step, dict):
                continue
            selector = str(step.get("selector") or "")
            for testid in testid_re.findall(selector):
                if testid in combined:
                    continue
                parts = testid.split("-")
                matched_dynamic = any(
                    f"{'-'.join(parts[:idx])}-${{" in combined
                    for idx in range(2, len(parts) + 1)
                )
                if not matched_dynamic:
                    missing.append(testid)
    if missing:
        unique_missing = list(dict.fromkeys(missing))
        return [
            "Selectores `data-testid` exigidos por `.kosmo/e2e/manifest.json` no encontrados en el frontend: "
            + ", ".join(unique_missing[:8])
        ]
    return []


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
                path for path in frontend.rglob("*")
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

    if scope in ("all", "backend"):
        backend_tests = workspace / "src" / "backend" / "tests"
        if backend_tests.exists():
            for test_file in backend_tests.rglob("*.py"):
                text = read_generated_text(test_file)
                if "/tmp/" in text or "\\tmp\\" in text:
                    issues.append(
                        f"{test_file.relative_to(workspace)} usa una ruta /tmp fija; usa `tmp_path` o `tempfile` para compatibilidad Windows/Mac/Linux."
                    )
                    break

    if scope == "all":
        e2e = quality.get("e2e") if isinstance(quality.get("e2e"), dict) else {}
        if e2e.get("required"):
            runner = workspace / ".kosmo" / "e2e" / "runner.mjs"
            real_runner = workspace / ".kosmo" / "e2e" / "run-real.sh"
            manifest = workspace / ".kosmo" / "e2e" / "manifest.json"
            if not runner.exists() or not real_runner.exists():
                issues.append(
                    "El contrato exige E2E real, pero falta el runner o el orquestador run-real.sh."
                )
            if not manifest.exists():
                issues.append("El contrato exige E2E real, pero falta el manifiesto de flujos UI.")
            else:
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
                            value for value in re.findall(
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
                    "expect_text", "expect_visible", "wait", "api",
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


def legacy_path_issues(workspace: Path, *, scope: str = "all") -> list[str]:
    """Detecta archivos en rutas de compatibilidad prohibidas por el contrato."""
    issues: list[str] = []
    targets: list[str] = []
    if scope in ("all", "backend", "schemas"):
        targets.extend(LEGACY_BACKEND_PATHS)
    if scope in ("all", "frontend"):
        targets.extend(LEGACY_FRONTEND_PATHS)
    for rel in targets:
        candidate = workspace / rel
        if candidate.is_file() or (candidate.is_dir() and any(candidate.rglob("*"))):
            issues.append(
                f"Ruta de compatibilidad prohibida '{rel}': mueve la implementación a la ruta canónica del módulo."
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
        ch = text[index]
        if escaped:
            escaped = False
            continue
        if quote:
            if ch == "\\" and quote != "`":
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if ch in ("'", '"', "`"):
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[opening : index + 1]
    return text[opening:]


def _collect_test_texts(workspace: Path) -> dict[str, str]:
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


def standalone_traceability_issues(workspace: Path, spec_id: str | None) -> list[str]:
    """Valida trazabilidad requisito->tarea->archivo->test usando solo archivos en disco."""
    if not spec_id:
        return []
    tech_path = workspace / ".kosmo" / "specs" / spec_id / "technical_requirements.json"
    tasks_path = workspace / "specs" / spec_id / "tasks.md"
    if not tech_path.exists():
        return []
    try:
        tech = json.loads(read_generated_text(tech_path))
    except (OSError, ValueError, TypeError):
        return ["El contrato técnico oculto no es un JSON válido."]

    issues: list[str] = []
    requirements: dict[str, dict[str, Any]] = {}
    for item in tech.get("requirements", []) or []:
        if isinstance(item, dict) and item.get("id"):
            requirements[str(item["id"]).upper()] = item

    tasks_text = read_generated_text(tasks_path) if tasks_path.exists() else ""
    covered_reqs: set[str] = set()
    if tasks_text:
        matches = list(TASK_HEADING_RE.finditer(tasks_text))
        for idx, match in enumerate(matches):
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(tasks_text)
            task_id = match.group(1).strip()
            block = tasks_text[match.end():end]
            fields = {k.strip(): v.strip() for k, v in TASK_FIELD_RE.findall(block)}
            raw_reqs = " ".join([fields.get("Requisito Satisfecho", ""), fields.get("Requisitos", ""), block])
            req_ids = {f"REQ-{int(n):02d}" for n in TASK_REQ_RE.findall(raw_reqs)}
            covered_reqs.update(req_ids)
            archivo = fields.get("Archivo", "") or fields.get("Archivos", "")
            paths = sorted({p.rstrip(".,;:)") for p in TASK_PATH_RE.findall(archivo)}) or sorted(
                {p.rstrip(".,;:)") for p in TASK_PATH_RE.findall(block)}
            )
            for rel_path in paths:
                candidate = workspace / rel_path.rstrip("/")
                if rel_path.endswith("/"):
                    if not candidate.is_dir():
                        issues.append(f"{task_id}: falta el directorio declarado '{rel_path}'.")
                elif not candidate.exists():
                    issues.append(f"{task_id}: no existe el archivo declarado '{rel_path}'.")

    test_texts = _collect_test_texts(workspace)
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


def backend_smoke_script() -> str:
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
        "try:\n"
        "    last_err = None\n"
        "    for _ in range(50):\n"
        "        if thread_err:\n"
        "            raise thread_err[0]\n"
        "        try:\n"
        "            req = urllib.request.Request(\n"
        "                f'http://127.0.0.1:{port}/health',\n"
        "                headers={'Origin': 'https://app-web.onrender.com'},\n"
        "            )\n"
        "            with urllib.request.urlopen(req, timeout=3) as resp:\n"
        "                assert resp.status == 200, f'status={resp.status}'\n"
        "                cors = resp.headers.get('Access-Control-Allow-Origin')\n"
        "                assert cors in ('https://app-web.onrender.com', '*'), f'cors={cors}'\n"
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


def playwright_smoke_script() -> str:
    """Script inline para ejecutar un smoke test con Playwright y Chromium sobre ./dist."""
    return (
        "let chromium;\n"
        "try {\n"
        "  ({ chromium } = require('playwright'));\n"
        "} catch (e) {\n"
        "  try {\n"
        "    ({ chromium } = require('/usr/lib/node_modules/playwright'));\n"
        "  } catch (e2) {\n"
        "    console.log('[INFO] Playwright omitido: paquete no disponible (' + e2.message + ')');\n"
        "    process.exit(0);\n"
        "  }\n"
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
    for rel in (".venv/bin/python", ".venv/bin/python3", ".venv/Scripts/python.exe"):
        candidate = backend_dir / rel
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return sys.executable or "python3"


def run_smoke(workspace: Path) -> dict[str, list[str]]:
    """Ejecuta smoke backend y smoke frontend (Playwright) de forma cerrada y determinista."""
    errors: list[str] = []
    warnings: list[str] = []

    backend_dir = workspace / "src" / "backend"
    if (backend_dir / "backend" / "main.py").exists():
        py = _smoke_python(backend_dir)
        try:
            proc = subprocess.run(
                [py, "-c", backend_smoke_script()],
                cwd=backend_dir,
                env=os.environ.copy(),
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode != 0:
                tail = (proc.stderr or proc.stdout or "").strip()[-800:]
                errors.append(f"smoke backend falló: {tail or f'exit={proc.returncode}'}")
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
                env = os.environ.copy()
                if "PLAYWRIGHT_BROWSERS_PATH" not in env and Path("/opt/playwright").exists():
                    env["PLAYWRIGHT_BROWSERS_PATH"] = "/opt/playwright"
                try:
                    proc = subprocess.run(
                        [bun_bin, "-e", playwright_smoke_script()],
                        cwd=frontend_dir,
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=30,
                        check=False,
                    )
                    output = f"{proc.stdout or ''}\n{proc.stderr or ''}".strip()
                    if proc.returncode != 0:
                        errors.append(f"smoke frontend (playwright) falló: {output[-800:] or f'exit={proc.returncode}'}")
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
        errors.extend(security_contract_issues(workspace, spec_id))
        errors.extend(legacy_path_issues(workspace, scope="schemas"))
    elif stage == "backend":
        errors.extend(deploy_contract_fatal(workspace, include_frontend=False))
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
        errors.extend(check_spec_implementation(workspace, spec_id, spec_name))
        errors.extend(quality_contract_issues(workspace, spec_id, scope="all"))
        errors.extend(security_contract_issues(workspace, spec_id))
        errors.extend(auth_contract_issues(workspace, spec_id))
        errors.extend(legacy_path_issues(workspace, scope="all"))
        errors.extend(standalone_traceability_issues(workspace, spec_id))
        warnings.extend(deploy_contract_warnings(workspace))

    return {"errors": errors, "warnings": warnings}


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
