"""
Central ORM Registry for KOSMO.

Re-exports all modular models across all feature modules to guarantee:
1. Base.metadata is fully populated with all tables and relationships for migrations / runtime.
2. Cross-module string relationships are safely resolved in SQLAlchemy's mapper registry.
3. Clean, single-point imports for tests or tooling that need global metadata.
"""
from app.core.catalog.models import ProviderModel
from app.core.pricing.models import ModelPricingRate
from app.db.base import Base
from app.modules.agents.models import AgentConfig, ChatMessage, TokenUsageLog
from app.modules.api_keys.models import ApiKey
from app.modules.auth.models import User
from app.modules.codegen.models import CodegenSpecSnapshot
from app.modules.deployments.models import Deployment
from app.modules.projects.models import Document, Project, Spec, SpecDependency
from app.modules.quality_gates.models import AnalysisReport, Checklist, ClarifySession

__all__ = [
    "AgentConfig",
    "AnalysisReport",
    "ApiKey",
    "Base",
    "ChatMessage",
    "Checklist",
    "ClarifySession",
    "CodegenSpecSnapshot",
    "Deployment",
    "Document",
    "ModelPricingRate",
    "Project",
    "ProviderModel",
    "Spec",
    "SpecDependency",
    "TokenUsageLog",
    "User",
]
