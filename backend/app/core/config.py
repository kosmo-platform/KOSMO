from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DbEngine = Literal["sqlite", "postgres"]

# Public identifier for the shared KOSMO OAuth App; this is not a credential.
DEFAULT_GITHUB_CLIENT_ID = "Ov23liVKBmHHgKKF9vld"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "KOSMO API"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    backend_cors_origins: str = Field(default="http://localhost:3000,http://localhost:5173")
    trusted_proxy_ips: str = ""

    jwt_secret_key: str = "kosmo-super-secret-jwt-key-change-in-production-min-32-chars"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 7

    database_url: str | None = None
    database_url_sync: str | None = None

    encryption_key: str = ""

    github_client_id: str = DEFAULT_GITHUB_CLIENT_ID

    @field_validator("github_client_id", mode="before")
    @classmethod
    def default_github_app(cls, value):
        # Older installers send an empty environment variable; use the shared app.
        return value.strip() if isinstance(value, str) and value.strip() else DEFAULT_GITHUB_CLIENT_ID

    # Code generation (opencode)
    generated_code_root: str = "generated_projects"
    codegen_max_concurrent: int = 5
    codegen_max_concurrent_per_user: int = 2
    codegen_max_remediation_attempts: int = 2
    codegen_timeout_minutes: int = 45
    opencode_binary: str = "opencode"
    codegen_skills_path: str = ""
    codegen_strategy: str = "docker"  # docker | container | local | cloud
    codegen_container_image: str = "kosmo-codegen-runner:latest"
    codegen_db_engine: DbEngine = "sqlite"  # sqlite (MVP default) | postgres
    codegen_postgres_image: str = "postgres:16-alpine"
    codegen_container_cpus: float = 2.5
    codegen_container_memory: str = "2.5g"
    codegen_postgres_cpus: float = 1.0
    codegen_postgres_memory: str = "768m"

    @field_validator("codegen_db_engine", mode="before")
    @classmethod
    def normalize_codegen_db_engine(cls, value):
        if value is None:
            return "sqlite"
        if isinstance(value, str):
            cleaned = value.strip().lower()
            if not cleaned:
                return "sqlite"
            if cleaned == "postgresql":
                return "postgres"
            if cleaned in ("sqlite", "postgres"):
                return cleaned
        raise ValueError("CODEGEN_DB_ENGINE debe ser 'sqlite' o 'postgres'.")
    codegen_pkg_cache_volume: str = ""
    codegen_retention: str = "delete"  # keep | delete (delete exige repo y borra tras push exitoso)
    codegen_sync_github: bool = True  # True: commit+push obligatorio al terminar (preflight exige GitHub)
    codegen_level: str = "full"  # static-pure | static-lint | full
    codegen_commit_message_template: str = "feat({spec_name}): generación de código — spec {spec_id}"
    # Stack objetivo del código generado (clave del STACK_REGISTRY de templates.py):
    # define render.yaml, Dockerfile y reglas de deploy-readiness del prompt.
    codegen_stack: str = "fastapi-react"
    # Orden estricto spec-por-spec (default true): las fases de una spec solo pueden
    # generarse/editarse cuando TODAS las specs anteriores (por position) están terminadas
    # (doc_key=code generado). Aplica también al orden de generación de código. false =
    # comportamiento libre (legacy).
    codegen_strict_spec_order: bool = True
    # Modo de bloqueo durante la generación de código:
    # "blocking": bloquea el acceso completo al proyecto (GET/PUT docs -> 423 Locked), redirige al usuario a la vista de proyectos.
    # "read-only": permite ver el proyecto en modo solo lectura mientras se genera código.
    # "free": permite edición concurrente sin restricciones (no recomendado).
    codegen_lock_mode: str = "blocking"

    # Catálogo dinámico de tarifas LLM (models.dev con caché L1 RAM + L2 PostgreSQL)
    pricing_sync_enabled: bool = True
    pricing_models_dev_url: str = "https://models.dev/api.json"
    pricing_cache_ttl_seconds: int = 43200
    pricing_request_timeout_seconds: float = 10.0

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.backend_cors_origins.split(",") if origin.strip()]

    def validate_production_secrets(self) -> None:
        if self.app_env.lower() in ("production", "prod"):
            if "change-in-production" in self.jwt_secret_key or len(self.jwt_secret_key) < 32:
                raise ValueError("JWT_SECRET_KEY must be configured with at least 32 secure characters in production.")
            if not self.encryption_key:
                raise ValueError("ENCRYPTION_KEY must be configured in production.")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
