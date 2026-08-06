"""Database tools for the KOSMO agents.

These tools are called by the LLM agent via LangChain tool calling.
User identity (user_id, project_id, access_token) is injected via
LangGraph's config.configurable, not passed by the agent itself.
"""

import difflib
import json
from pathlib import Path

try:
    import jsonschema
except ImportError:
    jsonschema = None

from langchain_core.tools import tool
from langgraph.config import get_config
from pydantic import BaseModel, Field

from app.db.supabase import get_supabase_admin_client, get_supabase_user_client


def _get_db_client(ctx: dict):
    try:
        return get_supabase_admin_client()
    except Exception:
        return get_supabase_user_client(ctx.get("access_token", ""))


def _save_document_clean(client, project_id: str, doc_key: str, content: str, spec_id: str | None = None):
    from datetime import datetime, timezone
    now_iso = datetime.now(timezone.utc).isoformat()

    query = client.table("documents").select("id").eq("project_id", project_id).eq("doc_key", doc_key)
    if spec_id:
        query = query.eq("spec_id", spec_id)
    else:
        query = query.is_("spec_id", "null")

    existing = query.order("updated_at", desc=True).order("created_at", desc=True).execute()

    if existing and existing.data and len(existing.data) > 0:
        doc_id = existing.data[0]["id"]
        client.table("documents").update({
            "content": content,
            "generated": True,
            "updated_at": now_iso,
        }).eq("id", doc_id).execute()

        if len(existing.data) > 1:
            for dup in existing.data[1:]:
                dup_id = dup.get("id")
                if dup_id:
                    try:
                        client.table("documents").delete().eq("id", dup_id).execute()
                    except Exception:
                        pass
    else:
        data = {
            "project_id": project_id,
            "doc_key": doc_key,
            "content": content,
            "generated": True,
            "updated_at": now_iso,
        }
        if spec_id:
            data["spec_id"] = spec_id
        client.table("documents").insert(data).execute()


_DESIGN_SCHEMA = None
_ROADMAP_SCHEMA = None


def _get_design_schema():
    global _DESIGN_SCHEMA
    if _DESIGN_SCHEMA is None:
        schema_path = (
            Path(__file__).resolve().parent.parent.parent.parent
            / "framework-design-kit"
            / "schemas"
            / "design.schema.json"
        )
        _DESIGN_SCHEMA = json.loads(schema_path.read_text(encoding="utf-8"))
    return _DESIGN_SCHEMA


def _get_roadmap_schema():
    global _ROADMAP_SCHEMA
    if _ROADMAP_SCHEMA is None:
        schema_path = (
            Path(__file__).resolve().parent.parent.parent.parent
            / "framework-roadmap-kit"
            / "schemas"
            / "roadmap.schema.json"
        )
        _ROADMAP_SCHEMA = json.loads(schema_path.read_text(encoding="utf-8"))
    return _ROADMAP_SCHEMA


DEFAULT_STEERING = """## Convenciones Tecnológicas del Proyecto

### Frontend
- Framework: React 18 con Vite 5
- Lenguaje: TypeScript estricto
- Estilos: TailwindCSS v3
- Iconos: lucide-react
- Ruteo: react-router-dom@6
- Estilo visual: rounded-2xl, shadow-sm, bg-slate-50, text-slate-900, transition-all

### Backend
- Framework: FastAPI
- ORM: SQLAlchemy 2.0 async
- Validación: Pydantic v2

### Base de Datos
- Motor: SQLite (archivo local app.db)
- Driver: aiosqlite

### API
- Estilo: REST
- Formato: JSON
- Autenticación: La define el contrato de cada spec; si el diseño incluye auth,
  implementar el mecanismo indicado de forma local y documentar sus dependencias.
- CORS: allow_origins=['*']

### Entorno
- Tipo: Prototipo local (MVP)
- Sin PostgreSQL ni Supabase en el código generado
- Base de datos: SQLite local con SQLAlchemy + aiosqlite
"""


def _get_context():
    """Extract authenticated context from LangGraph config."""
    config = get_config()
    return config["configurable"]


