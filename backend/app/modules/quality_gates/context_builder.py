"""
Context builder for Quality Gates (Clarify, Checklist, Analyze).
Extracts and formats relevant upstream and target documents from PostgreSQL.
"""

from typing import Any

from app.core.external_services import is_empty_dependency_label
from app.modules.agents.tools import DEFAULT_STEERING

DOC_LABELS = {
    "brief": "Discovery Brief (Noción del Proyecto)",
    "discovery": "Discovery Brief (Noción del Proyecto)",
    "roadmap": "Roadmap Maestro y Arquitectura",
    "specs": "Especificaciones Globales de Módulos",
    "overview": "Overview del Módulo",
    "requirements": "Requerimientos Funcionales y No Funcionales",
    "design": "Diseño de Arquitectura y Modelo de Dominio (UML)",
    "tasks": "Plan de Tareas de Implementación",
    "code": "Código Fuente Generado",
}


class QualityGatesContext:
    def __init__(
        self,
        project_id: str,
        doc_key: str,
        spec_id: str | None = None,
        project_name: str = "Proyecto",
        project_description: str = "",
        steering: str = "",
        discovery: str = "",
        roadmap: str = "",
        specs_catalog: list[dict] | None = None,
        spec_info: dict | None = None,
        overview: str = "",
        requirements: str = "",
        design: str = "",
        design_files: str = "",
        tasks: str = "",
        content_language: str = "es",
    ):
        self.project_id = project_id
        self.doc_key = "brief" if doc_key == "discovery" else doc_key
        self.spec_id = spec_id
        self.project_name = project_name
        self.project_description = project_description
        self.steering = steering or DEFAULT_STEERING
        self.discovery = discovery
        self.roadmap = roadmap
        self.specs_catalog = specs_catalog or []
        self.spec_info = spec_info or {}
        self.overview = overview
        self.requirements = requirements
        self.design = design
        self.design_files = design_files
        self.tasks = tasks
        self.content_language = content_language

    @property
    def spec_name(self) -> str:
        return self.spec_info.get("name", "Módulo")

    @property
    def target_doc_label(self) -> str:
        base_label = DOC_LABELS.get(self.doc_key, self.doc_key.capitalize())
        if self.spec_id and self.spec_name:
            return f"{base_label} — {self.spec_name}"
        return base_label

    def _format_dependencies(self, raw_deps: Any) -> str:
        """Resolves spec UUIDs in dependencies against specs_catalog into readable module names."""
        if not raw_deps:
            return "Ninguna"

        id_to_name = {
            str(spec_entry["id"]): str(spec_entry["name"])
            for spec_entry in self.specs_catalog
            if spec_entry.get("id") and spec_entry.get("name")
        }

        if isinstance(raw_deps, list):
            items = [str(item).strip() for item in raw_deps if str(item).strip()]
        else:
            text = str(raw_deps).strip()
            if is_empty_dependency_label(text):
                return "Ninguna"
            items = [part.strip() for part in text.split(",") if part.strip()]

        if not items:
            return "Ninguna"

        resolved = list(dict.fromkeys(id_to_name.get(item, item) for item in items))
        return ", ".join(resolved)

    @property
    def target_doc_content(self) -> str:
        if self.doc_key in ("brief", "discovery"):
            return self.discovery
        if self.doc_key == "roadmap":
            return self.roadmap
        if self.doc_key == "specs":
            if self.specs_catalog:
                lines = ["# Especificaciones del Producto\n\n## Módulos Identificados\n"]
                for idx, spec_entry in enumerate(self.specs_catalog, start=1):
                    deps_str = self._format_dependencies(spec_entry.get("dependencies"))
                    lines.append(
                        f"### {idx}. {spec_entry.get('name', '')}\n"
                        f"- **Descripción:** {spec_entry.get('description', '')}\n"
                        f"- **Dependencias:** {deps_str}\n"
                    )
                return "\n".join(lines)
            return ""
        if self.doc_key == "overview":
            return self.overview
        if self.doc_key == "requirements":
            return self.requirements
        if self.doc_key == "design":
            formatted_design = self.design
            if self.design_files:
                formatted_design += f"\n\n### Estructura de Directorios Propuesta:\n```\n{self.design_files}\n```"
            return formatted_design
        if self.doc_key == "tasks":
            return self.tasks
        return ""

    def to_formatted_context(self, skill_type: str = "checklist") -> str:
        """
        Builds a comprehensive markdown context block for LLM prompts
        based on the target doc_key and the specific quality gate skill.
        """
        sections = []

        # 1. Project & Constitution (Steering)
        # En Clarify sobre Discovery (brief), omitimos el Steering técnico para enfocar las
        # aclaraciones en negocio, usuarios, capacidades y alcance del producto.
        omit_steering = skill_type == "clarify" and self.doc_key in ("brief", "discovery")
        if omit_steering:
            sections.append(
                f"## 1. INFORMACIÓN DEL PROYECTO\n"
                f"- **Proyecto:** {self.project_name}\n"
                f"- **Descripción:** {self.project_description}\n"
                f"- **Fase Evaluada:** {self.target_doc_label}"
            )
        else:
            sections.append(
                f"## 1. INFORMACIÓN DEL PROYECTO Y CONSTITUCIÓN TÉCNICA (STEERING)\n"
                f"- **Proyecto:** {self.project_name}\n"
                f"- **Descripción:** {self.project_description}\n"
                f"- **Fase Evaluada:** {self.target_doc_label}\n\n"
                f"### Principios y Reglas Globales (Constitution):\n"
                f"```markdown\n{self.steering}\n```"
            )

        # 2. Upstream Artifacts
        upstream_parts = []
        if self.discovery and self.doc_key not in ("brief", "discovery"):
            upstream_parts.append(f"### Discovery Brief:\n```markdown\n{self.discovery}\n```")

        if self.roadmap and self.doc_key not in ("brief", "discovery", "roadmap"):
            upstream_parts.append(f"### Roadmap Maestro:\n```markdown\n{self.roadmap}\n```")

        if self.specs_catalog and self.doc_key in ("overview", "requirements", "design", "tasks"):
            spec_summary = []
            for spec_entry in self.specs_catalog:
                deps_str = self._format_dependencies(spec_entry.get("dependencies"))
                deps_suffix = f" (Dependencias: {deps_str})" if deps_str != "Ninguna" else ""
                spec_summary.append(
                    f"- **{spec_entry.get('name', '')}**: {spec_entry.get('description', '')}{deps_suffix}"
                )
            upstream_parts.append("### Catálogo Global de Módulos (Specs):\n" + "\n".join(spec_summary))

        if self.spec_info and self.spec_id:
            upstream_parts.append(
                f"### Ficha del Módulo Evaluado:\n"
                f"- **Nombre:** {self.spec_info.get('name', '')}\n"
                f"- **Descripción:** {self.spec_info.get('description', '')}\n"
                f"- **Dependencias:** {self._format_dependencies(self.spec_info.get('dependencies'))}"
            )

        if self.overview and self.doc_key in ("requirements", "design", "tasks"):
            upstream_parts.append(f"### Overview del Módulo:\n```markdown\n{self.overview}\n```")

        if self.requirements and self.doc_key in ("design", "tasks"):
            upstream_parts.append(f"### Requerimientos del Módulo:\n```markdown\n{self.requirements}\n```")

        if self.design and self.doc_key == "tasks":
            upstream_parts.append(f"### Diseño de Arquitectura y Clases:\n```markdown\n{self.design}\n```")

        if upstream_parts:
            sections.append("## 2. ARTEFACTOS AGUAS ARRIBA (FUENTES DE VERDAD DE SOLO LECTURA)\n" + "\n\n".join(upstream_parts))

        # 3. Target Document Content
        target_content = self.target_doc_content
        sections.append(
            f"## 3. DOCUMENTO ACTUAL DE LA FASE ({self.target_doc_label})\n"
            f"```markdown\n{target_content or '(Documento vacío o no generado aún)'}\n```"
        )

        return "\n\n".join(sections)


