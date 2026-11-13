import uuid
from contextlib import contextmanager

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import app.db.models  # noqa: F401 — register relationships without creating unrelated tables
from app.core.catalog import ProviderCatalogService
from app.core.catalog.models import ProviderModel
from app.core.catalog.schemas import DiscoveredModel
from app.core.crypto import encrypt_keys
from app.core.provider_catalog import default_model_for
from app.modules.agents.config_service import DEFAULT_CONFIGS, AgentConfigService
from app.modules.agents.models import AgentConfig
from app.modules.api_keys.models import ApiKey
from app.modules.api_keys.service import ApiKeysService


@pytest.fixture
def store(monkeypatch):
    # Tests must run without a developer's .env or any deployment secrets.
    monkeypatch.setattr("app.core.crypto.settings.encryption_key", Fernet.generate_key().decode())
    engine = create_engine("sqlite://")
    ApiKey.__table__.create(engine)
    AgentConfig.__table__.create(engine)
    ProviderModel.__table__.create(engine)

    @contextmanager
    def session():
        with Session(engine, expire_on_commit=False) as db:
            try:
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise

    monkeypatch.setattr("app.modules.api_keys.service.get_sync_session", session)
    monkeypatch.setattr("app.modules.agents.config_service.get_sync_session", session)
    monkeypatch.setattr("app.core.catalog.service.get_sync_session", session)

    def validate_provider(provider, _key):
        # A successful LLM validation also discovers models. Keep that catalog in
        # the fixture DB instead of querying a developer's deployment database.
        if provider != "github":
            ProviderCatalogService.sync_provider_models(
                provider,
                [DiscoveredModel(id=f"{provider}-test-model", display_name="Test model")],
            )
        return True, None

    monkeypatch.setattr("app.modules.api_keys.service._test_provider_key", validate_provider)
    yield session
    engine.dispose()


def credential():
    return uuid.uuid4().hex  # Synthetic, never sent to a real provider.


def test_github_then_first_llm_configures_every_global_slot_and_new_projects(store):
    user = str(uuid.uuid4())
    service = ApiKeysService()
    service.save_key("", user, "github", credential())
    with store() as db:
        assert db.scalars(select(AgentConfig)).all() == []
    masked = service.save_key("", user, "deepseek", credential())
    assert masked["deepseek"]
    with store() as db:
        rows = db.scalars(select(AgentConfig)).all()
        assert {row.slot_key for row in rows} == set(DEFAULT_CONFIGS) - {"translator"}
        assert all(row.provider == "deepseek" for row in rows)
    configs = AgentConfigService().get_or_default("", user, str(uuid.uuid4()))
    assert len(configs) == len(DEFAULT_CONFIGS)
    assert all(cfg["model"] == default_model_for("deepseek") for slot, cfg in configs.items() if slot != "translator")
    assert configs["translator"]["provider"] == configs["translator"]["model"] == ""


def test_replacing_or_adding_key_preserves_choices_prompts_and_project_overrides(store):
    user = str(uuid.uuid4())
    project = str(uuid.uuid4())
    keys, agents = ApiKeysService(), AgentConfigService()
    keys.save_key("", user, "deepseek", credential())
    agents.save("", user, "code", "deepseek", "deepseek-v4-pro", "custom code prompt")
    agents.save("", user, f"project_{project}.code", "deepseek", "deepseek-v4-pro", "project prompt")
    keys.save_key("", user, "deepseek", credential())
    keys.save_key("", user, "openai", credential())
    global_cfg = agents.get_or_default("", user)["code"]
    project_cfg = agents.get_or_default("", user, project)["code"]
    assert global_cfg["model"] == "deepseek-v4-pro"
    assert global_cfg["system_prompt"] == "custom code prompt"
    assert project_cfg["system_prompt"] == "project prompt"
    agents.save("", user, "code", "openai", "gpt-4o", None)
    assert agents.get_or_default("", user)["code"]["system_prompt"] == "custom code prompt"