@tool
def get_project_info() -> str:
    """Get the current project's name and description. Use this first to understand
    what the user wants to build."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])

    result = (
        client.table("projects")
        .select("name,description")
        .eq("id", ctx["project_id"])
        .maybe_single()
        .execute()
    )
    if not result or not result.data:
        return "Error: project not found."
    p = result.data
    return f"Project: {p['name']}\nDescription: {p['description']}"


def _sanitize_brief(content: str | None) -> str | None:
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


@tool
def save_brief(content: str) -> str:
    """Save the product discovery document (brief). Pass the FULL markdown content
    including all sections. This creates or updates the brief for the current project."""
    if len(content) > 100_000:
        return "Error: content too large (max 100,000 characters)."

    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])

    _save_document_clean(client, ctx["project_id"], "brief", _sanitize_brief(content), None)
    return "Brief saved successfully."


@tool
def read_full_brief() -> str:
    """Read the FULL saved brief content directly from the database.
    Use this when you need to verify that all sections are present and complete.
    This bypasses the transcript truncation limits."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])

    try:
        result = (
            client.table("documents")
            .select("content")
            .eq("project_id", ctx["project_id"])
            .is_("spec_id", "null")
            .eq("doc_key", "brief")
            .execute()
        )
        if result and result.data and len(result.data) > 0:
            c = result.data[0].get("content", "")
            return _sanitize_brief(c) or ""
    except Exception as e:
        return f"Error reading brief: {e}"
    return "Error: could not read brief from database."


@tool
def create_specs(specs_json: str) -> str:
    """Create multiple specs from a JSON array. Each spec must have 'name' and 'description'.
    Example: [{"name":"Gestión de Inventario","description":"Los usuarios registran..."}]
    Saves all specs with auto-incremented positions."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])

    try:
        specs = json.loads(specs_json)
    except json.JSONDecodeError:
        return 'Error: invalid JSON. Expected [{"name": "...", "description": "..."}]'

    if not isinstance(specs, list):
        return "Error: expected a JSON array"

    # Fetch existing specs for in-place matching
    existing_res = (
        client.table("specs")
        .select("*")
        .eq("project_id", ctx["project_id"])
        .order("position")
        .execute()
    )
    existing_specs = existing_res.data if existing_res and existing_res.data else []
    existing_by_name = {str(s.get("name", "")).strip().lower(): s for s in existing_specs if s.get("name")}
    existing_by_pos = {s.get("position"): s for s in existing_specs if "position" in s}

    # Pass 1: Upsert all specs
    created_map = {}
    created_list = []
    processed_ids = set()

    for i, spec in enumerate(specs):
        if not isinstance(spec, dict) or "name" not in spec:
            continue
        spec_name = str(spec["name"]).strip()
        deps_val = spec.get("dependencies", "Ninguna")
        if isinstance(deps_val, list):
            deps_str = ", ".join(deps_val) if deps_val else "Ninguna"
        else:
            deps_str = str(deps_val) if deps_val else "Ninguna"

        match = existing_by_name.get(spec_name.lower()) or existing_by_pos.get(i)

        spec_data = {
            "project_id": ctx["project_id"],
            "name": spec_name,
            "description": spec.get("description", ""),
            "position": i,
            "dependencies": deps_str,
        }

        if match and "id" in match:
            spec_id = match["id"]
            processed_ids.add(spec_id)
            try:
                result = client.table("specs").update(spec_data).eq("id", spec_id).execute()
            except Exception:
                spec_data.pop("dependencies", None)
                result = client.table("specs").update(spec_data).eq("id", spec_id).execute()
        else:
            try:
                result = client.table("specs").insert(spec_data).execute()
            except Exception:
                spec_data.pop("dependencies", None)
                result = client.table("specs").insert(spec_data).execute()

        if result and result.data:
            spec_id = result.data[0]["id"]
            created_map[spec_name] = spec_id
            created_list.append({"id": spec_id, "name": spec_name, "dependencies": deps_str})

    # Cleanup unreferenced old specs if any
    for old_spec in existing_specs:
        old_id = old_spec.get("id")
        if old_id and old_id not in processed_ids:
            try:
                client.table("specs").delete().eq("id", old_id).execute()
            except Exception:
                pass

    # Pass 2: Update dependencies
    for spec in specs:
        if not isinstance(spec, dict) or "name" not in spec:
            continue
        deps = spec.get("dependencies", [])
        if not isinstance(deps, list) or not deps:
            continue

        spec_id = created_map.get(str(spec["name"]).strip())
        if not spec_id:
            continue

        dep_ids = []
        for dep_name in deps:
            matches = difflib.get_close_matches(dep_name, list(created_map.keys()), n=1, cutoff=0.7)
            if matches:
                matched_name = matches[0]
                dep_ids.append(created_map[matched_name])

        if dep_ids:
            client.table("specs").update({"dependencies": dep_ids}).eq("id", spec_id).execute()

    return f"Created {len(created_list)} specs: {json.dumps(created_list)}"


@tool
def read_all_specs() -> str:
    """Read ALL specs for the current project from the database.
    Returns name, description, and position for each spec.
    Use this to verify which specs exist and what they contain."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])

    try:
        result = (
            client.table("specs")
            .select("id,name,description,position")
            .eq("project_id", ctx["project_id"])
            .order("position")
            .execute()
        )
        if not result or not result.data:
            return "No specs found for this project."

        lines = []
        for s in result.data:
            lines.append(f"## {s['name']} (position {s['position']})\n{s.get('description', '')}")
        return "\n\n".join(lines)
    except Exception:
        pass
    return "Error: could not read specs from database."


