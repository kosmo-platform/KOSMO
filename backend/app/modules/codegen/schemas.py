from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field


class CodegenRequest(BaseModel):
    """Request de generación. Los campos opcionales se resuelven contra la política
    del sistema (settings): si el cliente no los envía, valen CODEGEN_* del .env."""

    spec_id: str | None = None
    mode: Literal["auto", "generate", "regenerate"] = "auto"
    level: str | None = Field(default=None, pattern="^(static-pure|static-lint|full)$")
    retention: str | None = Field(default=None, pattern="^(keep|delete)$")
    sync_github: bool | None = None
    publish_only: bool = False


class CodegenCancelRequest(BaseModel):
    run_id: str
    spec_id: str | None = None


class PendingChangedSpecRef(BaseModel):
    id: str
    name: str


class SpecCodegenEligibility(BaseModel):
    spec_id: str
    spec_name: str
    role: Literal[
        "implemented_superseded",
        "active_frontier",
        "next_pending",
        "locked_future",
    ]
    is_implemented: bool
    can_generate: bool
    can_regenerate: bool
    has_own_doc_changes: bool = False
    has_compiled_snapshot: bool = False
    pending_changed_specs: list[PendingChangedSpecRef] = Field(default_factory=list)
    blocked_reason: str | None = None
    blocked_message: str | None = None
    frontier_spec_id: str | None = None
    frontier_spec_name: str | None = None


class ProjectCodegenEligibilityResponse(BaseModel):
    project_id: str
    strict_spec_order: bool
    lock_mode: Literal["blocking", "read-only", "free"]
    project_locked: bool
    running_spec_id: str | None = None
    active_frontier_spec_id: str | None = None
    active_frontier_spec_name: str | None = None
    first_pending_spec_id: str | None = None
    has_pending_frontier_changes: bool = False
    pending_changed_spec_ids: list[str] = Field(default_factory=list)
    specs: dict[str, SpecCodegenEligibility] = Field(default_factory=dict)


class TechnologyStackDescriptor(BaseModel):
    stack_id: str
    display_name: str
    frontend_runtime: str
    backend_runtime: str
    database_engine: Literal["sqlite", "postgres"]
    database_runtime: str


class CodegenExecutionPhaseDescriptor(BaseModel):
    phase_id: str
    order: int
    requires_github_sync: bool = False


class CodegenSettingsResponse(BaseModel):
    retention: Literal["keep", "delete"]
    sync_github: bool
    level: Literal["static-pure", "static-lint", "full"]
    stack: str
    strict_spec_order: bool
    lock_mode: Literal["blocking", "read-only", "free"]
    database_engine: Literal["sqlite", "postgres"]
    technology_stack: TechnologyStackDescriptor
    max_concurrent_runs_per_user: int
    execution_phases: list[CodegenExecutionPhaseDescriptor]
    default_steering_markdown: str = ""


class CodegenError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


@dataclass
class CodegenArtifacts:
    files: list[str] = field(default_factory=list)
    summary: str = ""


@dataclass
class RuntimeHandle:
    workspace_dir: Path
    process: Any = None
    container_id: str | None = None
    network_name: str | None = None
    extra_env: dict[str, str] = field(default_factory=dict)


@dataclass
class CodegenTask:
    user_id: str
    access_token: str
    project_id: str
    project_name: str
    spec_id: str | None
    spec_name: str | None
    level: str
    retention: str
    sync_github: bool
    stack: str
    provider: str
    model: str
    api_keys: dict[str, str]
    repo_name: str | None
    branch: str
    workspace_dir: Path
    documents: dict[str, Any] = field(default_factory=dict)
    specs: list[dict[str, Any]] = field(default_factory=list)
    implemented_spec_ids: set[str] = field(default_factory=set)
    timeout_minutes: int = 45
    content_language: Literal["es", "en"] = "es"
    run_id: str = field(default_factory=lambda: f"run_{uuid.uuid4().hex[:12]}")
    process: Any = None
    cancel_requested: bool = False
    started_at: str = ""
    event_log: list[dict[str, Any]] = field(default_factory=list)
    seq_counter: int = 0
    finished: bool = False
    _cleanup_pending: bool = False
    _loop: Any = field(default=None, repr=False)
    final_info: dict[str, Any] = field(default_factory=dict)
    subscribers: set[Any] = field(default_factory=set, repr=False)
    publish_only: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    cached_input_tokens: int = 0
    cache_creation_tokens: int = 0
    reported_cost: float = 0.0
    accumulated_input_cost: float = 0.0
    accumulated_output_cost: float = 0.0
    accumulated_total_cost: float = 0.0
    _cost_accumulated: bool = False
    usage_recorded: bool = False
    session_id: str | None = None
    is_regeneration: bool = False
    regeneration_changed_spec_ids: list[str] = field(default_factory=list)
    regeneration_spec_changes: list[Any] = field(default_factory=list)
    _pending_planning: dict[str, Any] | None = field(default=None, repr=False)

    @property
    def env_extra(self) -> dict[str, str]:
        provider = (self.provider or "").strip().lower()
        names = {
            "openai": ("OPENAI_API_KEY",),
            "anthropic": ("ANTHROPIC_API_KEY",),
            "google": ("GOOGLE_GENERATIVE_AI_API_KEY", "GEMINI_API_KEY"),
            "deepseek": ("DEEPSEEK_API_KEY",),
            "groq": ("GROQ_API_KEY",),
        }.get(provider, ())
        value = self.api_keys.get(provider, "")
        if not value:
            value = next((self.api_keys.get(name, "") for name in names if self.api_keys.get(name)), "")
        if not value:
            return {}
        return {name: str(value) for name in names}

    @property
    def requires_github(self) -> bool:
        return self.retention == "delete" or self.sync_github