def test_invalid_key_cannot_initialize_agents(store, monkeypatch):
    user = str(uuid.uuid4())
    monkeypatch.setattr("app.modules.api_keys.service._test_provider_key", lambda *_: (False, "Invalid"))
    with pytest.raises(HTTPException):
        ApiKeysService().save_key("", user, "deepseek", credential())
    assert ApiKeysService().get_keys("", user) == {}
    with store() as db:
        assert db.scalars(select(AgentConfig)).all() == []


def test_deleted_llm_never_falls_back_to_github_and_preserves_prompts(store):
    user = str(uuid.uuid4())
    project = str(uuid.uuid4())
    keys, agents = ApiKeysService(), AgentConfigService()
    keys.save_key("", user, "deepseek", credential())
    keys.save_key("", user, "github", credential())
    agents.save("", user, f"project_{project}.code", "deepseek", "deepseek-v4-pro", "keep me")
    keys.delete_key("", user, "deepseek")
    configs = agents.get_or_default("", user, project)
    assert all(cfg["provider"] == "" for cfg in configs.values())
    assert configs["code"]["system_prompt"] == "keep me"
    keys.save_key("", user, "openai", credential())
    configs = agents.get_or_default("", user, project)
    assert configs["code"]["provider"] == "openai"
    assert configs["code"]["system_prompt"] == "keep me"


def test_existing_valid_key_repairs_legacy_missing_code_and_is_tenant_scoped(store):
    owner, other = str(uuid.uuid4()), str(uuid.uuid4())
    with store() as db:
        db.add(ApiKey(user_id=uuid.UUID(owner), encrypted_keys=encrypt_keys({"github": credential(), "deepseek": credential()}, user_id=owner)))
        db.add(AgentConfig(user_id=uuid.UUID(owner), slot_key="code", provider="", model="", system_prompt="legacy prompt"))
    configs = AgentConfigService().get_or_default("", owner)
    assert all(cfg["provider"] == "deepseek" for slot, cfg in configs.items() if slot != "translator")
    assert configs["code"]["system_prompt"] == "legacy prompt"
    assert all(cfg["provider"] == "" for cfg in AgentConfigService().get_or_default("", other).values())


def test_second_provider_only_fills_missing_slots(store):
    user = str(uuid.uuid4())
    keys = ApiKeysService()
    keys.save_key("", user, "deepseek", credential())
    with store() as db:
        cfg = db.scalar(select(AgentConfig).where(AgentConfig.slot_key == "code"))
        cfg.provider = cfg.model = ""
    keys.save_key("", user, "openai", credential())
    configs = AgentConfigService().get_or_default("", user)
    assert configs["code"]["provider"] == "openai"
    assert configs["discovery.creator"]["provider"] == "deepseek"


def test_translator_requires_explicit_configuration_and_project_can_override_or_inherit(store):
    user, project = str(uuid.uuid4()), str(uuid.uuid4())
    agents = AgentConfigService()
    assert agents.get_or_default("", user)["translator"]["source"] == "none"
    agents.save("", user, "translator", "deepseek", "chosen-global", None)
    inherited = agents.get_or_default("", user, project)["translator"]
    assert inherited["model"] == "chosen-global" and inherited["source"] == "global"
    agents.save("", user, f"project_{project}.translator", "openai", "chosen-project", None)
    own = agents.get_or_default("", user, project)["translator"]
    assert own["model"] == "chosen-project" and own["source"] == "project"
    agents.save("", user, f"project_{project}.translator", "", "", None)
    assert agents.get_or_default("", user, project)["translator"]["model"] == "chosen-global"
    assert agents.get_or_default("", str(uuid.uuid4()))["translator"]["source"] == "none"


def test_new_api_keys_do_not_implicitly_configure_translator(store):
    user = str(uuid.uuid4())
    ApiKeysService().save_key("", user, "deepseek", credential())
    config = AgentConfigService().get_or_default("", user)["translator"]
    assert config["provider"] == config["model"] == ""
    with store() as session:
        assert session.scalar(select(AgentConfig).where(AgentConfig.slot_key == "translator")) is None