@tool
def read_spec_info() -> str:
    """Read the current spec's name and description. Use this to focus the requirements
    ONLY on the interaction described for this specific module."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])

    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    result = (
        client.table("specs")
        .select("name,description,dependencies")
        .eq("id", spec_id)
        .maybe_single()
        .execute()
    )
    if not result or not result.data:
        return "Error: spec not found."

    s = result.data

    dep_text = "Ninguna."
    deps_uuids = s.get("dependencies")
    if deps_uuids and isinstance(deps_uuids, list) and len(deps_uuids) > 0:
        # Resolve UUIDs to names
        dep_res = client.table("specs").select("name").in_("id", deps_uuids).execute()
        if dep_res and dep_res.data:
            dep_names = [d["name"] for d in dep_res.data]
            dep_text = f"[{', '.join(dep_names)}]"

    return f"Módulo: {s['name']}\nInteracción del usuario: {s['description']}\nDependencias Upstream: {dep_text}"


@tool
def save_overview(content: str) -> str:
    """Save the overview document for the current spec. Pass the FULL markdown content."""
    if len(content) > 100_000:
        return "Error: content too large (max 100,000 characters)."

    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])

    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    client.table("documents").upsert(
        {
            "project_id": ctx["project_id"],
            "spec_id": spec_id,
            "doc_key": "overview",
            "content": content,
            "generated": True,
        },
        on_conflict="project_id,spec_id,doc_key",
    ).execute()

    return "Overview saved successfully."


@tool
def read_overview() -> str:
    """Read the FULL saved overview document directly from the database for the current spec.
    Use this to understand the specific boundaries (In-Scope and Out-of-Scope) of the module."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])

    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    try:
        res = (
            client.table("documents")
            .select("content")
            .eq("project_id", ctx["project_id"])
            .eq("spec_id", spec_id)
            .eq("doc_key", "overview")
            .maybe_single()
            .execute()
        )
        if res and res.data and res.data.get("content"):
            return res.data["content"]
        return "Error: Overview document not found or empty."
    except Exception as e:
        return f"Error reading overview: {e!s}"


@tool
def save_requirements(content: str) -> str:
    """Save the requirements document for the current spec. Pass the FULL markdown content."""
    if len(content) > 100_000:
        return "Error: content too large (max 100,000 characters)."

    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])

    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    client.table("documents").upsert(
        {
            "project_id": ctx["project_id"],
            "spec_id": spec_id,
            "doc_key": "requirements",
            "content": content,
            "generated": True,
        },
        on_conflict="project_id,spec_id,doc_key",
    ).execute()

    return "Requirements saved successfully."


