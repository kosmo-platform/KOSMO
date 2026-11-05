import json
import logging
import re
import sys
import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import json_repair
from sqlalchemy import delete, select

from app.db.session import get_sync_session
from app.modules.agents.common.content_sanitizers import sanitize_brief_text
from app.modules.agents.tools import _read_document as _raw_read_document
from app.modules.agents.tools import _save_document as _raw_save_document
from app.modules.projects.models import Document, Project, Spec, SpecDependency


def _read_document(*args, **kwargs):
    svc = sys.modules.get("app.modules.agents.service")
    fn = getattr(svc, "_read_document", _raw_read_document) if svc else _raw_read_document
    return fn(*args, **kwargs)


def _save_document(*args, **kwargs):
    svc = sys.modules.get("app.modules.agents.service")
    fn = getattr(svc, "_save_document", _raw_save_document) if svc else _raw_save_document
    return fn(*args, **kwargs)


logger = logging.getLogger(__name__)


@dataclass
class ProjectMetadata:
    id: str | None = None
    name: str = "Nuevo Proyecto"
    description: str = ""
    tags: list[str] = field(default_factory=list)
    content_language: str = "es"

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)


@dataclass
class SpecMetadata:
    id: str | None = None
    name: str = "Módulo"
    description: str = ""
    dependencies: str = ""

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)


def read_project_info(access_token: str, project_id: str) -> ProjectMetadata:
    try:
        project_uuid = uuid.UUID(project_id)
        with get_sync_session() as session:
            project = session.get(Project, project_uuid)
            if project:
                return ProjectMetadata(
                    id=str(project.id),
                    name=project.name or "Nuevo Proyecto",
                    description=project.description or "",
                    tags=project.tags or [],
                    content_language=project.content_language,
                )
    except Exception as error:
        logger.error("[read_project_info] Error reading project %s: %s", project_id, error)
    return ProjectMetadata()


def read_phase_document(access_token: str, project_id: str, doc_key: str, spec_id: str | None = None) -> str | None:
    return _read_document(project_id, doc_key, spec_id)


def read_brief_document(access_token: str, project_id: str) -> str | None:
    content = _read_document(project_id, "brief", None)
    return sanitize_brief_text(content) if content else content


def read_roadmap_document(access_token: str, project_id: str) -> str | None:
    return _read_document(project_id, "roadmap", None)


def read_overview_document(access_token: str, project_id: str, spec_id: str | None) -> str | None:
    if not spec_id:
        return None
    return _read_document(project_id, "overview", spec_id)


def read_requirements_document(access_token: str, project_id: str, spec_id: str | None) -> str | None:
    if not spec_id:
        return None
    return _read_document(project_id, "requirements", spec_id)


def read_design_document(access_token: str, project_id: str, spec_id: str | None) -> str | None:
    if not spec_id:
        return None
    return _read_document(project_id, "design", spec_id)


def read_spec_info(access_token: str, project_id: str, spec_id: str | None) -> SpecMetadata:
    if not spec_id:
        return SpecMetadata()
    try:
        spec_uuid = uuid.UUID(spec_id)
        with get_sync_session() as session:
            spec = session.get(Spec, spec_uuid)
            if spec:
                dependency_ids = [d.id for d in (spec.dependencies or [])]
                dependency_names = []
                if dependency_ids:
                    query = select(Spec.name).where(Spec.id.in_(dependency_ids))
                    dependency_names = list(session.execute(query).scalars().all())
                return SpecMetadata(
                    id=str(spec.id),
                    name=spec.name or "Módulo",
                    description=spec.description or "",
                    dependencies=", ".join(dependency_names),
                )
    except Exception as error:
        logger.error("[read_spec_info] Error: %s", error)
    return SpecMetadata()


def read_specs_list(access_token: str, project_id: str) -> list[dict]:
    try:
        project_uuid = uuid.UUID(project_id)
        with get_sync_session() as session:
            query = select(Spec).where(Spec.project_id == project_uuid).order_by(Spec.position)
            specs = list(session.execute(query).scalars().all())
            id_name_map = {str(s.id): s.name for s in specs if s.name}
            result = []
            for spec in specs:
                dependencies = [str(d.id) for d in (spec.dependencies or [])]
                human_dependencies = [id_name_map.get(d, d) for d in dependencies]
                result.append({
                    "id": str(spec.id),
                    "name": spec.name,
                    "description": spec.description,
                    "position": spec.position,
                    "dependencies": human_dependencies,
                })
            return result
    except Exception as error:
        logger.error("[read_specs_list] Error reading specs: %s", error)
    return []


def read_upstream_requirements(project_id: str, spec_id: str | None) -> str:
    if not spec_id:
        return ""
    try:
        spec_uuid = uuid.UUID(str(spec_id))
        with get_sync_session() as session:
            dependency_ids = list(session.scalars(
                select(SpecDependency.depends_on_spec_id).where(SpecDependency.spec_id == spec_uuid)
            ).all())
            if not dependency_ids:
                return "Módulo fundacional (sin dependencias upstream)."
            requirements_list = list(session.scalars(
                select(Document.content).where(
                    Document.spec_id.in_(dependency_ids),
                    Document.doc_key == "requirements",
                )
            ).all())
            if not requirements_list:
                return "Módulos upstream encontrados, pero aún no tienen requisitos generados."
            return "\n\n---\n\n".join(r for r in requirements_list if r)
    except Exception as error:
        logger.warning("[read_upstream_requirements] Error: %s", error)
        return ""


