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
from app.core.provider_catalog import default_model_for, opencode_default_model_for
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

    monkeypatch.setattr("app.modules.api_keys.service._validate_provider_api_key", validate_provider)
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
        assert {row.slot_key for row in rows} == set(DEFAULT_CONFIGS)
        assert all(row.provider == "deepseek" for row in rows)
    configs = AgentConfigService().get_or_default("", user, str(uuid.uuid4()))
    assert len(configs) == len(DEFAULT_CONFIGS)
    assert "chat" in configs
    assert all(
        cfg["model"] == (opencode_default_model_for("deepseek") if slot == "code" else default_model_for("deepseek"))
        for slot, cfg in configs.items()
    )
    assert configs["translator"]["provider"] == "deepseek"
    assert configs["translator"]["source"] == "global"


def test_replacing_or_adding_key_preserves_choices_and_ignores_legacy_prompts(store):
    user = str(uuid.uuid4())
    project = str(uuid.uuid4())
    keys, agents = ApiKeysService(), AgentConfigService()
    keys.save_key("", user, "deepseek", credential())
    agents.save("", user, "discovery.creator", "deepseek", "deepseek-test-model", "custom prompt")
    agents.save("", user, f"project_{project}.discovery.creator", "deepseek", "deepseek-test-model", "project prompt")
    keys.save_key("", user, "deepseek", credential())
    keys.save_key("", user, "openai", credential())
    global_cfg = agents.get_or_default("", user)["discovery.creator"]
    project_cfg = agents.get_or_default("", user, project)["discovery.creator"]
    assert global_cfg["model"] == "deepseek-test-model"
    # Prompts are built-in and immutable via API/DB overrides.
    assert global_cfg["system_prompt"] == DEFAULT_CONFIGS["discovery.creator"]["system_prompt"]
    assert project_cfg["system_prompt"] == DEFAULT_CONFIGS["discovery.creator"]["system_prompt"]
    agents.save("", user, "chat", "openai", "openai-test-model", None)
    assert agents.get_or_default("", user)["chat"]["provider"] == "openai"


def test_invalid_key_cannot_initialize_agents(store, monkeypatch):
    user = str(uuid.uuid4())
    monkeypatch.setattr("app.modules.api_keys.service._validate_provider_api_key", lambda *_: (False, "Invalid"))
    with pytest.raises(HTTPException):
        ApiKeysService().save_key("", user, "deepseek", credential())
    assert ApiKeysService().get_keys("", user) == {}
    with store() as db:
        assert db.scalars(select(AgentConfig)).all() == []


def test_deleted_llm_never_falls_back_to_github(store):
    user = str(uuid.uuid4())
    project = str(uuid.uuid4())
    keys, agents = ApiKeysService(), AgentConfigService()
    keys.save_key("", user, "deepseek", credential())
    keys.save_key("", user, "github", credential())
    agents.save("", user, f"project_{project}.chat", "deepseek", "deepseek-test-model", None)
    keys.delete_key("", user, "deepseek")
    configs = agents.get_or_default("", user, project)
    assert all(cfg["provider"] == "" for cfg in configs.values())
    keys.save_key("", user, "openai", credential())
    configs = agents.get_or_default("", user, project)
    assert configs["code"]["provider"] == "openai"
    assert configs["chat"]["provider"] == "openai"
    assert configs["translator"]["provider"] == "openai"


def test_existing_valid_key_repairs_legacy_missing_code_and_is_tenant_scoped(store):
    owner, other = str(uuid.uuid4()), str(uuid.uuid4())
    with store() as db:
        db.add(ApiKey(user_id=uuid.UUID(owner), encrypted_keys=encrypt_keys({"github": credential(), "deepseek": credential()}, user_id=owner)))
        db.add(AgentConfig(user_id=uuid.UUID(owner), slot_key="code", provider="", model="", system_prompt="legacy prompt"))
    configs = AgentConfigService().get_or_default("", owner)
    assert all(cfg["provider"] == "deepseek" for cfg in configs.values())
    assert configs["code"]["system_prompt"] == ""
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


