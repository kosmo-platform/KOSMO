from fastapi import APIRouter

from app.core.provider_catalog import catalog_public
from app.modules.providers.schemas import ProviderCatalogEntrySchema

router = APIRouter(prefix="/providers", tags=["providers"])


@router.get("/catalog", response_model=dict[str, ProviderCatalogEntrySchema])
def get_providers_catalog() -> dict[str, dict]:
    """Devuelve el catálogo público de proveedores y modelos como fuente única de verdad."""
    return catalog_public()
