"""Database tools for the KOSMO agents.

These tools are called by the LLM agent via LangChain tool calling.
User identity (user_id, project_id, access_token) is injected via
LangGraph's config.configurable, not passed by the agent itself.
Persistence is backed by SQLAlchemy ORM with direct connection to the database.
"""
from __future__ import annotations

import difflib
import json
import logging
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langchain_core.tools import tool
from langgraph.config import get_config
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from app.db.session import get_sync_session
from app.modules.projects.models import Document, Project, Spec, SpecDependency

try:
    import jsonschema
except ImportError:
    jsonschema = None


# ── Context & DB Helpers ──────────────────────────────────────────────────────

def _get_context() -> dict[str, Any]:
    """Extract authenticated context from LangGraph config."""
    config = get_config()
    return config["configurable"]


logger = logging.getLogger(__name__)


def _save_document(
    project_id: str,
    doc_key: str,
    content: str,
    spec_id: str | None = None,
) -> None:
    """Atomic save/update of a document using SQLAlchemy sync session."""
    try:
        p_uuid = uuid.UUID(str(project_id))
        s_uuid = uuid.UUID(str(spec_id)) if spec_id else None
    except (ValueError, TypeError):
        return

    try:
        with get_sync_session() as session:
            stmt = select(Document).where(
                Document.project_id == p_uuid,
                Document.doc_key == doc_key,
            )
            if s_uuid:
                stmt = stmt.where(Document.spec_id == s_uuid)
            else:
                stmt = stmt.where(Document.spec_id.is_(None))

            doc = session.execute(stmt).scalar_one_or_none()
            if doc:
                doc.content = content
                doc.generated = True
                doc.updated_at = datetime.now(UTC)
            else:
                doc = Document(
                    project_id=p_uuid,
                    spec_id=s_uuid,
                    doc_key=doc_key,
                    content=content,
                    generated=True,
                )
                session.add(doc)
    except Exception as exc:
        logger.warning("Could not save document via ORM: %s", exc)


def _save_document_clean(
    client_or_none: Any,
    project_id: str,
    doc_key: str,
    content: str,
    spec_id: str | None = None,
) -> None:
    """Backwards compatibility alias for _save_document using SQLAlchemy sync session."""
    _save_document(project_id, doc_key, content, spec_id)


def _read_document(
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
) -> str | None:
    """Reads document content using SQLAlchemy sync session."""
    try:
        p_uuid = uuid.UUID(str(project_id))
        s_uuid = uuid.UUID(str(spec_id)) if spec_id else None
    except (ValueError, TypeError):
        return None

    try:
        with get_sync_session() as session:
            stmt = select(Document.content).where(
                Document.project_id == p_uuid,
                Document.doc_key == doc_key,
            )
            if s_uuid:
                stmt = stmt.where(Document.spec_id == s_uuid)
            else:
                stmt = stmt.where(Document.spec_id.is_(None))

            return session.execute(stmt).scalar_one_or_none()
    except Exception as exc:
        logger.debug("Could not read document via ORM: %s", exc)
        return None


# ── Schema & Constants ────────────────────────────────────────────────────────

_DESIGN_SCHEMA = None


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


DEFAULT_STEERING = """## Convenciones Tecnológicas del Proyecto

### Frontend
- Framework: React 18 con Vite 5
- Lenguaje: TypeScript estricto
- Estilos: TailwindCSS v3
- Iconos: lucide-react
- Ruteo: react-router-dom@6
- Cliente API: Todo consumo de red debe realizarse mediante `apiRequest` en `src/api/client.ts` usando la variable de entorno `VITE_API_URL`. Prohibido terminantemente hardcodear URLs con `localhost` o `127.0.0.1`.
- Estilo visual: rounded-2xl, shadow-sm, bg-slate-50, text-slate-900, transition-all

### Backend
- Framework: FastAPI
- ORM: SQLAlchemy 2.0; PostgreSQL vía DATABASE_URL (SQLite solo en pruebas locales aisladas)
- Validación: Pydantic v2
- Health Check: Endpoint GET `/health` obligatorio devolviendo {"status": "ok"}
- CORS: Middleware CORSMiddleware habilitado leyendo BACKEND_CORS_ORIGINS y soportando subdominios de despliegue en la nube (*.onrender.com)

### Base de Datos
- Desarrollo local: SQLite solo como respaldo aislado de pruebas.
- Producción y verificación: PostgreSQL vía DATABASE_URL.
- Migraciones: Alembic versionado; `alembic upgrade head` al arrancar.
- Prohibido usar `Base.metadata.create_all` como estrategia de producción.
- Prohibido verificar migraciones contra SQLite o crear `app.db` como base de verificación.
- No modificar migraciones publicadas; los cambios de esquema requieren una nueva revisión.

### API
- Estilo: REST
- Formato: JSON
- Autenticación: La define el contrato de cada spec; si el diseño incluye auth, implementar el mecanismo indicado de forma local con endpoints seguros y documentar sus dependencias.

### Entorno y Despliegue
- Compatible con ejecución local y despliegue autónomo en la nube (Render Blueprint)
- Sin dependencias de servicios externos obligatorios; totalmente autocontenido
"""