def build_quality_gates_context(
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
) -> QualityGatesContext:
    """Fetches all needed documents using SQLAlchemy and returns a structured QualityGatesContext."""
    import uuid

    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from app.db.session import get_sync_session
    from app.modules.projects.models import Document, Project, Spec

    project_uuid = uuid.UUID(project_id)
    spec_uuid = uuid.UUID(spec_id) if spec_id else None

    with get_sync_session() as session:
        project = session.get(Project, project_uuid)
        project_name = project.name if project else "Proyecto"
        project_description = project.description or "" if project else ""

        # Fetch all documents for this project
        docs = session.scalars(
            select(Document).where(Document.project_id == project_uuid)
        ).all()

        root_docs = {doc.doc_key: doc.content for doc in docs if doc.spec_id is None}
        spec_docs = {doc.doc_key: doc.content for doc in docs if spec_uuid and doc.spec_id == spec_uuid}

        steering_content = root_docs.get("steering", "")
        discovery_content = root_docs.get("brief", "")
        roadmap_content = root_docs.get("roadmap", "")

        specs = session.scalars(
            select(Spec)
            .where(Spec.project_id == project_uuid)
            .options(selectinload(Spec.dependencies))
            .order_by(Spec.position)
        ).all()

        specs_catalog = [
            {
                "id": str(spec.id),
                "name": spec.name,
                "description": spec.description,
                "position": spec.position,
                "dependencies": [str(dep.id) for dep in spec.dependencies],
            }
            for spec in specs
        ]

        spec_info = {}
        if spec_uuid:
            current_spec = next((spec for spec in specs if spec.id == spec_uuid), None)
            if current_spec:
                spec_info = {
                    "id": str(current_spec.id),
                    "name": current_spec.name,
                    "description": current_spec.description,
                    "dependencies": [str(dep.id) for dep in current_spec.dependencies],
                }

        return QualityGatesContext(
            project_id=project_id,
            doc_key=doc_key,
            spec_id=spec_id,
            project_name=project_name,
            project_description=project_description,
            content_language=project.content_language if project else "es",
            steering=steering_content or DEFAULT_STEERING,
            discovery=discovery_content,
            roadmap=roadmap_content,
            specs_catalog=specs_catalog,
            spec_info=spec_info,
            overview=spec_docs.get("overview", ""),
            requirements=spec_docs.get("requirements", ""),
            design=spec_docs.get("design", ""),
            design_files=spec_docs.get("design_files", ""),
            tasks=spec_docs.get("tasks", ""),
        )
