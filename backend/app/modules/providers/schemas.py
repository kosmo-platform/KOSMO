from pydantic import BaseModel, ConfigDict, Field


class ModelDetailsSchema(BaseModel):
    """Metadatos y tarifas USD por millón de tokens para un modelo descubierto."""

    model_config = ConfigDict(extra="allow")

    is_reasoning: bool = False
    display_name: str = ""
    opencode_supported: bool = False
    code_limited: bool = False
    input_price: float | None = None
    output_price: float | None = None
    cached_input_price: float | None = None
    cache_write_price: float | None = None
    reasoning_price: float | None = None
    pricing_source: str | None = None
    verified_at: str | None = None
    source_url: str | None = None
    alias_for: str | None = None
    off_peak_input_price: float | None = None
    off_peak_output_price: float | None = None
    long_context_threshold: int | None = None
    long_input_price: float | None = None
    long_output_price: float | None = None


class ProviderCatalogEntrySchema(BaseModel):
    """Entrada canónica de un proveedor en el catálogo público de KOSMO."""

    model_config = ConfigDict(extra="allow")

    label: str
    models: list[str] = Field(default_factory=list)
    default_model: str = ""
    small_model: str = ""
    key_url: str = ""
    billing_url: str = ""
    key_prefix: str = ""
    is_llm: bool = True
    opencode_models: list[str] = Field(default_factory=list)
    opencode_default_model: str = ""
    model_details: dict[str, ModelDetailsSchema] = Field(default_factory=dict)
