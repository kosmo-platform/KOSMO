"""Database tools for the KOSMO agents.

These tools are called by the LLM agent via LangChain tool calling.
User identity (user_id, project_id, access_token) is injected via
LangGraph's config.configurable, not passed by the agent itself.
"""

import json
import difflib

from langgraph.config import get_config
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from app.db.supabase import get_supabase_user_client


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


@tool
def save_brief(content: str) -> str:
    """Save the product discovery document (brief). Pass the FULL markdown content
    including all sections. This creates or updates the brief for the current project."""
    if len(content) > 100_000:
        return "Error: content too large (max 100,000 characters)."

    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])

    client.table("documents").upsert(
        {
            "project_id": ctx["project_id"],
            "spec_id": None,
            "doc_key": "brief",
            "content": content,
            "generated": True,
        },
        on_conflict="project_id,spec_id,doc_key",
    ).execute()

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
            return result.data[0].get("content", "")
    except Exception:
        pass
    return "Error: could not read brief from database."


@tool
def save_roadmap(content: str) -> str:
    """Save the roadmap document. Pass the FULL markdown content
    including all sections. This creates or updates the roadmap for the current project."""
    if len(content) > 100_000:
        return "Error: content too large (max 100,000 characters)."

    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])

    client.table("documents").upsert(
        {
            "project_id": ctx["project_id"],
            "spec_id": None,
            "doc_key": "roadmap",
            "content": content,
            "generated": True,
        },
        on_conflict="project_id,spec_id,doc_key",
    ).execute()

    return "Roadmap saved successfully."


@tool
def read_full_roadmap() -> str:
    """Read the FULL saved roadmap content directly from the database.
    Use this when you need to verify that all sections are present and complete."""
    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])

    try:
        result = (
            client.table("documents")
            .select("content")
            .eq("project_id", ctx["project_id"])
            .is_("spec_id", "null")
            .eq("doc_key", "roadmap")
            .execute()
        )
        if result and result.data and len(result.data) > 0:
            return result.data[0].get("content", "")
    except Exception:
        pass
    return "Error: could not read roadmap from database."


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
        return "Error: invalid JSON. Expected [{\"name\": \"...\", \"description\": \"...\"}]"

    if not isinstance(specs, list):
        return "Error: expected a JSON array"

    client.table("specs").delete().eq("project_id", ctx["project_id"]).execute()

    # Pass 1: Insert all specs
    created_map = {}
    created_list = []
    for i, spec in enumerate(specs):
        if not isinstance(spec, dict) or "name" not in spec:
            continue
        result = (
            client.table("specs")
            .insert({
                "project_id": ctx["project_id"],
                "name": spec["name"],
                "description": spec.get("description", ""),
                "position": i,
            })
            .execute()
        )
        if result and result.data:
            spec_id = result.data[0]["id"]
            created_map[spec["name"]] = spec_id
            created_list.append({"id": spec_id, "name": spec["name"]})

    # Pass 2: Update dependencies
    for spec in specs:
        if not isinstance(spec, dict) or "name" not in spec:
            continue
        deps = spec.get("dependencies", [])
        if not isinstance(deps, list) or not deps:
            continue
            
        spec_id = created_map.get(spec["name"])
        if not spec_id:
            continue
            
        dep_ids = []
        for dep_name in deps:
            # Fuzzy matching to prevent missing dependencies due to LLM typos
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
            lines.append(
                f"## {s['name']} (position {s['position']})\n{s.get('description', '')}"
            )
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
        res = client.table("documents").select("content").eq("project_id", ctx["project_id"]).eq("spec_id", spec_id).eq("doc_key", "overview").maybe_single().execute()
        if res and res.data and res.data.get("content"):
            return res.data["content"]
        return "Error: Overview document not found or empty."
    except Exception as e:
        return f"Error reading overview: {str(e)}"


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
    type: str = Field(..., description="Tipo de relación (ej. ClassInheritance, ClassAggregation, ClassComposition, ClassDependency, ClassUnidirectional, ClassBidirectional)")

class SemanticClass(BaseModel):
    name: str = Field(..., description="Nombre de la clase")
    stereotype: str = Field("", description="Estereotipo (ej. Enumeration, Interface, Abstract)")
    attributes: list[str] = Field(default_factory=list, description="Lista de atributos (ej. '+ id: String')")
    methods: list[str] = Field(default_factory=list, description="Lista de métodos (ej. '+ operacion(): Void')")

@tool
def save_design(classes: list[SemanticClass], relationships: list[SemanticRelationship]) -> str:
    """Save the design document for the current spec. Pass the lists of classes and relationships."""
    
    content = json.dumps({
        "classes": [c.model_dump() if hasattr(c, "model_dump") else c.dict() for c in classes],
        "relationships": [r.model_dump() if hasattr(r, "model_dump") else r.dict() for r in relationships]
    })
    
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


@tool
def read_full_design() -> str:
    """Read the FULL saved design JSON directly from the database.
    Use this when you need to verify the generated classes and relationships."""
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
            .eq("doc_key", "design")
            .execute()
        )
        if result and result.data and len(result.data) > 0:
            return result.data[0].get("content", "")
    except Exception:
        pass
    return "Error: could not read design from database."


@tool
def save_roadmap(content: str) -> str:
    """Save the roadmap to the database. Use this after generating the global project roadmap."""
    if len(content) > 100_000:
        return "Error: content too large (max 100,000 characters)."

    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])

    client.table("documents").upsert(
        {
            "project_id": ctx["project_id"],
            "spec_id": None,
            "doc_key": "roadmap",
            "content": content,
            "generated": True,
        },
        on_conflict="project_id,spec_id,doc_key",
    ).execute()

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
        
    reqs = client.table("documents").select("spec_id, content").in_("spec_id", deps).eq("doc_key", "requirements").execute()
    if not reqs or not reqs.data:
        return "Upstream dependencies found, but they have no requirements yet. You may proceed."
        
    result = "=== UPSTREAM REQUIREMENTS ===\n\n"
    for r in reqs.data:
        result += f"{r['content']}\n\n---\n\n"
    return result


@tool
def read_upstream_architecture() -> str:
    """Read the design (UML JSON) of the specs that this spec depends on.
    Use this to know what classes already exist so you can extend them instead of recreating them."""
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
        return "No upstream dependencies. You are a foundational spec. Create all necessary classes from scratch."
        
    designs = client.table("documents").select("spec_id, content").in_("spec_id", deps).eq("doc_key", "design").execute()
    if not designs or not designs.data:
        return "Upstream dependencies found, but they have no design architecture yet. You may proceed."
        
    result = "=== UPSTREAM ARCHITECTURE (JSON UML) ===\n\n"
    for d in designs.data:
        result += f"{d['content']}\n\n"
    return result


@tool
def save_tasks(content: str) -> str:
    """Save the tasks document to the database. Use this after generating the implementation tasks."""
    if len(content) > 200_000:
        return "Error: content too large (max 200,000 characters)."

    ctx = _get_context()
    client = get_supabase_user_client(ctx["access_token"])
    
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

    return "Tasks saved successfully."


@tool
def read_full_tasks() -> str:
    """Read the full tasks markdown document directly from the database.
    Use this when you need to review the existing tasks before modifying them."""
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
            .eq("doc_key", "tasks")
            .execute()
        )
        if result and result.data and len(result.data) > 0:
            return result.data[0].get("content", "")
    except Exception:
        pass
    return "Error: could not read tasks from database."
