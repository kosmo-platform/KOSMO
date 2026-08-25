"""
Context builder for Quality Gates (Clarify, Checklist, Analyze).
Extracts and formats relevant upstream and target documents from Supabase.
"""

from app.db.supabase import get_supabase_user_client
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

    @property
    def spec_name(self) -> str:
        return self.spec_info.get("name", "Módulo")

    @property
    def target_doc_label(self) -> str:
        base_label = DOC_LABELS.get(self.doc_key, self.doc_key.capitalize())
        if self.spec_id and self.spec_name:
            return f"{base_label} — {self.spec_name}"
        return base_label

    @property
    def target_doc_content(self) -> str:
        if self.doc_key in ("brief", "discovery"):
            return self.discovery
        if self.doc_key == "roadmap":
            return self.roadmap
        if self.doc_key == "specs":
            if self.specs_catalog:
                lines = ["# Especificaciones del Producto\n\n## Módulos Identificados\n"]
                for idx, s in enumerate(self.specs_catalog, start=1):
                    deps_raw = s.get("dependencies", "Ninguna")
                    deps_str = ", ".join(deps_raw) if isinstance(deps_raw, list) else str(deps_raw or "Ninguna")
                    lines.append(f"### {idx}. {s.get('name', '')}\n- **Descripción:** {s.get('description', '')}\n- **Dependencias:** {deps_str}\n")
                return "\n".join(lines)
            return ""
        if self.doc_key == "overview":
            return self.overview
        if self.doc_key == "requirements":
            return self.requirements
        if self.doc_key == "design":
            res = self.design
            if self.design_files:
                res += f"\n\n### Estructura de Directorios Propuesta:\n```\n{self.design_files}\n```"
            return res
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
            for s in self.specs_catalog:
                spec_summary.append(f"- **{s.get('name', '')}**: {s.get('description', '')}")
            upstream_parts.append(f"### Catálogo Global de Módulos (Specs):\n" + "\n".join(spec_summary))

        if self.spec_info and self.spec_id:
            upstream_parts.append(
                f"### Ficha del Módulo Evaluado:\n"
                f"- **Nombre:** {self.spec_info.get('name', '')}\n"
                f"- **Descripción:** {self.spec_info.get('description', '')}\n"
                f"- **Dependencias:** {self.spec_info.get('dependencies', 'Ninguna')}"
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
    access_token: str,
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
) -> QualityGatesContext:
    """Fetches all needed documents from Supabase and returns a structured QualityGatesContext."""
    client = get_supabase_user_client(access_token)

    # 1. Project info
    project_name = "Proyecto"
    project_description = ""
    try:
        p_res = client.table("projects").select("name,description").eq("id", project_id).limit(1).execute()
        if p_res and p_res.data and len(p_res.data) > 0:
            project_name = p_res.data[0].get("name", "Proyecto")
            project_description = p_res.data[0].get("description", "")
    except Exception:
        pass

    # 2. Steering (Constitution)
    steering_content = ""
    try:
        st_res = client.table("documents").select("content").eq("project_id", project_id).is_("spec_id", "null").eq("doc_key", "steering").execute()
        if st_res and st_res.data and st_res.data[0].get("content"):
            steering_content = st_res.data[0].get("content")
    except Exception:
        pass

    # 3. Discovery / Brief
    discovery_content = ""
    try:
        br_res = client.table("documents").select("content").eq("project_id", project_id).is_("spec_id", "null").eq("doc_key", "brief").execute()
        if br_res and br_res.data and br_res.data[0].get("content"):
            discovery_content = br_res.data[0].get("content")
    except Exception:
        pass

    # 4. Roadmap
    roadmap_content = ""
    try:
        rd_res = client.table("documents").select("content").eq("project_id", project_id).is_("spec_id", "null").eq("doc_key", "roadmap").execute()
        if rd_res and rd_res.data and rd_res.data[0].get("content"):
            roadmap_content = rd_res.data[0].get("content")
    except Exception:
        pass

    # 5. Specs catalog
    specs_catalog = []
    try:
        sp_res = client.table("specs").select("id,name,description,dependencies,position").eq("project_id", project_id).order("position").execute()
        if sp_res and sp_res.data:
            specs_catalog = sp_res.data
    except Exception:
        pass

    # 6. Spec info if spec_id
    spec_info = {}
    if spec_id:
        try:
            si_res = client.table("specs").select("id,name,description,dependencies").eq("id", spec_id).limit(1).execute()
            if si_res and si_res.data and len(si_res.data) > 0:
                spec_info = si_res.data[0]
        except Exception:
            pass

    # 7. Subphase docs if spec_id
    overview_content = ""
    requirements_content = ""
    design_content = ""
    design_files_content = ""
    tasks_content = ""

    if spec_id:
        try:
            sub_res = client.table("documents").select("doc_key,content").eq("project_id", project_id).eq("spec_id", spec_id).execute()
            if sub_res and sub_res.data:
                for row in sub_res.data:
                    k = row.get("doc_key")
                    c = row.get("content", "")
                    if k == "overview":
                        overview_content = c
                    elif k == "requirements":
                        requirements_content = c
                    elif k == "design":
                        design_content = c
                    elif k == "design_files":
                        design_files_content = c
                    elif k == "tasks":
                        tasks_content = c
        except Exception:
            pass

    return QualityGatesContext(
        project_id=project_id,
        doc_key=doc_key,
        spec_id=spec_id,
        project_name=project_name,
        project_description=project_description,
        steering=steering_content or DEFAULT_STEERING,
        discovery=discovery_content,
        roadmap=roadmap_content,
        specs_catalog=specs_catalog,
        spec_info=spec_info,
        overview=overview_content,
        requirements=requirements_content,
        design=design_content,
        design_files=design_files_content,
        tasks=tasks_content,
    )