@tool
def read_full_requirements() -> str:
    """Read the FULL saved requirements content directly from the database.
    Use this when you need to verify that all sections are present and complete."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])

    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    try:
        result = (
            client.table("documents")
            .select("content")
            .eq("project_id", ctx["project_id"])
            .eq("spec_id", spec_id)
            .eq("doc_key", "requirements")
            .execute()
        )
        if result and result.data and len(result.data) > 0:
            return result.data[0].get("content", "")
    except Exception:
        pass
    return "Error: could not read requirements from database."


class SemanticRelationship(BaseModel):
    source: str = Field(..., description="Nombre exacto de la clase origen")
    target: str = Field(..., description="Nombre exacto de la clase destino")
    type: str = Field(
        ...,
        description="Tipo de relación (ej. ClassInheritance, ClassAggregation, ClassComposition, ClassDependency, ClassUnidirectional, ClassBidirectional)",
    )


class SemanticClass(BaseModel):
    name: str = Field(..., description="Nombre de la clase de dominio (ej. Usuario, Producto, Rol)")
    stereotype: str = Field(
        "entity",
        description="Estereotipo: 'entity' para entidades de negocio, 'enum' para enumeraciones. NUNCA usar controller, service, repository, handler u otras clases técnicas.",
    )
    owner: str = Field(
        "",
        description="Spec/modulo propietario de esta entidad (ej. 'Control de Usuarios')",
    )
    attributes: list[str] = Field(
        default_factory=list,
        description="Atributos con sintaxis Python: 'nombre_completo: str', 'email: str (unique)', 'activo: bool = True', 'precio: float'. Usar tipos Python nativos: str, int, float, bool, datetime. Anotar constraints entre parentesis: (unique), (PK), (FK -> OtraClase), (optional). NO usar prefijos UML (+, -, #).",
    )
    methods: list[str] = Field(
        default_factory=list,
        description="Metodos de dominio (rara vez necesarios en modelo de negocio). Dejar vacio si no hay logica de dominio.",
    )
    invariants: list[str] = Field(
        default_factory=list,
        description="Reglas de negocio inviolables: ['email unico en el sistema', 'stock >= 0', 'password_hash no puede ser nulo']",
    )


@tool
def save_design(classes: list[SemanticClass], relationships: list[SemanticRelationship]) -> str:
    """Save the design document for the current spec. Pass the lists of classes and relationships."""
    print(
        f"📐 [AGENT TOOL] save_design invoked with {len(classes)} classes, {len(relationships)} relationships"
    )

    content = json.dumps(
        {
            "classes": [c.model_dump() if hasattr(c, "model_dump") else c.dict() for c in classes],
            "relationships": [
                r.model_dump() if hasattr(r, "model_dump") else r.dict() for r in relationships
            ],
        }
    )

    if len(content) > 100_000:
        return "Error: content too large (max 100,000 characters)."

    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])

    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    client.table("documents").upsert(
        {
            "project_id": ctx["project_id"],
            "spec_id": spec_id,
            "doc_key": "design",
            "content": content,
            "generated": True,
        },
        on_conflict="project_id,spec_id,doc_key",
    ).execute()

    return "Design saved successfully."


def _save_design_doc_key(markdown: str, doc_key: str, label: str) -> str:
    """Helper to save a design sub-document with a specific doc_key."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return f"Error: No spec_id in context for {label}."
    if not markdown or len(markdown.strip()) < 50:
        return f"Error: {label} content is too short. Generate a COMPLETE document."
    client.table("documents").upsert(
        {
            "project_id": ctx["project_id"],
            "spec_id": spec_id,
            "doc_key": doc_key,
            "content": markdown,
            "generated": True,
        },
        on_conflict="project_id,spec_id,doc_key",
    ).execute()
    print(f"  ✅ [SUCCESS] {label} saved ({len(markdown)} chars)")
    return f"{label} saved successfully ({len(markdown)} chars)."


@tool
def save_design_routes(markdown: str) -> str:
    """Save the Web Routes and UI Components design document.
    Must include COMPLETE tables for: web routes (path, user/goal, components, data actions, states)
    and components (ID, type, responsibility, inputs/outputs, dependencies), followed by the
    COMPLETE file plan (path, create/modify, responsibility, component ID).
    Every route MUST declare 4 states: loading, empty, error, success."""
    return _save_design_doc_key(markdown, "design_routes", "Design Routes & Components")


