import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app.db.models  # noqa: F401
from app.core.catalog import ProviderCatalogService, ProviderModel
from app.core.catalog.schemas import DiscoveredModel
from app.core.crypto import encrypt_keys
from app.modules.agents.llm_errors import normalize_llm_error
from app.modules.api_keys.models import ApiKey
from app.modules.api_keys.service import (
    ApiKeysService,
    _provider_sync_status,
    _validate_provider_api_key,
)
from app.modules.codegen import technical_planning
from app.modules.codegen.engine import classify_provider_error


def _make_sqlite_db():
    engine = create_engine("sqlite://")
    ApiKey.__table__.create(engine)
    ProviderModel.__table__.create(engine)

    @contextmanager
    def db_session():
        with Session(engine, expire_on_commit=False) as db:
            try:
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise

    return engine, db_session


def test_google_adapter_follows_next_page_token(monkeypatch):
    engine, db_session = _make_sqlite_db()
    monkeypatch.setattr("app.core.catalog.service.get_sync_session", db_session)

    page1 = MagicMock(status_code=200)
    page1.json.return_value = {
        "models": [{"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]}],
        "nextPageToken": "page-2-token",
    }
    page2 = MagicMock(status_code=200)
    page2.json.return_value = {
        "models": [{"name": "models/gemini-3-pro", "supportedGenerationMethods": ["generateContent"]}],
    }

    calls = []

    def fake_get(url, headers=None, params=None, timeout=None):
        calls.append(dict(params or {}))
        return page2 if (params or {}).get("pageToken") == "page-2-token" else page1

    monkeypatch.setattr("app.modules.api_keys.service.httpx.get", fake_get)
    try:
        ok, err = _validate_provider_api_key("google", "gkey-123", sync_catalog=True)
        assert ok is True
        assert err is None
        assert len(calls) == 2
        with db_session() as db:
            ids = {r.model_id for r in db.query(ProviderModel).filter_by(provider="google", is_active=True).all()}
            assert ids == {"gemini-2.5-flash", "gemini-3-pro"}
    finally:
        engine.dispose()


def test_multi_key_sweep_keeps_tenant_union_and_prunes_zombies(monkeypatch):
    engine, db_session = _make_sqlite_db()
    monkeypatch.setattr("app.core.crypto.settings.encryption_key", Fernet.generate_key().decode())
    monkeypatch.setattr("app.core.catalog.service.get_sync_session", db_session)
    monkeypatch.setattr("app.modules.api_keys.service.get_sync_session", db_session)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    uid1, uid2 = uuid.uuid4(), uuid.uuid4()
    old_time = datetime.now(UTC) - timedelta(days=30)
    with db_session() as db:
        db.add(ApiKey(user_id=uid1, encrypted_keys=encrypt_keys({"openai": "sk-key-1"}, user_id=str(uid1))))
        db.add(ApiKey(user_id=uid2, encrypted_keys=encrypt_keys({"openai": "sk-key-2"}, user_id=str(uid2))))
        db.add(
            ProviderModel(
                provider="openai",
                model_id="o3-mini",
                display_name="o3-mini",
                is_active=True,
                last_synced_at=old_time,
            )
        )
        db.add(
            ProviderModel(
                provider="openai",
                model_id="gpt-4o",
                display_name="gpt-4o",
                is_active=True,
                last_synced_at=datetime.now(UTC),
            )
        )

    # Skew check: even though gpt-4o is fresh, old o3-mini triggers sync
    with db_session() as db:
        active_cnt, needs_sync = _provider_sync_status(db, "openai", timedelta(hours=12))
        assert active_cnt == 2
        assert needs_sync is True

    # Key 1 sees gpt-4o; Key 2 sees gpt-4o and gpt-5; NEITHER sees o3-mini anymore.
    def fake_get(url, headers=None, params=None, timeout=None):
        resp = MagicMock(status_code=200)
        auth = (headers or {}).get("Authorization", "")
        if "sk-key-1" in auth:
            resp.json.return_value = {"data": [{"id": "gpt-4o"}]}
        else:
            resp.json.return_value = {"data": [{"id": "gpt-4o"}, {"id": "gpt-5"}]}
        return resp

    monkeypatch.setattr("app.modules.api_keys.service.httpx.get", fake_get)
    try:
        synced = ApiKeysService.sync_provider_catalog_from_saved_keys(target_provider="openai")
        assert synced == 1
        with db_session() as db:
            rows = {r.model_id: r.is_active for r in db.query(ProviderModel).filter_by(provider="openai").all()}
            assert rows == {"gpt-4o": True, "gpt-5": True, "o3-mini": False}
    finally:
        engine.dispose()


def test_normalize_llm_error_deactivates_deprecated_only_for_global_retirements(monkeypatch):
    engine, db_session = _make_sqlite_db()
    monkeypatch.setattr("app.core.catalog.service.get_sync_session", db_session)

    ProviderCatalogService.sync_provider_models(
        "openai",
        [
            DiscoveredModel(id="o3-mini", display_name="o3-mini"),
            DiscoveredModel(id="gpt-5-pro", display_name="gpt-5-pro"),
        ],
    )

    try:
        norm_dep = normalize_llm_error(
            RuntimeError("Error code: 404 - {'error': {'message': 'The model `o3-mini` has been deprecated'}}"),
            provider="openai",
        )
        assert norm_dep["code"] == "model_not_found"

        # Account access issue must NOT deactivate globally
        norm_acc = normalize_llm_error(
            RuntimeError("Error code: 404 - {'error': {'message': 'Your organization does not have access to model', 'code': 'model_not_found'}}"),
            provider="openai",
            model_name="gpt-5-pro",
        )
        assert norm_acc["code"] == "model_not_found"

        with db_session() as db:
            rows = {r.model_id: r.is_active for r in db.query(ProviderModel).filter_by(provider="openai").all()}
            assert rows["o3-mini"] is False
            assert rows["gpt-5-pro"] is True
    finally:
        engine.dispose()


def test_codegen_engine_classifies_deprecated_model():
    res = classify_provider_error("The model `o3-mini` has been deprecated", 404)
    assert res is not None
    assert res[0] == "model_not_found"


def test_candidate_planning_models_skips_inactive_catalog_models(monkeypatch):
    monkeypatch.setattr("app.modules.codegen.technical_planning.models_for", lambda p: ["gpt-4o", "gpt-4.1"] if p == "openai" else [])
    monkeypatch.setattr(
        "app.modules.agents.config_service.AgentConfigService.get_or_default",
        lambda self, uid, pid: {
            "requirements.creator": {"provider": "openai", "model": "o3-mini"},
            "overview.creator": {"provider": "openai", "model": "gpt-4.1"},
            "roadmap.creator": {"provider": "anthropic", "model": "claude-sonnet-4-5"},
        },
    )
    candidates = technical_planning.candidate_planning_models(
        user_id="u1",
        project_id="p1",
        primary_provider="openai",
        primary_model="gpt-4o",
        api_keys={"openai": "sk-oai", "anthropic": "sk-ant", "deepseek": "sk-ds"},
    )
    models = [m for _, m, _ in candidates]
    providers = {p for p, _, _ in candidates}
    assert providers == {"openai"}
    assert "o3-mini" not in models
    assert models == ["gpt-4o", "gpt-4.1"]


def test_opencode_cache_strips_deprecated_status_and_extracts_model_not_found_logs(tmp_path):
    import json

    from app.core.pricing import PricingCatalogService
    from app.core.pricing.sources.models_dev import sanitize_opencode_provider_blocks
    from app.modules.codegen.engine import OpenCodeEngine

    cleaned = sanitize_opencode_provider_blocks(
        {
            "openai": {
                "id": "openai",
                "models": {
                    "o3": {"id": "o3", "status": "deprecated", "tool_call": True},
                    "gpt-5": {"id": "gpt-5", "status": "beta", "tool_call": True},
                },
            }
        }
    )
    assert "status" not in cleaned["openai"]["models"]["o3"]
    assert cleaned["openai"]["models"]["gpt-5"]["status"] == "beta"

    PricingCatalogService.reset_cache()
    try:
        PricingCatalogService._opencode_provider_blocks = {
            "openai": {"id": "openai", "models": {"o3": {"id": "o3", "status": "deprecated"}}}
        }
        PricingCatalogService._l2_loaded = True
        serialized = json.loads(PricingCatalogService.get_opencode_models_cache_json() or "{}")
        assert "status" not in serialized["openai"]["models"]["o3"]
    finally:
        PricingCatalogService.reset_cache()

    err_code, err_msg = OpenCodeEngine._inspect_opencode_diagnostic(
        tmp_path,
        1,
        [
            'timestamp=2026-12-08T01:22:16Z level=ERROR error="ProviderModelNotFoundError: Model not found: openai/o3."',
            '{"type":"error","error":{"name":"UnknownError","data":{"message":"Unexpected server error. Check server logs for details."}}}',
        ],
    )
    assert err_code == "model_not_found"
    assert "deprecado" in err_msg or "disponible" in err_msg
