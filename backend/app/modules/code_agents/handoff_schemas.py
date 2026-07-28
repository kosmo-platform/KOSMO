from pydantic import BaseModel, Field, model_validator


class EndpointInfo(BaseModel):
    """Matches design_json.api.endpoints[] structure."""
    id: str = Field(description="Endpoint identifier, e.g. 'op_login'")
    method: str = Field(description="HTTP method: GET, POST, PUT, PATCH, DELETE")
    path: str = Field(description="Route path relative to spec prefix, e.g. /usuarios")
    authorization: str = Field(default="", description="Auth requirement")
    request: dict | None = Field(
        default=None, description="Request body schema: {name, fields: [{name, type, optional}]}"
    )
    response: dict | None = Field(
        default=None, description="Response body schema: {name, fields: [{name, type, optional}]}"
    )
    errors: list[dict] = Field(
        default_factory=list, description="Error definitions: [{code, http_status, meaning}]"
    )
    query_params: list[str] = Field(
        default_factory=list, description="Query parameter names"
    )
    path_params: list[str] = Field(
        default_factory=list, description="Path parameter names extracted from path"
    )

    @model_validator(mode="after")
    def extract_path_params(self):
        import re
        if not self.path_params:
            self.path_params = re.findall(r"\{(\w+)\}", self.path)
        return self


class EntityInfo(BaseModel):
    name: str = Field(description="Entity name, e.g. Product, Category")
    fields: list[str] = Field(default_factory=list, description="Key field names")


class BackendHandoff(BaseModel):
    """Handoff from design_json → frontend agent. Built from design_json, NOT from regex."""
    base_url: str = Field(
        default="/api", description="Base API URL prefix"
    )
    prefix: str = Field(
        description="Spec folder prefix, e.g. /control_de_usuarios_y_roles"
    )
    spec_folder: str = Field(
        description="Python module folder name"
    )
    endpoints: list[EndpointInfo] = Field(description="All API endpoints from design")
    entity_types: list[str] = Field(
        default_factory=list, description="Entity type names (Response schemas)"
    )
    schemas_detail: dict[str, list[str]] = Field(
        default_factory=dict, description="Field names per schema class"
    )
    total_endpoints: int = Field(default=0)
    suggested_pages: list[dict] = Field(
        default_factory=list, description="Pages to create"
    )


class FrontendResult(BaseModel):
    files_created: list[str] = Field(
        default_factory=list, description="List of file paths created relative to /app/frontend/src/"
    )
    pages_count: int = Field(default=0, description="Number of page components created")
    components_count: int = Field(default=0, description="Number of reusable components created")
    build_passes: bool = Field(default=False, description="Whether the frontend compiles without errors")


class SpecManifest(BaseModel):
    """Tracking record for a generated spec (saved in .kosmo_manifest.json)."""
    spec_id: str
    spec_folder: str
    prefix: str
    endpoints: list[str] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list)
    pages: list[str] = Field(default_factory=list)
    api_functions: list[str] = Field(default_factory=list)
    generated_at: str = ""


class ProjectManifest(BaseModel):
    """Root manifest at /app/.kosmo_manifest.json."""
    project: str
    generated_at: str
    specs: list[SpecManifest] = Field(default_factory=list)