@tool
def save_design_api(markdown: str) -> str:
    """Save the API Endpoints and Contracts design document.
    Must include COMPLETE table of ALL endpoints with: operation ID, HTTP method,
    FULL route path (e.g. POST /api/mi_modulo/auth/login), authorization,
    request schema with typed fields (Python syntax), response schema with typed fields,
    and error codes with HTTP status. This is the BINDING contract for code generation."""
    return _save_design_doc_key(markdown, "design_api", "Design API Contracts")


@tool
def save_design_files(markdown: str) -> str:
    """Save the Project Structure design document.
    Must include ONLY the complete directory tree using ├── └── │ syntax with
    [Existente] and [Nuevo] markers. Do not include Markdown tables or a file plan:
    the file plan belongs in save_design_routes.
    This determines what files get created during code generation."""
    return _save_design_doc_key(markdown, "design_files", "Design Project Structure")

@tool
def read_full_design() -> str:
    """Read the four required design artifacts for the current spec.

    Code and task generation must consume routes/components, API contracts,
    project structure, and domain UML together; no legacy monolithic document
    is used as a substitute.
    """
    ctx = _get_context()
    client = _get_db_client(ctx)

    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    try:
        result = (
            client.table("documents")
            .select("doc_key, content")
            .eq("project_id", ctx["project_id"])
            .eq("spec_id", spec_id)
            .in_("doc_key", ["design_routes", "design_api", "design_files", "design"])
            .execute()
        )
        if result and result.data:
            doc_map = {row["doc_key"]: row["content"] for row in result.data}
            required = ["design_routes", "design_api", "design_files", "design"]
            missing = [key for key in required if not doc_map.get(key, "").strip()]
            if missing:
                return "Error: incomplete design artifacts: " + ", ".join(missing)
            out = "=== WEB ROUTES AND COMPONENTS ===\n\n" + doc_map["design_routes"]
            out += "\n\n=== API CONTRACTS ===\n\n" + doc_map["design_api"]
            out += "\n\n=== PROJECT STRUCTURE ===\n\n" + doc_map["design_files"]
            out += "\n\n=== DOMAIN MODEL UML ===\n\n" + doc_map["design"]
            return out
    except Exception as e:
        print(f"Error reading full design: {e}")
    return "Error: could not read design document from database."


@tool
def save_roadmap(content: str) -> str:
    """Save the roadmap to the database. Use this after generating the global project roadmap."""
    if len(content) > 100_000:
        return "Error: content too large (max 100,000 characters)."

    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])

    _save_document_clean(client, ctx["project_id"], "roadmap", content, None)
    return "Roadmap saved successfully."


@tool
def read_full_roadmap() -> str:
    """Read the full global roadmap of the project.
    Use this to understand the planned modules and their dependencies."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])

    try:
        result = (
            client.table("documents")
            .select("content")
            .eq("project_id", ctx["project_id"])
            .is_("spec_id", "null")
            .eq("doc_key", "roadmap")
            .order("updated_at", desc=True)
            .order("created_at", desc=True)
            .execute()
        )
        if result and result.data and len(result.data) > 0:
            return result.data[0].get("content", "")
    except Exception:
        pass
    return "Error: could not read roadmap from database."


@tool
def read_upstream_requirements() -> str:
    """Read the requirements of the specs that this spec depends on.
    Use this to understand the existing business rules and terminology so you can extend them."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    spec_res = client.table("specs").select("dependencies").eq("id", spec_id).execute()
    if not spec_res or not spec_res.data:
        return "Error: Spec not found."

    deps = spec_res.data[0].get("dependencies", [])
    if not deps:
        return "No upstream dependencies. You are a foundational spec. Define rules and terminology from scratch."

    reqs = (
        client.table("documents")
        .select("spec_id, content")
        .in_("spec_id", deps)
        .eq("doc_key", "requirements")
        .execute()
    )
    if not reqs or not reqs.data:
        return "Upstream dependencies found, but they have no requirements yet. You may proceed."

    result = "=== UPSTREAM REQUIREMENTS ===\n\n"
    for r in reqs.data:
        result += f"{r['content']}\n\n---\n\n"
    return result