def test_translator_preconfigured_and_project_can_override_or_inherit(store):
    user, project = str(uuid.uuid4()), str(uuid.uuid4())
    keys, agents = ApiKeysService(), AgentConfigService()
    assert agents.get_or_default("", user)["translator"]["source"] == "none"
    keys.save_key("", user, "deepseek", credential())
    assert agents.get_or_default("", user)["translator"]["source"] == "global"
    agents.save("", user, "translator", "deepseek", "deepseek-test-model", None)
    inherited = agents.get_or_default("", user, project)["translator"]
    assert inherited["model"] == "deepseek-test-model" and inherited["source"] == "global"
    keys.save_key("", user, "openai", credential())
    agents.save("", user, f"project_{project}.translator", "openai", "openai-test-model", None)
    own = agents.get_or_default("", user, project)["translator"]
    assert own["model"] == "openai-test-model" and own["source"] == "project"
    agents.save("", user, f"project_{project}.translator", "", "", None)
    assert agents.get_or_default("", user, project)["translator"]["model"] == "deepseek-test-model"
    assert agents.get_or_default("", str(uuid.uuid4()))["translator"]["source"] == "none"


def test_existing_project_preserves_agent_snapshot_when_global_changes(store):
    owner_uuid = uuid.uuid4()
    owner = str(owner_uuid)
    existing_proj_uuid = uuid.uuid4()
    keys, agents = ApiKeysService(), AgentConfigService()
    keys.save_key("", owner, "deepseek", credential())
    keys.save_key("", owner, "openai", credential())

    with store() as db:
        agents.snapshot_project_configs_in_session(db, owner_uuid, str(existing_proj_uuid))

    # Changing global config later does NOT affect the existing project
    agents.save("", owner, "discovery.creator", "openai", "openai-test-model", None)
    agents.save("", owner, "chat", "openai", "openai-test-model", None)

    existing_cfg = agents.get_or_default("", owner, str(existing_proj_uuid))
    assert existing_cfg["discovery.creator"]["provider"] == "deepseek"
    assert existing_cfg["chat"]["provider"] == "deepseek"

    # A new project inherits the updated global config
    new_proj_uuid = uuid.uuid4()
    with store() as db:
        agents.snapshot_project_configs_in_session(db, owner_uuid, str(new_proj_uuid))

    new_cfg = agents.get_or_default("", owner, str(new_proj_uuid))
    assert new_cfg["discovery.creator"]["provider"] == "openai"
    assert new_cfg["chat"]["provider"] == "openai"


def test_save_rejects_unknown_catalog_model(store):
    user = str(uuid.uuid4())
    ApiKeysService().save_key("", user, "deepseek", credential())
    with pytest.raises(HTTPException) as exc:
        AgentConfigService().save("", user, "chat", "deepseek", "nonexistent-typo-model", None)
    assert exc.value.status_code == 400
    assert exc.value.detail == "invalid_model"


def test_patch_prompt_endpoint_removed_and_project_slot_requires_owner(monkeypatch):
    from fastapi.testclient import TestClient

    from app.core.config import settings
    from app.main import app
    from app.modules.auth.dependencies import CurrentUser, get_current_user

    caller = str(uuid.uuid4())
    other_project = str(uuid.uuid4())
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=caller, email="caller@test.local", access_token="t"
    )

    def deny_non_owner(project_id: str, user_id: str):
        raise HTTPException(status_code=404, detail="project_not_found")

    monkeypatch.setattr("app.modules.agents.router.assert_project_owner", deny_non_owner)
    try:
        client = TestClient(app)
        patch_res = client.patch(
            f"{settings.api_v1_prefix}/agents/configs/code",
            json={"system_prompt": "override"},
        )
        assert patch_res.status_code == 405
        put_res = client.put(
            f"{settings.api_v1_prefix}/agents/configs/project_{other_project}.chat",
            json={"provider": "deepseek", "model": "deepseek-chat"},
        )
        assert put_res.status_code == 404
    finally:
        app.dependency_overrides.clear()