# ── Tools ─────────────────────────────────────────────────────────────────────

@tool
def get_project_info() -> str:
    """Get the current project's name and description. Use this first to understand
    what the user wants to build."""
    ctx = _get_context()
    try:
        p_uuid = uuid.UUID(ctx["project_id"])
        with get_sync_session() as session:
            proj = session.get(Project, p_uuid)
            if not proj:
                return "Error: project not found."
            return f"Project: {proj.name}\nDescription: {proj.description}"
    except Exception as e:
        return f"Error retrieving project: {e!s}"


def _sanitize_brief(content: str | None) -> str | None:
    if not content:
        return content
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
    generated in the prompt. Always include all sections."""
    if len(content) > 100_000:
        return "Error: content too large (max 100,000 characters)."

    ctx = _get_context()
    sanitized = _sanitize_brief(content) or ""
    _save_document(ctx["project_id"], "brief", sanitized, spec_id=None)
    return "Brief saved successfully."


@tool
def read_full_brief() -> str:
    """Read the FULL saved brief document directly from the database.
    Use this when you need to review the entire brief to extract requirements or specs."""
    ctx = _get_context()
    content = _read_document(ctx["project_id"], "brief", spec_id=None)
    if content:
        return content
    return "Error: brief not found or empty."


@tool
def create_specs(specs_json: str) -> str:
    """Create or update all functional specifications for the project.
    Pass a JSON array of specs with name, description, and optional dependencies.
    Example: [{"name":"Gestión de Inventario","description":"Los usuarios registran..."}]
    Saves all specs with auto-incremented positions."""
    ctx = _get_context()

    try:
        specs = json.loads(specs_json)
    except json.JSONDecodeError:
        return 'Error: invalid JSON. Expected [{"name": "...", "description": "..."}]'

    if not isinstance(specs, list):
        return "Error: expected a JSON array"

    p_uuid = uuid.UUID(ctx["project_id"])

    with get_sync_session() as session:
        # Fetch existing specs for in-place matching
        stmt = select(Spec).where(Spec.project_id == p_uuid).order_by(Spec.position)
        existing_specs = list(session.scalars(stmt).all())
        existing_by_name = {s.name.strip().lower(): s for s in existing_specs if s.name}
        existing_by_pos = {s.position: s for s in existing_specs}

        created_map: dict[str, uuid.UUID] = {}
        created_list = []
        processed_ids: set[uuid.UUID] = set()

        for i, spec in enumerate(specs):
            if not isinstance(spec, dict) or "name" not in spec:
                continue
            spec_name = str(spec["name"]).strip()
            deps_val = spec.get("dependencies", "Ninguna")
            deps_str = ", ".join(deps_val) if isinstance(deps_val, list) else str(deps_val or "Ninguna")

            match = existing_by_name.get(spec_name.lower()) or existing_by_pos.get(i)
            if match:
                match.name = spec_name
                match.description = spec.get("description", "")
                match.position = i
                match.updated_at = datetime.now(UTC)
                spec_obj = match
            else:
                spec_obj = Spec(
                    project_id=p_uuid,
                    name=spec_name,
                    description=spec.get("description", ""),
                    position=i,
                )
                session.add(spec_obj)
                session.flush()

            processed_ids.add(spec_obj.id)
            created_map[spec_name] = spec_obj.id
            created_list.append({"id": str(spec_obj.id), "name": spec_name, "dependencies": deps_str})

        session.flush()

        # Pass 2: Synchronize dependencies in spec_dependencies junction table
        for spec in specs:
            if not isinstance(spec, dict) or "name" not in spec:
                continue
            deps = spec.get("dependencies", [])
            if not isinstance(deps, list):
                deps = []

            spec_id = created_map.get(str(spec["name"]).strip())
            if not spec_id:
                continue

            dep_ids = []
            for dep_name in deps:
                matches = difflib.get_close_matches(dep_name, list(created_map.keys()), n=1, cutoff=0.7)
                if matches:
                    dep_ids.append(created_map[matches[0]])

            session.execute(delete(SpecDependency).where(SpecDependency.spec_id == spec_id))
            for did in dep_ids:
                if did != spec_id:
                    session.add(SpecDependency(spec_id=spec_id, depends_on_spec_id=did))

        return f"Created {len(created_list)} specs: {json.dumps(created_list)}"


@tool
def read_all_specs() -> str:
    """Read ALL specs for the current project from the database.
    Returns name, description, and position for each spec.
    Use this to verify which specs exist and what they contain."""
    ctx = _get_context()
    p_uuid = uuid.UUID(ctx["project_id"])

    with get_sync_session() as session:
        stmt = select(Spec).where(Spec.project_id == p_uuid).order_by(Spec.position)
        specs = session.scalars(stmt).all()
        if not specs:
            return "No specs found for this project."

        formatted = []
        for s in specs:
            formatted.append(f"Position {s.position}: {s.name}\nDescription: {s.description}")

        return f"Found {len(specs)} specs in project:\n\n" + "\n---\n".join(formatted)


@tool
def read_spec_info() -> str:
    """Read the current spec's name, user description, and its upstream dependencies.
    Use this to understand what this specific module should build and what it depends on."""
    ctx = _get_context()
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    s_uuid = uuid.UUID(spec_id)
    p_uuid = uuid.UUID(str(ctx.get("project_id")))
    with get_sync_session() as session:
        s = session.scalar(select(Spec).where(Spec.id == s_uuid, Spec.project_id == p_uuid))
        if not s:
            return "Error: Spec not found."

        dep_names = session.scalars(
            select(Spec.name)
            .join(SpecDependency, Spec.id == SpecDependency.depends_on_spec_id)
            .where(SpecDependency.spec_id == s.id)
        ).all()

        dep_text = f"[{', '.join(dep_names)}]" if dep_names else "Ninguna"
        return f"Módulo: {s.name}\nInteracción del usuario: {s.description}\nDependencias Upstream: {dep_text}"


@tool
def save_overview(content: str) -> str:
    """Save the overview document for the current spec. Pass the FULL markdown content."""
    if len(content) > 100_000:
        return "Error: content too large (max 100,000 characters)."

    ctx = _get_context()
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    _save_document(ctx["project_id"], "overview", content, spec_id=spec_id)
    return "Overview saved successfully."


@tool
def read_overview() -> str:
    """Read the FULL saved overview document directly from the database for the current spec.
    Use this to understand the specific boundaries (In-Scope and Out-of-Scope) of the module."""
    ctx = _get_context()
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    content = _read_document(ctx["project_id"], "overview", spec_id=spec_id)
    if content:
        return content
    return "Error: Overview document not found or empty."


@tool
def save_requirements(content: str) -> str:
    """Save the requirements document for the current spec. Pass the FULL markdown content."""
    if len(content) > 100_000:
        return "Error: content too large (max 100,000 characters)."

    ctx = _get_context()
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    _save_document(ctx["project_id"], "requirements", content, spec_id=spec_id)
    return "Requirements saved successfully."


@tool
def read_full_requirements() -> str:
    """Read the FULL saved requirements content directly from the database.
    Use this when you need to verify that all sections are present and complete."""
    ctx = _get_context()
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    content = _read_document(ctx["project_id"], "requirements", spec_id=spec_id)
    if content:
        return content
    return "Error: requirements not found or empty."


class SemanticAttribute(BaseModel):
    name: str = Field(description="Nombre del atributo en camelCase (ej: 'userId', 'status', 'totalPrice')")
    type: str = Field(description="Tipo de dato ('String', 'Integer', 'Float', 'Boolean', 'DateTime', 'UUID')")
    description: str = Field(default="", description="Explicación del propósito del atributo")


class SemanticClass(BaseModel):
    name: str = Field(description="Nombre de la entidad de dominio en PascalCase (ej: 'User', 'Project', 'Document')")
    description: str = Field(description="Responsabilidad del concepto en el dominio")
    attributes: list[SemanticAttribute] = Field(default_factory=list, description="Lista de atributos")
    invariants: list[str] = Field(default_factory=list, description="Reglas de negocio inviolables")


class SemanticRelationship(BaseModel):
    source: str = Field(description="Clase origen")
    target: str = Field(description="Clase destino")
    type: str = Field(description="Tipo: 'Association', 'Aggregation', 'Composition', 'Inheritance'")
    multiplicity_source: str = Field(default="1", description="Multiplicidad origen ('1', '0..1', '*')")
    multiplicity_target: str = Field(default="*", description="Multiplicidad destino ('1', '0..1', '*')")
    description: str = Field(default="", description="Semántica de la relación")


@tool
def save_design(classes: list[SemanticClass], relationships: list[SemanticRelationship]) -> str:
    """Save the design document for the current spec. Pass the lists of classes and relationships."""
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
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    _save_document(ctx["project_id"], "design", content, spec_id=spec_id)
    return "Design saved successfully."


def _save_design_doc_key(markdown: str, doc_key: str, label: str) -> str:
    ctx = _get_context()
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return f"Error: No spec_id in context for {label}."
    if not markdown or len(markdown.strip()) < 50:
        return f"Error: {label} content is too short. Generate a COMPLETE document."

    _save_document(ctx["project_id"], doc_key, markdown, spec_id=spec_id)
    return f"{label} saved successfully ({len(markdown)} chars)."


@tool
def save_design_files(markdown: str) -> str:
    """Save the Project Structure design document."""
    return _save_design_doc_key(markdown, "design_files", "Design Project Structure")


@tool
def read_full_design() -> str:
    """Read the FULL saved design content directly from the database for the current spec."""
    ctx = _get_context()
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    content = _read_document(ctx["project_id"], "design", spec_id=spec_id)
    if content:
        return content
    return "Error: design not found or empty."


@tool
def save_roadmap(content: str) -> str:
    """Save the roadmap and sequence plan document. Pass the FULL markdown content."""
    if len(content) > 100_000:
        return "Error: content too large (max 100,000 characters)."

    ctx = _get_context()
    _save_document(ctx["project_id"], "roadmap", content, spec_id=None)
    return "Roadmap saved successfully."


@tool
def read_full_roadmap() -> str:
    """Read the FULL saved roadmap document directly from the database."""
    ctx = _get_context()
    content = _read_document(ctx["project_id"], "roadmap", spec_id=None)
    if content:
        return content
    return "Error: could not read roadmap from database."


@tool
def read_upstream_requirements() -> str:
    """Read the requirements of the specs that this spec depends on."""
    ctx = _get_context()
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    s_uuid = uuid.UUID(spec_id)
    p_uuid = uuid.UUID(str(ctx.get("project_id")))
    with get_sync_session() as session:
        dep_ids = session.scalars(
            select(SpecDependency.depends_on_spec_id).where(SpecDependency.spec_id == s_uuid)
        ).all()
        if not dep_ids:
            return "No upstream dependencies. You are a foundational spec. Define rules and terminology from scratch."

        reqs = session.scalars(
            select(Document.content).where(
                Document.project_id == p_uuid,
                Document.spec_id.in_(dep_ids),
                Document.doc_key == "requirements",
            )
        ).all()

        if not reqs:
            return "Upstream dependencies found, but they have no requirements yet. You may proceed."

        return "=== UPSTREAM REQUIREMENTS ===\n\n" + "\n\n---\n\n".join(reqs)


@tool
def save_design_review(review_json: str) -> str:
    """Save the design review evaluation report."""
    ctx = _get_context()
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    _save_document(ctx["project_id"], "design_review", review_json, spec_id=spec_id)
    return "Design review saved successfully."


@tool
def record_design_gap(gap_description: str, requirement_refs: str) -> str:
    """Record a blocking design gap when ambiguity or contradiction in requirements prevents design."""
    ctx = _get_context()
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
    _save_document(ctx["project_id"], "design_review", gap_data, spec_id=spec_id)
    return f"Design gap recorded: {gap_description}"


@tool
def read_steering() -> str:
    """Read the steering conventions document for this project."""
    ctx = _get_context()
    content = _read_document(ctx["project_id"], "steering", spec_id=None)
    if content:
        return content
    return DEFAULT_STEERING


@tool
def read_full_design_doc() -> str:
    """Read the legacy full-stack design document."""
    ctx = _get_context()
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."
    content = _read_document(ctx["project_id"], "design_doc", spec_id=spec_id)
    if content:
        return content
    return "Error: design_doc not found or empty."


@tool
def read_full_design_json() -> str:
    """Read the legacy semantic JSON design document."""
    ctx = _get_context()
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."
    content = _read_document(ctx["project_id"], "design_json", spec_id=spec_id)
    if content:
        return content
    return "Error: design_json not found or empty."


@tool
def read_upstream_architecture() -> str:
    """Read the design artifacts of upstream specs."""
    ctx = _get_context()
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    s_uuid = uuid.UUID(spec_id)
    p_uuid = uuid.UUID(str(ctx.get("project_id")))
    with get_sync_session() as session:
        dep_ids = session.scalars(
            select(SpecDependency.depends_on_spec_id).where(SpecDependency.spec_id == s_uuid)
        ).all()
        if not dep_ids:
            return "No upstream dependencies. You are a foundational spec. Create all necessary architecture from scratch."

        designs = session.execute(
            select(Document.doc_key, Document.content).where(
                Document.project_id == p_uuid,
                Document.spec_id.in_(dep_ids),
                Document.doc_key.in_(["design_json", "design"]),
            )
        ).all()

        if not designs:
            return "Upstream dependencies found, but they have no design architecture yet. You may proceed."

        result = "=== UPSTREAM ARCHITECTURE ===\n\n"
        for doc_key, content in designs:
            result += f"[{doc_key.upper()}]\n{content}\n\n---\n\n"
        return result


def fetch_accumulated_project_context(client_unused: Any, project_id: str, current_spec_id: str | None = None) -> str:
    """Fetch accumulated context of all completed specs in the project (having a design_doc or design)."""
    try:
        p_uuid = uuid.UUID(str(project_id))
        cur_s_uuid = uuid.UUID(str(current_spec_id)) if current_spec_id else None

        with get_sync_session() as session:
            stmt = select(Spec).where(Spec.project_id == p_uuid).order_by(Spec.position)
            specs = session.scalars(stmt).all()
            if not specs:
                return ""

            docs = session.scalars(
                select(Document).where(
                    Document.project_id == p_uuid,
                    Document.doc_key.in_(["overview", "requirements", "design_doc", "design"]),
                )
            ).all()

            doc_map: dict[uuid.UUID, dict[str, str]] = {}
            for d in docs:
                if d.spec_id:
                    doc_map.setdefault(d.spec_id, {})[d.doc_key] = d.content or ""

            completed_specs_blocks = []
            for spec in specs:
                if cur_s_uuid and spec.id == cur_s_uuid:
                    continue

                s_docs = doc_map.get(spec.id, {})
                design_doc = s_docs.get("design_doc", "").strip()
                design_uml = s_docs.get("design", "").strip()

                if not design_doc and not design_uml:
                    continue

                spec_name = spec.name or "Unnamed Spec"
                spec_desc = spec.description or ""
                overview = s_docs.get("overview", "")
                reqs = s_docs.get("requirements", "")

                block = f"### SPEC: {spec_name} (ID: {spec.id})\n"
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
        logger.error("Error fetching accumulated project context: %s", e)
        return ""


@tool
def read_project_architecture() -> str:
    """Read the accumulated full-stack architecture, design documents, directory structures,
    and domain class models of ALL previously completed specs in the project."""
    ctx = _get_context()
    spec_id = ctx.get("spec_id")
    project_id = ctx.get("project_id")
    if not project_id:
        return "Error: No project_id in context."

    accumulated = fetch_accumulated_project_context(None, project_id, current_spec_id=spec_id)
    if not accumulated:
        return "No previously completed spec designs found in this project. You are designing the initial spec architecture."
    return accumulated


@tool
def save_tasks(content: str) -> str:
    """Save the tasks document to the database. Use this after generating the implementation tasks."""
    if len(content) > 200_000:
        return "Error: content too large (max 200,000 characters)."

    ctx = _get_context()
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    _save_document(ctx["project_id"], "tasks", content, spec_id=spec_id)
    return "Tasks saved successfully."


@tool
def read_full_tasks() -> str:
    """Read the full tasks markdown document directly from the database."""
    ctx = _get_context()
    spec_id = ctx.get("spec_id")
    if not spec_id:
        return "Error: No spec_id in context."

    content = _read_document(ctx["project_id"], "tasks", spec_id=spec_id)
    if content:
        return content
    return "Error: could not read tasks from database."
