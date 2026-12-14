"""Pruebas unitarias del catálogo dinámico de tarifas (`models.dev`) y precisión en Codegen."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import app.db.models  # noqa: F401
from app.core.catalog import ProviderCatalogService
from app.core.catalog.models import ProviderModel
from app.core.catalog.schemas import DiscoveredModel
from app.core.pricing import ModelPricingRate, PricingCatalogService
from app.core.pricing.schemas import PricingFetchResult
from app.core.pricing.sources.models_dev import ModelsDevPricingSource
from app.modules.agents.token_tracking_service import calculate_token_cost
from app.modules.codegen import technical_planning, telemetry_and_persistence
from app.modules.codegen.schemas import CodegenTask


@pytest.fixture(autouse=True)
def _clean_pricing_cache():
    PricingCatalogService.reset_cache()
    yield
    PricingCatalogService.reset_cache()


def _make_codegen_task(provider: str = "anthropic", model: str = "claude-sonnet-4-5") -> CodegenTask:
    return CodegenTask(
        user_id="00000000-0000-0000-0000-000000000001",
        access_token="",
        project_id="00000000-0000-0000-0000-000000000002",
        project_name="Demo",
        spec_id="spec-1",
        spec_name="Auth",
        level="full",
        retention="keep",
        sync_github=False,
        stack="fastapi-react",
        provider=provider,
        model=model,
        api_keys={},
        repo_name=None,
        branch="main",
        workspace_dir=Path("."),
    )


def test_models_dev_parser_filters_providers_validates_prices_and_extracts_tiers():
    payload = {
        "openai": {
            "models": {
                "gpt-5.4": {
                    "cost": {
                        "input": 2.5,
                        "output": 15.0,
                        "cache_read": 0.25,
                        "tiers": [
                            {
                                "input": 5.0,
                                "output": 22.5,
                                "cache_read": 0.5,
                                "tier": {"type": "context", "size": 272000},
                            }
                        ],
                        "context_over_200k": {"input": 5.0, "output": 22.5, "cache_read": 0.5},
                    },
                    "limit": {"context": 1050000, "output": 128000},
                },
                "bad-negative": {"cost": {"input": -1, "output": 5}},
                "bad-bool": {"cost": {"input": True, "output": 5}},
                "bad-huge": {"cost": {"input": 999999, "output": 5}},
            }
        },
        "google": {
            "models": {
                "gemini-2.5-pro": {
                    "cost": {
                        "input": 1.25,
                        "output": 10.0,
                        "cache_read": 0.125,
                        "context_over_200k": {"input": 2.5, "output": 15.0, "cache_read": 0.25},
                    },
                    "limit": {"context": 1048576, "output": 65536},
                }
            }
        },
        "deepseek": {
            "models": {
                "deepseek-flash": {
                    "cost": {"input": 0.15, "output": 0.6, "reasoning": 0.6, "cache_read": 0.003}
                }
            }
        },
        "other-untrusted-provider": {
            "models": {"free-evil": {"cost": {"input": 99, "output": 99}}}
        },
    }

    parsed = ModelsDevPricingSource.parse_payload(payload, verified_at="2026-11-19")
    assert set(parsed.keys()) == {"openai", "google", "anthropic", "deepseek"}
    assert "gpt-5.4" in parsed["openai"]
    assert "bad-negative" not in parsed["openai"]
    assert "bad-bool" not in parsed["openai"]
    assert "bad-huge" not in parsed["openai"]

    gpt54 = parsed["openai"]["gpt-5.4"]
    assert gpt54.context_tiers[0].min_input_tokens == 272000
    assert gpt54.context_tiers[0].input_price == 5.0
    assert parsed["google"]["gemini-2.5-pro"].context_tiers[0].min_input_tokens == 200000
    assert parsed["deepseek"]["deepseek-flash"].reasoning_price == 0.6


def test_models_dev_source_rejects_insecure_url_and_supports_304_not_modified():
    insecure = ModelsDevPricingSource(url="http://evil.example/api.json")
    with pytest.raises(ValueError):
        insecure.fetch()

    mock_resp_304 = MagicMock(status_code=304, headers={})
    with patch("app.core.pricing.sources.models_dev.httpx.get", return_value=mock_resp_304) as get_mock:
        res = ModelsDevPricingSource().fetch(etag='"abc"')
    assert res.not_modified is True
    assert res.etag == '"abc"'
    assert get_mock.call_args.kwargs["headers"]["If-None-Match"] == '"abc"'


def test_l2_persistence_reloads_across_l1_reset_and_enriches_catalog():
    engine = create_engine("sqlite://")
    ModelPricingRate.__table__.create(engine)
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

    fake_payload = {
        "openai": {
            "models": {
                "gpt-5.6-luna": {
                    "cost": {"input": 0.2, "output": 1.2, "cache_read": 0.02, "cache_write": 0.25},
                    "limit": {"context": 1050000, "output": 128000},
                }
            }
        }
    }
    mock_source = MagicMock()
    mock_source.source_name = "models.dev"
    mock_source.fetch.return_value = PricingFetchResult(
        rates=ModelsDevPricingSource.parse_payload(fake_payload, verified_at="2026-11-19"),
        etag='"v1"',
        verified_at="2026-11-19",
    )

    try:
        with (
            patch("app.core.pricing.service.get_sync_session", db_session),
            patch("app.core.catalog.service.get_sync_session", db_session),
        ):
            assert PricingCatalogService.refresh_if_needed(force=True, source=mock_source) is True

            # Simular reinicio de proceso limpiando caché L1 RAM: debe recargar desde L2 SQLite sin HTTP
            PricingCatalogService.reset_cache()
            loaded = PricingCatalogService.get_rate("openai", "gpt-5.6-luna")
            assert loaded is not None
            assert loaded.input_price == 0.2
            assert loaded.output_price == 1.2
            assert loaded.cached_input_price == 0.02

            # Sincronizar modelos de usuario + desactivar modelos deprecados
            ProviderCatalogService.sync_provider_models(
                "openai",
                [
                    DiscoveredModel(id="gpt-4o", display_name="gpt-4o"),
                    DiscoveredModel(id="gpt-5.6-luna", display_name="gpt-5.6-luna"),
                ],
                deactivate_missing=True,
            )
            ProviderCatalogService.sync_provider_models(
                "openai",
                [DiscoveredModel(id="gpt-5.6-luna", display_name="gpt-5.6-luna")],
                deactivate_missing=True,
            )
            with db_session() as db:
                rows = {r.model_id: r.is_active for r in db.scalars(select(ProviderModel)).all()}
            assert rows == {"gpt-4o": False, "gpt-5.6-luna": True}

            catalog = ProviderCatalogService.get_catalog()
            assert catalog["openai"]["models"] == ["gpt-5.6-luna"]
            details = catalog["openai"]["model_details"]["gpt-5.6-luna"]
            assert details["input_price"] == 0.2
            assert details["output_price"] == 1.2
            assert details["verified_at"] == "2026-11-19"
            assert PricingCatalogService.get_rate("openai", "gpt-5.6-luna") is not None
            assert datetime.now(UTC)  # sanity
    finally:
        engine.dispose()


def test_codegen_per_step_cost_fixes_cache_undercount_and_long_context_false_positive():
    # 1) Prompt caching en Anthropic: 10,000 uncached ($3/M = $0.03) + 100,000 cache read ($0.30/M = $0.03) = $0.06
    task_cache = _make_codegen_task("anthropic", "claude-sonnet-4-5")
    telemetry_and_persistence.accumulate_usage(
        task_cache,
        {
            "input_tokens": 10_000,
            "output_tokens": 0,
            "reasoning_tokens": 0,
            "cached_input_tokens": 100_000,
            "cache_creation_tokens": 0,
            "cost": 0.0,
        },
    )
    assert task_cache.accumulated_input_cost == pytest.approx(0.06, abs=1e-6)
    assert task_cache.accumulated_total_cost == pytest.approx(0.06, abs=1e-6)

    # 2) 20 pasos de 80k tokens cada uno (1.6M totales) en gemini-2.5-pro NO deben disparar tarifa >200k ($1.25/M)
    task_multi = _make_codegen_task("google", "gemini-2.5-pro")
    for _ in range(20):
        telemetry_and_persistence.accumulate_usage(
            task_multi,
            {
                "input_tokens": 80_000,
                "output_tokens": 1_000,
                "reasoning_tokens": 0,
                "cached_input_tokens": 0,
                "cache_creation_tokens": 0,
                "cost": 0.0,
            },
        )
    # Por paso: 80k * 1.25/1M = $0.10 entrada + 1k * 10/1M = $0.01 salida => 20 * $0.11 = $2.20
    assert task_multi.accumulated_input_cost == pytest.approx(2.0, abs=1e-5)
    assert task_multi.accumulated_output_cost == pytest.approx(0.2, abs=1e-5)
    assert task_multi.accumulated_total_cost == pytest.approx(2.2, abs=1e-5)

    # Un solo paso de 250k SÍ supera el umbral de 200k => 250k * $2.50/1M = $0.625 entrada
    task_single_long = _make_codegen_task("google", "gemini-2.5-pro")
    telemetry_and_persistence.accumulate_usage(
        task_single_long,
        {
            "input_tokens": 250_000,
            "output_tokens": 0,
            "reasoning_tokens": 0,
            "cached_input_tokens": 0,
            "cache_creation_tokens": 0,
            "cost": 0.0,
        },
    )
    assert task_single_long.accumulated_input_cost == pytest.approx(0.625, abs=1e-6)


def test_codegen_uses_reported_cost_fallback_and_deepseek_chat_alias():
    # DeepSeek API devuelve `deepseek-chat`, mapeado canónicamente a `deepseek-flash`
    ds_cost = calculate_token_cost("deepseek", "deepseek-chat", 1_000_000, 1_000_000)
    assert ds_cost["total_cost"] == pytest.approx(1.50, abs=1e-6)

    # Modelo desconocido experimental pero OpenCode reportó `cost` real en step_finish
    task_unknown = _make_codegen_task("openai", "experimental-next-gen-model")
    telemetry_and_persistence.accumulate_usage(
        task_unknown,
        {
            "input_tokens": 10_000,
            "output_tokens": 2_000,
            "reasoning_tokens": 0,
            "cached_input_tokens": 0,
            "cache_creation_tokens": 0,
            "cost": 0.1234,
        },
    )
    assert task_unknown.accumulated_total_cost == pytest.approx(0.1234, abs=1e-6)
    assert (
        task_unknown.accumulated_input_cost + task_unknown.accumulated_output_cost
    ) == pytest.approx(task_unknown.accumulated_total_cost, abs=1e-6)


def test_alembic_pricing_migration_and_ttl_cooldown():
    import sqlalchemy as sa
    from alembic.config import Config
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory

    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[1] / "alembic"),
    )
    script = ScriptDirectory.from_config(cfg)
    mod = script.get_revision("20261119_2330").module
    mod_pm = script.get_revision("20261120_0001").module
    assert mod_pm.down_revision == mod.revision
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as conn:
            ctx = MigrationContext.configure(conn)
            with Operations.context(ctx):
                mod.upgrade()
                assert "model_pricing_rates" in sa.inspect(conn).get_table_names()
                mod_pm.upgrade()
                assert "provider_models" in sa.inspect(conn).get_table_names()
                mod_pm.downgrade()
                assert "provider_models" not in sa.inspect(conn).get_table_names()
                mod.downgrade()
                assert "model_pricing_rates" not in sa.inspect(conn).get_table_names()
    finally:
        engine.dispose()

    # Cooldown ante errores de red: falla una vez y no reintenta hasta que venza el cooldown
    failing_source = MagicMock()
    failing_source.source_name = "models.dev"
    failing_source.fetch.side_effect = RuntimeError("network down")
    assert PricingCatalogService.refresh_if_needed(force=False, source=failing_source) is False
    assert PricingCatalogService.refresh_if_needed(force=False, source=failing_source) is False
    assert failing_source.fetch.call_count == 1


def test_pricing_resilience_aliases_and_sub_microdollar_precision():
    # 1) _load_l2_once reintenta si la primera lectura a BD falló
    with patch("app.core.pricing.service.get_sync_session", side_effect=RuntimeError("db starting")):
        assert PricingCatalogService.get_rate("openai", "gpt-4o") is not None
    assert PricingCatalogService._l2_loaded is False

    # 2) Respuesta vacía 200 {} NO borra dynamic_rates ya cargados en L1 ni se acepta como válida
    seed_source = MagicMock()
    seed_source.source_name = "models.dev"
    seed_source.fetch.return_value = PricingFetchResult(
        rates={
            "deepseek": {
                "deepseek-flash": ModelsDevPricingSource.parse_payload(
                    {
                        "deepseek": {
                            "models": {
                                "deepseek-flash": {
                                    "cost": {"input": 0.4, "output": 1.6, "cache_read": 0.04}
                                }
                            }
                        }
                    }
                )["deepseek"]["deepseek-flash"]
            }
        },
        etag='"v1"',
        verified_at="2026-11-20",
    )
    assert PricingCatalogService.refresh_if_needed(force=True, source=seed_source) is True
    # Alias deepseek-v4-flash hereda la tarifa dinámica de deepseek-flash en lugar del fallback estático
    aliased = PricingCatalogService.get_rate("deepseek", "deepseek-v4-flash")
    assert aliased is not None
    assert aliased.input_price == pytest.approx(0.4)

    empty_source = MagicMock()
    empty_source.source_name = "models.dev"
    empty_source.fetch.return_value = PricingFetchResult(rates={}, etag='"v2"', verified_at="2026-11-20")
    assert PricingCatalogService.refresh_if_needed(force=True, source=empty_source) is False
    assert PricingCatalogService.get_rate("deepseek", "deepseek-flash").input_price == pytest.approx(0.4)

    # 3) Acumulación de pasos sub-microdólar sin redondeo prematuro por paso
    task_tiny = _make_codegen_task("deepseek", "deepseek-flash")
    for _ in range(10):
        telemetry_and_persistence.accumulate_usage(
            task_tiny,
            {
                "input_tokens": 500,  # 500 * 0.4 / 1M = 0.0002 (o 0.0000002? wait: 500 * 0.4 / 1M = 2e-4; use 1 token!)
                "output_tokens": 1,   # 1 * 1.6 / 1M = 1.6e-6 -> wait: test 1 input token = 4e-7 (<5e-7!)
                "reasoning_tokens": 0,
                "cached_input_tokens": 0,
                "cache_creation_tokens": 0,
                "cost": 0.0,
            },
        )
    # Use tiny token count directly verifying round_result=False preserves <5e-7 USD steps:
    task_micro = _make_codegen_task("deepseek", "deepseek-flash")
    for _ in range(100):
        telemetry_and_persistence.accumulate_usage(
            task_micro,
            {
                "input_tokens": 1,  # 1 * 0.4 / 1M = 4e-7 (< 5e-7 que redondearía a 0.0)
                "output_tokens": 0,
                "reasoning_tokens": 0,
                "cached_input_tokens": 0,
                "cache_creation_tokens": 0,
                "cost": 0.0,
            },
        )
    assert task_micro.accumulated_input_cost == pytest.approx(4e-5, abs=1e-7)


def test_unsaved_test_key_does_not_mutate_catalog_and_model_factory_thinking(monkeypatch):
    from app.modules.agents.common.model_factory import get_chat_model
    from app.modules.api_keys.service import ApiKeysService

    sync_calls = []
    monkeypatch.setattr(
        "app.modules.api_keys.service.ProviderCatalogService.sync_provider_models",
        lambda *a, **kw: sync_calls.append((a, kw)) or 0,
    )
    fake_resp = MagicMock(status_code=200)
    fake_resp.json.return_value = {"data": [{"id": "gpt-5.4"}]}
    monkeypatch.setattr("app.modules.api_keys.service.httpx.get", lambda *a, **kw: fake_resp)

    ok, _ = ApiKeysService().test_key("openai", "sk-test-unsaved")
    assert ok is True
    assert sync_calls == []

    # En get_chat_model, deepseek-reasoner habilita thinking
    captured = {}

    def fake_init(model, **kwargs):
        captured.update(kwargs)
        return MagicMock()

    get_chat_model.cache_clear()
    monkeypatch.setattr("app.modules.agents.common.model_factory.init_chat_model", fake_init)
    get_chat_model("deepseek", "deepseek-reasoner", "sk-ds")
    assert captured["extra_body"]["thinking"]["type"] == "enabled"


def test_sync_provider_catalog_from_saved_keys_updates_models(monkeypatch):
    import uuid

    from cryptography.fernet import Fernet

    from app.core.crypto import encrypt_keys
    from app.modules.api_keys.models import ApiKey
    from app.modules.api_keys.service import ApiKeysService

    monkeypatch.setattr("app.core.crypto.settings.encryption_key", Fernet.generate_key().decode())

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

    uid = uuid.uuid4()
    with db_session() as db:
        db.add(ApiKey(user_id=uid, encrypted_keys=encrypt_keys({"openai": "sk-existing"}, user_id=str(uid))))

    synced_calls = []

    def fake_test(provider, key, *, sync_catalog=True):
        synced_calls.append((provider, key, sync_catalog))
        return True, None

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr("app.modules.api_keys.service.get_sync_session", db_session)
    monkeypatch.setattr("app.modules.api_keys.service._validate_provider_api_key", fake_test)
    try:
        synced = ApiKeysService.sync_provider_catalog_from_saved_keys()
        assert synced == 1
        assert synced_calls == [("openai", "sk-existing", True)]
    finally:
        engine.dispose()


def test_opencode_dynamic_intersection_preserves_langchain_catalog_and_guards_code_slot(
    tmp_path, monkeypatch
):
    from fastapi import HTTPException

    from app.core.provider_catalog import (
        is_opencode_model_supported,
        opencode_default_model_for,
        opencode_models_for,
    )
    from app.modules.agents.config_service import AgentConfig, AgentConfigService
    from app.modules.api_keys.models import ApiKey
    from app.modules.codegen.templates import write_workspace

    models_dev_payload = {
        "openai": {
            "id": "openai",
            "models": {
                "gpt-5.4": {
                    "id": "gpt-5.4",
                    "tool_call": True,
                    "modalities": {"output": ["text"]},
                    "cost": {"input": 2.5, "output": 15.0},
                },
                "gpt-5.1": {
                    "id": "gpt-5.1",
                    "status": "deprecated",
                    "tool_call": True,
                    "modalities": {"output": ["text"]},
                    "cost": {"input": 1.25, "output": 10.0},
                },
                "gpt-image-1.5": {
                    "id": "gpt-image-1.5",
                    "tool_call": False,
                    "modalities": {"output": ["text", "image"]},
                },
                "gpt-text-only-no-tools": {
                    "id": "gpt-text-only-no-tools",
                    "tool_call": False,
                    "modalities": {"output": ["text"]},
                },
            },
        },
        "deepseek": {
            "id": "deepseek",
            "models": {
                "deepseek-flash": {
                    "id": "deepseek-flash",
                    "tool_call": True,
                    "modalities": {"output": ["text"]},
                    "cost": {"input": 0.15, "output": 0.6},
                }
            },
        },
    }

    opencode_caps = ModelsDevPricingSource.parse_opencode_models(models_dev_payload)
    assert opencode_caps["openai"] == frozenset({"gpt-5.4", "gpt-5.1"})
    assert opencode_caps["deepseek"] == frozenset({"deepseek-flash"})

    class _FakeSource:
        source_name = "models.dev"

        def fetch(self, *, etag=None, timeout=10.0):
            return PricingFetchResult(
                rates=ModelsDevPricingSource.parse_payload(models_dev_payload),
                etag='"etag-1"',
                opencode_models=opencode_caps,
                opencode_provider_blocks=ModelsDevPricingSource.extract_opencode_provider_blocks(
                    models_dev_payload
                ),
            )

    assert PricingCatalogService.refresh_if_needed(force=True, source=_FakeSource())

    # Al menos gpt-5.4 + gpt-5-chat-latest en DB del proveedor
    engine = create_engine("sqlite://")
    ProviderModel.__table__.create(engine)
    AgentConfig.__table__.create(engine)
    ApiKey.__table__.create(engine)

    @contextmanager
    def db_session():
        with Session(engine, expire_on_commit=False) as db:
            try:
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise

    with db_session() as db:
        db.add_all(
            [
                ProviderModel(provider="openai", model_id="gpt-5-chat-latest", display_name="gpt-5-chat-latest", is_active=True),
                ProviderModel(provider="openai", model_id="gpt-5.4", display_name="gpt-5.4", is_active=True),
                ProviderModel(provider="deepseek", model_id="deepseek-chat", display_name="deepseek-chat", is_active=True),
            ]
        )

    monkeypatch.setattr("app.core.catalog.service.get_sync_session", db_session)
    monkeypatch.setattr("app.modules.agents.config_service.get_sync_session", db_session)
    try:
        catalog = ProviderCatalogService.get_catalog()
        # LangChain conserva todos los modelos descubiertos del proveedor
        assert set(catalog["openai"]["models"]) == {"gpt-5-chat-latest", "gpt-5.4"}
        # OpenCode filtra dinámicamente con models.dev
        assert catalog["openai"]["opencode_models"] == ["gpt-5.4"]
        assert catalog["openai"]["opencode_default_model"] == "gpt-5.4"
        assert catalog["openai"]["model_details"]["gpt-5.4"]["opencode_supported"] is True
        assert catalog["openai"]["model_details"]["gpt-5-chat-latest"]["opencode_supported"] is False

        # DeepSeek alias conserva deepseek-chat en opencode_models
        assert opencode_models_for("deepseek") == ["deepseek-chat"]
        assert is_opencode_model_supported("deepseek", "deepseek-chat") is True
        assert opencode_default_model_for("openai") == "gpt-5.4"

        cfg_svc = AgentConfigService()
        uid = "a1111111-2222-3333-4444-555555555599"
        # En fase LangChain sí permite gpt-5-chat-latest
        assert cfg_svc.save(uid, "discovery.creator", "openai", "gpt-5-chat-latest")["status"] == "saved"
        # En slot code rechaza modelo no soportado por OpenCode
        with pytest.raises(HTTPException) as exc_info:
            cfg_svc.save(uid, "code", "openai", "gpt-5-chat-latest")
        assert exc_info.value.status_code == 400
        assert exc_info.value.detail == "opencode_unsupported_model"

        # En runtime Codegen hace fallback al modelo compatible si había uno obsoleto guardado
        with db_session() as db:
            db.add(
                AgentConfig(
                    user_id=__import__("uuid").UUID(uid),
                    slot_key="code",
                    provider="openai",
                    model="gpt-5-chat-latest",
                    system_prompt="",
                )
            )
        resolved_provider, resolved_model = technical_planning.resolve_code_agent_provider_and_model(
            uid, "proj-1", {"openai": "sk-test"}
        )
        assert resolved_provider == "openai"
        assert resolved_model == "gpt-5.4"

        # write_workspace siembra la caché viva de models.dev para OpenCode CLI
        ws = tmp_path / "ws"
        task = _make_codegen_task("openai", "gpt-5.4")
        write_workspace(ws, task, {"project": {}, "specs": {}})
        seeded_cache = ws / ".kosmo" / "opencode-home" / ".cache" / "opencode" / "models.json"
        assert seeded_cache.exists()
        assert "gpt-5.4" in seeded_cache.read_text(encoding="utf-8")
    finally:
        engine.dispose()


def test_models_dev_parses_temperature_unsupported_all_providers():
    from app.core.pricing.service import PricingCatalogService
    from app.core.pricing.sources.models_dev import ModelsDevPricingSource

    payload = {
        "anthropic": {
            "models": {
                "claude-haiku-5-5": {"temperature": False, "cost": {"input": 1, "output": 5}},
                "claude-sonnet-4-6": {"temperature": True, "cost": {"input": 3, "output": 15}},
            }
        },
        "openai": {
            "models": {
                "o3": {"temperature": False, "cost": {"input": 2, "output": 8}},
                "gpt-5.4": {"temperature": False, "cost": {"input": 2.5, "output": 15}},
                "gpt-4.1": {"temperature": True, "cost": {"input": 2, "output": 8}},
            }
        },
        "google": {
            "models": {
                "gemini-2.5-pro": {"temperature": False, "cost": {"input": 1.25, "output": 10}},
            }
        },
        "deepseek": {
            "models": {
                "deepseek-chat": {"temperature": True, "cost": {"input": 0.27, "output": 1.1}},
            }
        },
    }

    parsed = ModelsDevPricingSource.parse_temperature_unsupported(payload)
    assert parsed["anthropic"] == frozenset({"claude-haiku-5-5"})
    assert parsed["openai"] == frozenset({"o3", "gpt-5.4"})
    assert parsed["google"] == frozenset({"gemini-2.5-pro"})
    assert parsed["deepseek"] == frozenset()

    old_temp_cache = dict(PricingCatalogService._temperature_unsupported)
    try:
        PricingCatalogService._temperature_unsupported = dict(parsed)
        assert PricingCatalogService.supports_temperature("anthropic", "claude-haiku-5-5") is False
        assert PricingCatalogService.supports_temperature("anthropic", "claude-sonnet-4-6") is True
        assert PricingCatalogService.supports_temperature("google", "gemini-2.5-pro") is False
        assert PricingCatalogService.supports_temperature("deepseek", "deepseek-chat") is True
    finally:
        PricingCatalogService._temperature_unsupported = old_temp_cache


def test_model_factory_omits_temperature_and_self_heals_on_400(monkeypatch):
    from app.core.pricing.service import PricingCatalogService
    from app.modules.agents.common.model_factory import get_chat_model

    old_temp_cache = dict(PricingCatalogService._temperature_unsupported)
    init_calls: list[tuple[str, dict]] = []

    class _FakeLLM:
        def __init__(self, kwargs: dict):
            self.kwargs = kwargs

        def invoke(self, prompt, **kw):
            if "temperature" in self.kwargs or "temperature" in kw:
                raise RuntimeError(
                    "Error code: 400 - {'type': 'error', 'error': {'type': 'invalid_request_error', "
                    "'message': 'temperature: Extra inputs are not permitted'}}"
                )
            return f"ok:{prompt}"

        def with_structured_output(self, schema, **kw):
            parent = self

            class _Struct:
                def invoke(self, prompt, **call_kw):
                    if "temperature" in parent.kwargs or "temperature" in call_kw:
                        raise RuntimeError(
                            "Unsupported parameter: 'temperature' is not supported with this model."
                        )
                    return {"ok": True}

            return _Struct()

    def fake_init(model, **kwargs):
        init_calls.append((model, dict(kwargs)))
        return _FakeLLM(kwargs)

    try:
        monkeypatch.setattr("app.modules.agents.common.model_factory.init_chat_model", fake_init)
        PricingCatalogService._temperature_unsupported = {"anthropic": frozenset({"claude-haiku-5-5"})}
        get_chat_model.cache_clear()

        # 1) Si models.dev ya marca temperature:false, ni siquiera lo envía aunque el caller pida temperature=0.0
        preknown = get_chat_model("anthropic", "claude-haiku-5-5", "sk-ant", temperature=0.0)
        assert "temperature" not in init_calls[-1][1]
        assert preknown.invoke("hola") == "ok:hola"

        # 2) Modelo futuro no catalogado todavía: falla una vez con 400 y se auto-repara en runtime
        PricingCatalogService._temperature_unsupported = {}
        get_chat_model.cache_clear()
        init_calls.clear()

        future = get_chat_model("anthropic", "claude-future-9", "sk-ant", temperature=0.0)
        assert init_calls[0][1]["temperature"] == 0.0
        assert future.invoke("hola") == "ok:hola"
        assert "temperature" not in init_calls[1][1]
        assert PricingCatalogService.supports_temperature("anthropic", "claude-future-9") is False

        # Llamadas posteriores ya omiten temperature desde el inicio
        again = get_chat_model("anthropic", "claude-future-9", "sk-ant", temperature=0.0)
        assert "temperature" not in init_calls[-1][1]
        assert again.with_structured_output(dict).invoke("hola") == {"ok": True}

        # 3) Modelo razonador futuro por patrón (o9-mini) omite temperature sin ni siquiera requerir fallback
        openai_reasoning = get_chat_model("openai", "o9-mini", "sk-oai", temperature=0.2)
        assert "temperature" not in init_calls[-1][1]
        assert openai_reasoning.invoke("hola") == "ok:hola"

        # Structured output también se auto-repara si rechaza temperature en un nuevo modelo futuro no listado
        openai_future = get_chat_model("openai", "gpt-future", "sk-oai", temperature=0.2)
        assert openai_future.with_structured_output(dict).invoke("hola") == {"ok": True}
        assert PricingCatalogService.supports_temperature("openai", "gpt-future") is False

        # 4) Errores de autenticación (401) nunca se reintentan como parámetros rechazados
        class _AuthError(Exception):
            status_code = 401

        class _AuthLLM:
            def invoke(self, *a, **kw):
                raise _AuthError("401 invalid api key for temperature endpoint")

        monkeypatch.setattr("app.modules.agents.common.model_factory.init_chat_model", lambda *a, **kw: _AuthLLM())
        get_chat_model.cache_clear()
        with pytest.raises(_AuthError):
            get_chat_model("deepseek", "deepseek-chat", "sk-ds").invoke("hola")
    finally:
        PricingCatalogService._temperature_unsupported = old_temp_cache
        get_chat_model.cache_clear()


def test_static_check_treats_missing_tasks_traceability_as_warning_not_non_blocking(tmp_path, monkeypatch):
    import json

    from app.modules.codegen.technical_requirements import DOC_KEY as TECHNICAL_REQUIREMENTS_DOC_KEY

    ws = tmp_path / "ws"
    (ws / "src" / "backend" / "tests").mkdir(parents=True)
    test_file = ws / "src" / "backend" / "tests" / "test_auth.py"
    test_file.write_text(
        "def test_login():\n    resp_status = 200\n    assert resp_status == 200\n",
        encoding="utf-8",
    )

    tech = json.dumps(
        {
            "spec_id": "spec-1",
            "module_name": "auth",
            "requirements": [
                {
                    "id": "REQ-01",
                    "summary": "Login",
                    "expected_files": ["src/backend/tests/test_auth.py"],
                    "required_tests": ["test_login"],
                }
            ],
        }
    )
    from app.modules.codegen import verification_orchestrator

    monkeypatch.setattr(verification_orchestrator, "deploy_contract_fatal", lambda _ws: [])
    monkeypatch.setattr(verification_orchestrator, "deploy_contract_warnings", lambda _ws: [])

    # Sin plan de tareas backend: 'sin tarea asociada' es warning informativo, no hallazgo bloqueante
    task_no_tasks = _make_codegen_task("anthropic", "claude-haiku-5-5")
    task_no_tasks.workspace_dir = ws
    task_no_tasks.spec_id = "spec-1"
    task_no_tasks.spec_name = "Auth"
    task_no_tasks.documents = {
        "specs": {
            "spec-1": {
                "requirements": "REQ-01",
                TECHNICAL_REQUIREMENTS_DOC_KEY: tech,
                "tasks": "",
            }
        }
    }
    structural, non_blocking_issues, warnings = verification_orchestrator.collect_static_and_contract_issues(task_no_tasks)
    assert structural == []
    assert not any("sin tarea asociada" in a for a in non_blocking_issues)
    assert any("REQ-01: sin tarea asociada" in w for w in warnings)

    # Con plan de tareas existente que omitió REQ-01: sí se reporta como hallazgo no bloqueante al publicar
    task_with_tasks = _make_codegen_task("anthropic", "claude-haiku-5-5")
    task_with_tasks.workspace_dir = ws
    task_with_tasks.spec_id = "spec-1"
    task_with_tasks.spec_name = "Auth"
    task_with_tasks.documents = {
        "specs": {
            "spec-1": {
                "requirements": "REQ-01",
                TECHNICAL_REQUIREMENTS_DOC_KEY: tech,
                "tasks": "### T1: otra cosa\n- **Requisitos**: REQ-99\n",
            }
        }
    }
    _, non_blocking_with_tasks, _ = verification_orchestrator.collect_static_and_contract_issues(task_with_tasks)
    assert any("REQ-01: sin tarea asociada" in a for a in non_blocking_with_tasks)


def test_ensure_headless_tasks_uses_backup_model_when_primary_fails(monkeypatch):
    saved_docs: list[tuple[str, str, str, str | None]] = []
    calls: list[tuple[str, str]] = []

    monkeypatch.setattr(
        "app.modules.agents.tools._save_document",
        lambda project_id, doc_type, content, spec_id=None: saved_docs.append(
            (project_id, doc_type, content, spec_id)
        ),
    )
    monkeypatch.setattr(
        "app.modules.codegen.technical_planning.models_for",
        lambda p: ["claude-haiku-5-5", "claude-sonnet-4-5"] if p == "anthropic" else ["gpt-4.1"],
    )
    monkeypatch.setattr(
        "app.modules.agents.config_service.AgentConfigService.get_or_default",
        lambda self, uid, pid: {
            "requirements.creator": {"provider": "anthropic", "model": "claude-sonnet-4-5"},
            "overview.creator": {"provider": "openai", "model": "gpt-4.1"},
        },
    )

    valid_tasks = (
        "### T1: Implementar registro inicial\n"
        "- **Estado**: pending\n"
        "- **Requisitos**: REQ-01\n"
        "- **Archivos**: `src/backend/backend/auth/routes.py`\n"
        "- **Detalle**: Crear endpoint POST /api/v1/setup.\n"
    )

    def fake_plan(**kwargs):
        calls.append((kwargs["provider"], kwargs["model"]))
        if kwargs["model"] == "claude-haiku-5-5":
            return ""
        return valid_tasks

    monkeypatch.setattr(technical_planning, "generate_tasks_plan", fake_plan)
    monkeypatch.setattr("app.modules.codegen.technical_planning.validate_task_plan", lambda *a, **kw: [])

    docs = {
        "project": {"steering": ""},
        "specs": {
            "spec-1": {
                "requirements": "### Requisito 1: Setup\n**Objetivo:** setup",
                "overview": "Resumen",
            }
        },
    }
    technical_planning.ensure_headless_tasks(
        project_id="proj-1",
        user_id="user-1",
        spec_id="spec-1",
        spec_name="Auth",
        spec_description="",
        spec_dependencies=[],
        documents=docs,
        provider="anthropic",
        model="claude-haiku-5-5",
        api_keys={"anthropic": "sk-ant", "openai": "sk-oai"},
    )

    assert calls[:3] == [("anthropic", "claude-haiku-5-5")] * 3
    assert ("anthropic", "claude-sonnet-4-5") in calls
    assert all(p == "anthropic" for p, _ in calls)
    assert docs["specs"]["spec-1"]["tasks_valid"] is True
    assert "### T1:" in docs["specs"]["spec-1"]["tasks"]
    assert any(d[1] == "tasks" for d in saved_docs)