@tool
def save_design_draft(markdown: str, semantic_json: str = "{}") -> str:
    """Save the full-stack design draft (design.md + structured JSON).
    semantic_json MUST be a COMPLETE JSON conforming to the design schema.
    It must include api.endpoints[], web.routes[], data.entities[], components[],
    file_plan[], directory_structure, traceability, and tests.
    This JSON is BINDING for code generation — do NOT pass '{}' or empty values."""
    print(f"🎨 [AGENT TOOL] save_design_draft invoked (markdown: {len(markdown)} chars)")
    ctx = _get_context()
    spec_id = ctx.get("spec_id") or ""

    if not semantic_json or semantic_json.strip() in ["", "{}"]:
        return (
            "ERROR: semantic_json is REQUIRED and cannot be empty or '{}'.\n"
            "You MUST generate a COMPLETE structured JSON with:\n"
            "  - api.endpoints[]: every endpoint (method, path, request, response, errors)\n"
            "  - web.routes[]: every page route (path, purpose, components, states)\n"
            "  - data.entities[]: every data entity (id, owner, fields, invariants)\n"
            "  - components[]: every component (id, kind, responsibility, dependencies)\n"
            "  - file_plan[]: every file (path, change, responsibility, component_id)\n"
            "  - directory_structure: complete project tree\n"
            "  - traceability[] and tests[]\n"
            "Please call save_design_draft() again with a populated semantic_json."
        )

    try:
        data = json.loads(semantic_json)
    except Exception as e:
        return f"ERROR: semantic_json is not valid JSON: {e}"

    if not isinstance(data, dict):
        return "ERROR: semantic_json must be a JSON object."

    if "schema_version" not in data:
        data["schema_version"] = "1.0"
    if "spec_id" not in data or not data["spec_id"]:
        data["spec_id"] = spec_id

    # Validate against the design schema if available
    validation_errors = []
    try:
        schema = _get_design_schema()
        if jsonschema is not None:
            validator = jsonschema.Draft202012Validator(schema)
            for err in validator.iter_errors(data):
                path = " → ".join(str(p) for p in err.path) if err.path else "(root)"
                validation_errors.append(f"  - {path}: {err.message}")
    except Exception as schema_err:
        print(f"  ⚠️ Schema validation skipped: {schema_err}")

    if validation_errors:
        return (
            "ERROR: semantic_json does NOT conform to the design schema.\n"
            "Missing or invalid fields:\n"
            + "\n".join(validation_errors[:10])
            + "\n\nPlease fix these issues and call save_design_draft() again."
        )

    semantic_json = json.dumps(data, indent=2, ensure_ascii=False)

    # Quick structural checks even if jsonschema not available
    required_keys = ["api", "web", "data", "components", "directory_structure"]
    missing = [k for k in required_keys if k not in data]
    if missing:
        return (
            f"ERROR: semantic_json is missing required top-level keys: {missing}.\n"
            "The design schema requires: api (with endpoints), web (with routes), "
            "data (with entities), components, and directory_structure."
        )

    client = _get_db_client(ctx)
    if not spec_id:
        return "Error: No spec_id in context."

    client.table("documents").upsert(
        {
            "project_id": ctx["project_id"],
            "spec_id": spec_id,
            "doc_key": "design_doc",
            "content": markdown,
            "generated": True,
        },
        on_conflict="project_id,spec_id,doc_key",
    ).execute()

    client.table("documents").upsert(
        {
            "project_id": ctx["project_id"],
            "spec_id": spec_id,
            "doc_key": "design_json",
            "content": semantic_json,
            "generated": True,
        },
        on_conflict="project_id,spec_id,doc_key",
    ).execute()

    endpoints_count = len(data.get("api", {}).get("endpoints", []))
    routes_count = len(data.get("web", {}).get("routes", []))
    entities_count = len(data.get("data", {}).get("entities", []))
    print(f"  ✅ [SUCCESS] Design draft saved: {endpoints_count} endpoints, {routes_count} routes, {entities_count} entities")
    return f"Design draft saved successfully. JSON validated. {endpoints_count} endpoints, {routes_count} web routes, {entities_count} entities."