def parse_specs_json(content_text: str) -> list[dict]:
    if not content_text:
        return []

    clean_text = str(content_text).strip()
    clean_text = re.sub(r"^```(?:json)?\s*", "", clean_text, flags=re.IGNORECASE)
    clean_text = re.sub(r"\s*```$", "", clean_text)
    clean_text = clean_text.strip()

    try:
        parsed = json_repair.loads(clean_text)
        if isinstance(parsed, list):
            return [item for item in parsed if isinstance(item, dict) and "name" in item]
        if isinstance(parsed, dict) and "specs" in parsed and isinstance(parsed["specs"], list):
            return [item for item in parsed["specs"] if isinstance(item, dict) and "name" in item]
    except Exception:
        pass

    try:
        parsed = json.loads(clean_text)
        if isinstance(parsed, list):
            return [item for item in parsed if isinstance(item, dict) and "name" in item]
        if isinstance(parsed, dict) and "specs" in parsed and isinstance(parsed["specs"], list):
            return [item for item in parsed["specs"] if isinstance(item, dict) and "name" in item]
    except Exception:
        pass

    bracket_match = re.search(r"\[[\s\S]*\]", clean_text)
    if bracket_match:
        try:
            parsed = json_repair.loads(bracket_match.group(0))
            if isinstance(parsed, list):
                return [item for item in parsed if isinstance(item, dict) and "name" in item]
        except Exception:
            pass

    return []


def sync_specs_to_db(project_id: str, specs_data: list[dict]) -> None:
    if not specs_data:
        return
    project_uuid = uuid.UUID(str(project_id))
    with get_sync_session() as session:
        query = select(Spec).where(Spec.project_id == project_uuid).order_by(Spec.position)
        project = session.get(Project, project_uuid)
        existing_specs = list(session.scalars(query).all())
        existing_by_name = {s.name.strip().lower(): s for s in existing_specs if s.name}
        existing_by_pos = {s.position: s for s in existing_specs}

        created_map: dict[str, uuid.UUID] = {}
        processed_ids: set[uuid.UUID] = set()

        for position_index, spec in enumerate(specs_data):
            if not isinstance(spec, dict) or "name" not in spec:
                continue
            spec_name = str(spec["name"]).strip()
            spec_description = str(spec.get("description", "")).strip()

            matched_spec = existing_by_name.get(spec_name.lower()) or existing_by_pos.get(position_index)
            if matched_spec:
                matched_spec.name = spec_name
                matched_spec.description = spec_description
                matched_spec.position = position_index
                matched_spec.updated_at = datetime.now(UTC)
                spec_record = matched_spec
            else:
                spec_record = Spec(
                    project_id=project_uuid,
                    name=spec_name,
                    description=spec_description,
                    position=position_index,
                )
                session.add(spec_record)
                session.flush()

            processed_ids.add(spec_record.id)
            if project:
                spec_record.remember_name(project.content_language)
            created_map[spec_name] = spec_record.id

        for old_spec in existing_specs:
            if old_spec.id not in processed_ids:
                session.delete(old_spec)
        session.flush()

        for spec in specs_data:
            if not isinstance(spec, dict) or "name" not in spec:
                continue
            dependencies = spec.get("dependencies", [])
            if not isinstance(dependencies, list) or not dependencies:
                continue

            current_spec_id = created_map.get(str(spec["name"]).strip())
            if not current_spec_id:
                continue

            session.execute(
                delete(SpecDependency).where(SpecDependency.spec_id == current_spec_id)
            )

            for dependency_name in dependencies:
                dependency_spec_id = created_map.get(str(dependency_name).strip())
                if dependency_spec_id and dependency_spec_id != current_spec_id:
                    session.add(
                        SpecDependency(spec_id=current_spec_id, depends_on_spec_id=dependency_spec_id)
                    )
        session.commit()


def save_phase_document(access_token: str, project_id: str, doc_key: str, content: str, spec_id: str | None = None) -> None:
    def write_worker():
        try:
            _save_document(project_id, doc_key, content, spec_id)
        except Exception as error:
            logger.error("[save_phase_document] Error saving %s: %s", doc_key, error)

    threading.Thread(target=write_worker, daemon=True).start()


_read_project_info_from_db = read_project_info
_read_brief_from_db = read_brief_document
_read_roadmap_from_db = read_roadmap_document
_read_overview_from_db = read_overview_document
_read_requirements_from_db = read_requirements_document
_read_design_from_db = read_design_document
_read_spec_info_from_db = read_spec_info
_read_specs_from_db = read_specs_list
_read_upstream_requirements_from_db = read_upstream_requirements
_sync_specs_to_db = sync_specs_to_db
_bg_save_document = save_phase_document


def _bg_save_brief(access_token: str, project_id: str, content: str) -> None:
    save_phase_document(access_token, project_id, "brief", content)


def _bg_save_roadmap(access_token: str, project_id: str, content: str) -> None:
    save_phase_document(access_token, project_id, "roadmap", content)

