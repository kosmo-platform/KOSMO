import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import app.db.models  # Register all ORM models in Base.metadata
from app.core.config import settings
from app.modules.agents.router import router as agents_router
from app.modules.api_keys.router import router as api_keys_router
from app.modules.auth.router import router as auth_router
from app.modules.projects.router import router as projects_router
from app.modules.projects.translation_router import router as translation_router


def _ensure_dns_resolvers() -> None:
    """Asegura resolución DNS confiable para proveedores de IA dentro del contenedor Docker."""
    try:
        with open("/etc/resolv.conf") as f:
            content = f.read()
        if "8.8.8.8" not in content:
            with open("/etc/resolv.conf", "a") as f:
                f.write("\nnameserver 8.8.8.8\nnameserver 1.1.1.1\n")
            try:
                import ctypes

                ctypes.CDLL(None).res_init()
            except Exception:
                pass
    except Exception:
        pass


def create_app() -> FastAPI:
    settings.validate_production_secrets()
    _ensure_dns_resolvers()
    app = FastAPI(title=settings.app_name)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        import uuid

        error_id = str(uuid.uuid4())[:8]
        logging.getLogger("uvicorn.error").exception(
            "Unhandled server exception [ref=%s] on %s %s: %s", error_id, request.method, request.url, exc
        )
        err_detail = (
            f"Internal Server Error (Ref: {error_id}): {exc}"
            if settings.app_env.lower() not in ("production", "prod")
            else f"Internal Server Error (Ref: {error_id})"
        )
        return JSONResponse(
            status_code=500,
            content={"detail": err_detail},
        )

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok", "service": settings.app_name}

    from app.core.provider_catalog import catalog_public

    @app.get(f"{settings.api_v1_prefix}/providers/catalog", tags=["providers"])
    def providers_catalog() -> dict:
        """Public provider/model catalog — single source of truth for the frontend."""
        return catalog_public()

    app.include_router(auth_router, prefix=settings.api_v1_prefix)
    app.include_router(projects_router, prefix=settings.api_v1_prefix)
    app.include_router(translation_router, prefix=settings.api_v1_prefix)
    app.include_router(api_keys_router, prefix=settings.api_v1_prefix)
    app.include_router(agents_router, prefix=settings.api_v1_prefix)

    from app.modules.codegen.router import router as codegen_router
    from app.modules.deployments.router import router as deployments_router
    from app.modules.github.router import router as github_router
    from app.modules.projects.monitoring_router import router as monitoring_router
    from app.modules.quality_gates.router import router as quality_gates_router

    app.include_router(github_router, prefix=settings.api_v1_prefix)
    app.include_router(monitoring_router, prefix=settings.api_v1_prefix)
    app.include_router(quality_gates_router, prefix=settings.api_v1_prefix)
    app.include_router(codegen_router, prefix=settings.api_v1_prefix)
    app.include_router(deployments_router, prefix=settings.api_v1_prefix)

    # Reaper de huérfanos: mata procesos opencode de reinicios previos (`.run.pid`).
    from app.modules.codegen.service import CodegenService

    CodegenService.cleanup_orphaned_generation_processes()

    # Calienta catálogo dinámico de tarifas en background sin bloquear el arranque HTTP.
    import os
    import sys

    if "pytest" not in sys.modules and not os.environ.get("PYTEST_CURRENT_TEST"):
        from app.core.pricing import PricingCatalogService
        from app.modules.api_keys.service import ApiKeysService

        PricingCatalogService.warm_cache_async(
            on_ready=ApiKeysService.sync_provider_catalog_from_saved_keys
        )

    return app


app = create_app()