@tool
def save_research(content: str) -> str:
    """Save design research and architectural decisions for the current spec."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    client.table("documents").upsert(
        {
            "project_id": ctx["project_id"],
            "spec_id": spec_id,
            "doc_key": "design_research",
            "content": content,
            "generated": True,
        },
        on_conflict="project_id,spec_id,doc_key",
    ).execute()

    return "Research saved successfully."


@tool
def save_design_review(review_json: str) -> str:
    """Save the design rubric evaluation result for the current spec.
    review_json should contain: status, score, blocking_gaps, repair_instructions."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    client.table("documents").upsert(
        {
            "project_id": ctx["project_id"],
            "spec_id": spec_id,
            "doc_key": "design_review",
            "content": review_json,
            "generated": True,
        },
        on_conflict="project_id,spec_id,doc_key",
    ).execute()

    return "Design review saved."


@tool
def record_design_gap(gap_description: str, requirement_refs: str) -> str:
    """Record a blocking design gap when ambiguity or contradiction in requirements
    prevents the agent from making a design decision without human input.
    gap_description: concrete question for the human.
    requirement_refs: comma-separated requirement IDs that originate the gap."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    gap_data = json.dumps(
        {
            "description": gap_description,
            "requirement_refs": [r.strip() for r in requirement_refs.split(",")],
            "status": "blocked",
        }
    )

    client.table("documents").upsert(
        {
            "project_id": ctx["project_id"],
            "spec_id": spec_id,
            "doc_key": "design_review",
            "content": gap_data,
            "generated": True,
        },
        on_conflict="project_id,spec_id,doc_key",
    ).execute()

    return "Design gap recorded. The design is BLOCKED pending human decision."


@tool
def read_steering() -> str:
    """Read the project's technology conventions and architectural standards.
    Returns steering document if configured, otherwise returns platform defaults."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])

    try:
        result = (
            client.table("documents")
            .select("content")
            .eq("project_id", ctx["project_id"])
            .is_("spec_id", "null")
            .eq("doc_key", "steering")
            .execute()
        )
        if result and result.data and len(result.data) > 0:
            content = result.data[0].get("content", "")
            if content.strip():
                return content
    except Exception:
        pass

    return DEFAULT_STEERING


@tool
def read_full_design_doc() -> str:
    """Read the full-stack design Markdown document from the database."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    try:
        result = (
            client.table("documents")
            .select("content")
            .eq("project_id", ctx["project_id"])
            .eq("spec_id", spec_id)
            .eq("doc_key", "design_doc")
            .execute()
        )
        if result and result.data and len(result.data) > 0:
            return result.data[0].get("content", "")
    except Exception:
        pass
    return "Error: could not read design document from database."


@tool
def read_full_design_json() -> str:
    """Read the validated full-stack design JSON from the database."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    try:
        result = (
            client.table("documents")
            .select("content")
            .eq("project_id", ctx["project_id"])
            .eq("spec_id", spec_id)
            .eq("doc_key", "design_json")
            .execute()
        )
        if result and result.data and len(result.data) > 0:
            return result.data[0].get("content", "")
    except Exception:
        pass
    return "Error: could not read design JSON from database."


