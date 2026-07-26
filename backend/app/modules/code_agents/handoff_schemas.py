from pydantic import BaseModel, Field


class EndpointInfo(BaseModel):
    method: str = Field(description="HTTP method: GET, POST, PUT, DELETE")
    path: str = Field(description="Route path, e.g. /products")
    query_params: list[str] = Field(default_factory=list, description="Query parameter names")
    body_schema: str | None = Field(
        default=None, description="Request body schema name, e.g. ProductCreate"
    )
    response_type: str = Field(
        description="Response type, e.g. ProductResponse or ProductResponse[]"
    )


class EntityInfo(BaseModel):
    name: str = Field(description="Entity name, e.g. Product, Category")
    fields: list[str] = Field(default_factory=list, description="Key field names")


class BackendHandoff(BaseModel):
    base_url: str = Field(
        description="Full base URL prefix, e.g. /api/gestin_de_inventario_y_productos"
    )
    endpoints: list[EndpointInfo] = Field(description="All API endpoints created")
    entities: list[EntityInfo] = Field(description="Data entities with key fields")
    db_ready: bool = Field(description="Whether database is initialized and migrations applied")
    spec_folder: str = Field(
        description="Python module folder name, e.g. gestin_de_inventario_y_productos"
    )


class FrontendResult(BaseModel):
    files_created: list[str] = Field(
        description="List of file paths created relative to /app/frontend/src/"
    )
    pages_count: int = Field(description="Number of page components created")
    components_count: int = Field(description="Number of reusable components created")
    build_passes: bool = Field(description="Whether the frontend compiles without errors")
