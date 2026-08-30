from functools import lru_cache

from pydantic import AnyHttpUrl, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "KOSMO API"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    backend_cors_origins: str = Field(default="http://localhost:3000,http://localhost:5173")

    supabase_url: AnyHttpUrl
    supabase_anon_key: str
    supabase_service_role_key: str | None = None
    database_url: str | None = None

    encryption_key: str = ""

    github_client_id: str | None = None
    github_client_secret: str | None = None

    # Code generation (opencode)
    generated_code_root: str = "generated_projects"
    codegen_max_concurrent: int = 3
    codegen_timeout_minutes: int = 45
    opencode_binary: str = "opencode"
    codegen_skills_path: str = ""
    codegen_strategy: str = "local"  # local | docker | cloud (docker/cloud son firmas futuras)

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.backend_cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