@tool
def read_upstream_architecture() -> str:
    """Read the design artifacts of upstream specs.
    Returns full-stack design JSON and class diagrams from dependent specs."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    spec_res = client.table("specs").select("dependencies").eq("id", spec_id).execute()
    if not spec_res or not spec_res.data:
        return "Error: Spec not found."

    deps = spec_res.data[0].get("dependencies", [])
    if not deps:
        return "No upstream dependencies. You are a foundational spec. Create all necessary architecture from scratch."

    designs = (
        client.table("documents")
        .select("spec_id, doc_key, content")
        .in_("spec_id", deps)
        .in_("doc_key", ["design_json", "design"])
        .execute()
    )
    if not designs or not designs.data:
        return "Upstream dependencies found, but they have no design architecture yet. You may proceed."

    result = "=== UPSTREAM ARCHITECTURE ===\n\n"
    for d in designs.data:
        result += f"[{d['doc_key'].upper()}]\n{d['content']}\n\n---\n\n"
    return result


def fetch_accumulated_project_context(client, project_id: str, current_spec_id: str | None = None) -> str:
    """Fetch accumulated context of all completed specs in the project (having a design_doc or design)."""
    try:
        specs_res = (
            client.table("specs")
            .select("id, name, description, position, dependencies")
            .eq("project_id", project_id)
            .order("position")
            .execute()
        )
        if not specs_res or not specs_res.data:
            return ""

        docs_res = (
            client.table("documents")
            .select("spec_id, doc_key, content")
            .eq("project_id", project_id)
            .in_("doc_key", ["overview", "requirements", "design_doc", "design"])
            .execute()
        )

        doc_map = {}
        if docs_res and docs_res.data:
            for d in docs_res.data:
                sid = d.get("spec_id")
                if sid:
                    if sid not in doc_map:
                        doc_map[sid] = {}
                    doc_map[sid][d["doc_key"]] = d.get("content", "")

        completed_specs_blocks = []
        for spec in specs_res.data:
            sid = spec["id"]
            if current_spec_id and sid == current_spec_id:
                continue

            s_docs = doc_map.get(sid, {})
            design_doc = s_docs.get("design_doc", "").strip()
            design_uml = s_docs.get("design", "").strip()

            # Include ONLY specs with finished design (as explicitly requested by user)
            if not design_doc and not design_uml:
                continue

            spec_name = spec.get("name", "Unnamed Spec")
            spec_desc = spec.get("description", "")
            overview = s_docs.get("overview", "")
            reqs = s_docs.get("requirements", "")

            block = f"### SPEC: {spec_name} (ID: {sid})\n"
            if spec_desc:
                block += f"**Description**: {spec_desc}\n"
            if overview:
                block += f"**Overview**: {overview[:800]}\n"
            if reqs:
                block += f"**Requirements (EARS)**:\n{reqs[:1000]}\n"
            if design_doc:
                block += f"**Architecture & Directory (design.md)**:\n{design_doc[:2500]}\n"
            if design_uml:
                block += f"**Domain Model (UML)**:\n{design_uml[:1500]}\n"

            completed_specs_blocks.append(block)

        if not completed_specs_blocks:
            return ""

        return "=== ACCUMULATED PROJECT ARCHITECTURE & COMPLETED SPECS ===\n\n" + "\n---\n\n".join(completed_specs_blocks)
    except Exception as e:
        print(f"Error fetching accumulated project context: {e}")
        return ""


@tool
def read_project_architecture() -> str:
    """Read the accumulated full-stack architecture, design documents, directory structures,
    and domain class models of ALL previously completed specs in the project.
    Use this to ensure your design extends, integrates with, and reuses existing modules,
    APIs, directory paths, and business domain entities without duplicating them."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])
    spec_id = ctx.get("spec_id")
    project_id = ctx.get("project_id")
    if not project_id:
        return "Error: No project_id in context."

    accumulated = fetch_accumulated_project_context(client, project_id, current_spec_id=spec_id)
    if not accumulated:
        return "No previously completed spec designs found in this project. You are designing the initial spec architecture."
    return accumulated


@tool
def save_tasks(content: str) -> str:
    """Save the tasks document to the database. Use this after generating the implementation tasks."""
    print(f"📋 [AGENT TOOL] save_tasks invoked ({len(content)} chars)")
    if len(content) > 200_000:
        return "Error: content too large (max 200,000 characters)."

    ctx = _get_context()
    client = _get_db_client(ctx)

    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    client.table("documents").upsert(
        {
            "project_id": ctx["project_id"],
            "spec_id": spec_id,
            "doc_key": "tasks",
            "content": content,
            "generated": True,
        },
        on_conflict="project_id,spec_id,doc_key",
    ).execute()

    print("  ✅ [SUCCESS] Tasks document saved successfully to database!")
    return "Tasks saved successfully."


@tool
def read_full_tasks() -> str:
    """Read the full tasks markdown document directly from the database.
    Use this when you need to review the existing tasks before modifying them."""
    ctx = _get_context()
    client = _get_db_client(ctx)

    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    try:
        result = (
            client.table("documents")
            .select("content")
            .eq("project_id", ctx["project_id"])
            .eq("spec_id", spec_id)
            .eq("doc_key", "tasks")
            .execute()
        )
        if result and result.data and len(result.data) > 0:
            return result.data[0].get("content", "")
    except Exception:
        pass
    return "Error: could not read tasks from database."
