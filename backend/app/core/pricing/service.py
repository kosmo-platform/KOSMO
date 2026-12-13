"""Servicio único de tarifas LLM (caché L1 RAM + caché L2 PostgreSQL + fallback estático)."""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from collections.abc import Iterable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.config import settings
from app.core.pricing.base_source import BasePricingSource
from app.core.pricing.models import ModelPricingRate
from app.core.pricing.schemas import CostTier, ModelRate
from app.core.pricing.sources.models_dev import (
    ModelsDevPricingSource,
    sanitize_opencode_provider_blocks,
)
from app.core.pricing.sources.static_fallback import StaticFallbackSource
from app.db.session import get_sync_session

logger = logging.getLogger(__name__)
_DEFAULT_GET_SYNC_SESSION = get_sync_session

_CANONICAL_ALIASES: dict[str, dict[str, str]] = {
    "deepseek": {
        "deepseek-chat": "deepseek-flash",
        "deepseek-v4-flash": "deepseek-flash",
        "deepseek-reasoner": "deepseek-v4-pro",
        "deepseek-r1": "deepseek-v4-pro",
    },
}

_ERROR_COOLDOWN_SECONDS = 300.0
_MISS_COOLDOWN_SECONDS = 300.0


def _is_test_environment() -> bool:
    return bool(os.environ.get("PYTEST_CURRENT_TEST"))


def _allow_l2_db() -> bool:
    """En pytest solo accede a L2 si get_sync_session fue explícitamente inyectado."""
    return not _is_test_environment() or get_sync_session is not _DEFAULT_GET_SYNC_SESSION


def _canonical_provider(provider: str) -> str:
    p = (provider or "").strip().lower()
    return "google" if p == "google_genai" else p


def _matches_with_boundary(candidate: str, target: str) -> bool:
    """Evita colisiones falsas como `gpt-4` contra `gpt-4o` sin separador."""
    if candidate == target:
        return True
    if target.startswith(candidate):
        next_ch = target[len(candidate)]
        return next_ch in ("-", ".", "_", ":")
    if candidate.startswith(target):
        next_ch = candidate[len(target)]
        return next_ch in ("-", ".", "_", ":")
    return False


class PricingCatalogService:
    """Single Source of Truth de tarifas USD por modelo para fases SDD, chat y codegen."""

    _lock = threading.RLock()
    _refresh_lock = threading.Lock()
    _l2_loaded: bool = False
    _dynamic_rates: ClassVar[dict[str, dict[str, ModelRate]]] = {}
    _opencode_models: ClassVar[dict[str, frozenset[str]]] = {}
    _opencode_provider_blocks: ClassVar[dict[str, Any]] = {}
    _temperature_unsupported: ClassVar[dict[str, set[str]]] = {}
    _code_limited_models: ClassVar[dict[str, set[str]]] = {}
    _opencode_synced: bool = False
    _static_cache: dict[str, dict[str, ModelRate]] | None = None
    _etag: str | None = None
    _last_synced_utc: datetime | None = None
    _last_error_mono: float | None = None
    _last_miss_refresh_mono: float | None = None

    @staticmethod
    def _opencode_disk_cache_path() -> Path:
        return Path(tempfile.gettempdir()) / "kosmo_models_dev_opencode_cache.json"

    @classmethod
    def _load_opencode_disk_cache(cls) -> None:
        if _is_test_environment():
            return
        cache_path = cls._opencode_disk_cache_path()
        try:
            if not cache_path.exists():
                return
            data = json.loads(cache_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return
            is_current_cache_version = data.get("cache_version") == 2
            raw_models = data.get("opencode_models") if is_current_cache_version else None
            parsed_models: dict[str, frozenset[str]] = {}
            if isinstance(raw_models, dict):
                for prov, items in raw_models.items():
                    if isinstance(prov, str) and isinstance(items, list):
                        parsed_models[prov.lower()] = frozenset(
                            str(x).strip().lower() for x in items if str(x).strip()
                        )
            raw_blocks = data.get("provider_blocks")
            parsed_blocks = raw_blocks if isinstance(raw_blocks, dict) else {}
            raw_temp_off = data.get("temperature_unsupported")
            parsed_temp_off: dict[str, set[str]] = {}
            if isinstance(raw_temp_off, dict):
                for prov, items in raw_temp_off.items():
                    if isinstance(prov, str) and isinstance(items, list):
                        parsed_temp_off[prov.lower()] = {
                            str(x).strip().lower() for x in items if str(x).strip()
                        }
            raw_code_limited = data.get("code_limited")
            parsed_code_limited: dict[str, set[str]] = {}
            if isinstance(raw_code_limited, dict):
                for prov, items in raw_code_limited.items():
                    if isinstance(prov, str) and isinstance(items, list):
                        parsed_code_limited[prov.lower()] = {
                            str(x).strip().lower() for x in items if str(x).strip()
                        }
            if parsed_models or parsed_temp_off or parsed_code_limited:
                with cls._lock:
                    if parsed_models and not cls._opencode_models:
                        cls._opencode_models = parsed_models
                    if not cls._opencode_provider_blocks and parsed_blocks:
                        cls._opencode_provider_blocks = parsed_blocks
                    for prov, items in parsed_temp_off.items():
                        cls._temperature_unsupported.setdefault(prov, set()).update(items)
                    for prov, items in parsed_code_limited.items():
                        cls._code_limited_models.setdefault(prov, set()).update(items)
        except Exception as exc:
            logger.debug("[pricing] Lectura caché disco OpenCode omitida: %s", exc)

    @classmethod
    def _persist_opencode_disk_cache(
        cls,
        opencode_models: dict[str, frozenset[str]],
        provider_blocks: dict[str, Any] | None,
        temperature_unsupported: dict[str, set[str]] | None = None,
        code_limited: dict[str, set[str]] | None = None,
    ) -> None:
        if (
            _is_test_environment()
            or (not opencode_models and not temperature_unsupported and not code_limited)
        ):
            return
        cache_path = cls._opencode_disk_cache_path()
        try:
            payload = {
                "cache_version": 2,
                "opencode_models": {p: sorted(ids) for p, ids in opencode_models.items()},
                "provider_blocks": provider_blocks or {},
                "temperature_unsupported": {
                    p: sorted(ids) for p, ids in (temperature_unsupported or {}).items()
                },
                "code_limited": {
                    p: sorted(ids) for p, ids in (code_limited or {}).items()
                },
            }
            tmp_path = cache_path.with_suffix(".tmp")
            tmp_path.write_text(json.dumps(payload), encoding="utf-8")
            tmp_path.replace(cache_path)
        except Exception as exc:
            logger.debug("[pricing] Escritura caché disco OpenCode omitida: %s", exc)

    @classmethod
    def _static_rates(cls) -> dict[str, dict[str, ModelRate]]:
        if cls._static_cache is None:
            cls._static_cache = StaticFallbackSource().fetch().rates
        return cls._static_cache

    @classmethod
    def reset_cache(cls) -> None:
        """Limpia la caché L1 en memoria (útil en tests deterministas)."""
        with cls._lock:
            cls._l2_loaded = False
            cls._dynamic_rates = {}
            cls._opencode_models = {}
            cls._opencode_provider_blocks = {}
            cls._temperature_unsupported = {}
            cls._code_limited_models = {}
            cls._opencode_synced = False
            cls._static_cache = None
            cls._etag = None
            cls._last_synced_utc = None
            cls._last_error_mono = None
            cls._last_miss_refresh_mono = None

    @classmethod
    def _load_l2_once(cls) -> None:
        with cls._lock:
            if cls._l2_loaded:
                return
        if not _allow_l2_db():
            return

        loaded: dict[str, dict[str, ModelRate]] = {}
        latest_etag: str | None = None
        latest_sync: datetime | None = None
        try:
            with get_sync_session() as session:
                rows = session.scalars(
                    select(ModelPricingRate).order_by(ModelPricingRate.synced_at.asc())
                ).all()
                for row in rows:
                    canonical_provider = _canonical_provider(getattr(row, "provider", ""))
                    model_id = str(getattr(row, "model_id", "") or "").strip().lower()
                    if not canonical_provider or not model_id:
                        continue
                    tiers_list: list[CostTier] = []
                    raw_tiers = getattr(row, "context_tiers_json", None) or []
                    if isinstance(raw_tiers, list):
                        for item in raw_tiers:
                            if isinstance(item, dict):
                                parsed_tier = CostTier.from_dict(item)
                                if parsed_tier is not None:
                                    tiers_list.append(parsed_tier)
                    tiers_list.sort(key=lambda tier: tier.min_input_tokens)
                    rate = ModelRate(
                        provider=canonical_provider,
                        model_id=model_id,
                        input_price=float(row.input_price),
                        output_price=float(row.output_price),
                        cached_input_price=float(row.cached_input_price),
                        cache_write_price=float(row.cache_write_price),
                        reasoning_price=(
                            float(row.reasoning_price) if row.reasoning_price is not None else None
                        ),
                        context_window=row.context_window,
                        max_output_tokens=row.max_output_tokens,
                        context_tiers=tuple(tiers_list),
                        source=str(row.source or "models.dev"),
                        source_url=str(row.source_url or ""),
                        verified_at=str(row.verified_at or ""),
                    )
                    loaded.setdefault(canonical_provider, {})[model_id] = rate
                    if getattr(row, "etag", None):
                        latest_etag = str(row.etag)
                    synced = getattr(row, "synced_at", None)
                    if isinstance(synced, datetime) and (latest_sync is None or synced > latest_sync):
                        latest_sync = synced
        except Exception as exc:
            logger.debug("[pricing] Lectura L2 omitida (BD no lista o mock de test): %s", exc)
            return

        with cls._lock:
            cls._l2_loaded = True
            if loaded:
                cls._dynamic_rates = loaded
                if latest_etag:
                    cls._etag = latest_etag
                if latest_sync is not None:
                    cls._last_synced_utc = (
                        latest_sync if latest_sync.tzinfo is not None else latest_sync.replace(tzinfo=UTC)
                    )
        cls._load_opencode_disk_cache()

    @classmethod
    def _persist_l2(
        cls,
        rates: dict[str, dict[str, ModelRate]],
        etag: str | None,
        synced_at: datetime,
    ) -> None:
        if not _allow_l2_db():
            return
        try:
            with get_sync_session() as session:
                dialect_name = session.bind.dialect.name if session.bind else "postgresql"
                for provider, models in rates.items():
                    for model_id, rate in models.items():
                        payload: dict[str, Any] = {
                            "provider": provider,
                            "model_id": model_id,
                            "input_price": Decimal(str(rate.input_price)),
                            "output_price": Decimal(str(rate.output_price)),
                            "cached_input_price": Decimal(str(rate.cached_input_price)),
                            "cache_write_price": Decimal(str(rate.cache_write_price)),
                            "reasoning_price": (
                                Decimal(str(rate.reasoning_price))
                                if rate.reasoning_price is not None
                                else None
                            ),
                            "context_window": rate.context_window,
                            "max_output_tokens": rate.max_output_tokens,
                            "context_tiers_json": [t.to_dict() for t in rate.context_tiers],
                            "source": rate.source,
                            "source_url": rate.source_url,
                            "etag": etag,
                            "verified_at": rate.verified_at,
                            "synced_at": synced_at,
                        }
                        update_fields = {k: v for k, v in payload.items() if k not in ("provider", "model_id")}
                        if dialect_name == "postgresql":
                            stmt = (
                                pg_insert(ModelPricingRate)
                                .values(**payload)
                                .on_conflict_do_update(
                                    constraint="uq_model_pricing_rate",
                                    set_=update_fields,
                                )
                            )
                        else:
                            stmt = (
                                sqlite_insert(ModelPricingRate)
                                .values(**payload)
                                .on_conflict_do_update(
                                    index_elements=["provider", "model_id"],
                                    set_=update_fields,
                                )
                            )
                        session.execute(stmt)
                session.commit()
        except Exception as exc:
            logger.debug("[pricing] No se pudo persistir caché L2 en BD: %s", exc)

    @classmethod
    def _merged_rates_for(cls, provider: str) -> dict[str, ModelRate]:
        p = _canonical_provider(provider)
        static_map = cls._static_rates().get(p, {})
        with cls._lock:
            dynamic_map = cls._dynamic_rates.get(p, {})
            if not dynamic_map:
                return dict(static_map)
            merged = dict(static_map)
            merged.update(dynamic_map)
            for alias, target in _CANONICAL_ALIASES.get(p, {}).items():
                if target in dynamic_map and alias not in dynamic_map:
                    merged[alias] = dynamic_map[target]
            return merged

    @classmethod
    def _lookup_in_map(cls, provider: str, models_map: dict[str, ModelRate], model: str) -> ModelRate | None:
        if not models_map or not model:
            return None
        requested = model.strip().lower()
        if "/" in requested:
            requested = requested.split("/", 1)[-1].strip()
        if not requested:
            return None

        if requested in models_map:
            return models_map[requested]

        canonical_target = _CANONICAL_ALIASES.get(provider, {}).get(requested)
        if canonical_target and canonical_target in models_map:
            return models_map[canonical_target]

        candidates = [
            (name, rate)
            for name, rate in models_map.items()
            if _matches_with_boundary(name, requested)
        ]
        if candidates:
            return max(
                candidates,
                key=lambda item: (requested.startswith(item[0]), len(item[0]), item[0]),
            )[1]
        return None

    @classmethod
    def _ttl_expired(cls) -> bool:
        with cls._lock:
            if cls._last_synced_utc is None:
                return True
            age_seconds = (datetime.now(UTC) - cls._last_synced_utc).total_seconds()
            return age_seconds >= max(60, settings.pricing_cache_ttl_seconds)

    @classmethod
    def get_rate(
        cls,
        provider: str,
        model: str,
        *,
        allow_miss_refresh: bool = False,
    ) -> ModelRate | None:
        """Resuelve la tarifa USD de `(provider, model)` sin bloquear el flujo crítico."""
        p = _canonical_provider(provider)
        if not p or not (model or "").strip():
            return None

        cls._load_l2_once()
        merged = cls._merged_rates_for(p)
        hit = cls._lookup_in_map(p, merged, model)

        # Si hay una única instancia con dynamic_rates todavía sin cargar y está permitido, refrescar.
        if (
            hit is None
            and allow_miss_refresh
            and settings.pricing_sync_enabled
            and not _is_test_environment()
        ):
            now = time.monotonic()
            with cls._lock:
                can_try = (
                    cls._last_miss_refresh_mono is None
                    or (now - cls._last_miss_refresh_mono) >= _MISS_COOLDOWN_SECONDS
                )
            if can_try and not cls._refresh_lock.locked():
                with cls._lock:
                    cls._last_miss_refresh_mono = now
                cls.refresh_if_needed(force=True)
                hit = cls._lookup_in_map(p, cls._merged_rates_for(p), model)

        return hit

    @classmethod
    def opencode_models_for(cls, provider: str) -> frozenset[str] | None:
        """Devuelve el conjunto dinámico de IDs compatibles con OpenCode para `provider`, o `None` si no hay feed."""
        p = _canonical_provider(provider)
        if not p:
            return None
        cls._load_l2_once()
        with cls._lock:
            if p not in cls._opencode_models:
                return None
            return cls._opencode_models[p]

    @classmethod
    def is_opencode_supported(cls, provider: str, model: str) -> bool:
        """Indica si `(provider, model)` está soportado por OpenCode según el feed vivo (`models.dev`).

        Si aún no se ha sincronizado ningún feed de capacidades OpenCode para el proveedor, degrada a `True`
        para no bloquear arranques offline ni pruebas unitarias sin red.
        """
        p = _canonical_provider(provider)
        requested = (model or "").strip().lower()
        if "/" in requested:
            requested = requested.split("/", 1)[-1].strip()
        if not p or not requested:
            return False
        supported = cls.opencode_models_for(p)
        if supported is None:
            return True
        if requested in supported:
            return True
        canonical_target = _CANONICAL_ALIASES.get(p, {}).get(requested)
        return bool(canonical_target and canonical_target in supported)

    @classmethod
    def get_opencode_models_cache_json(cls) -> str | None:
        """Serializa los bloques de proveedor de `models.dev` para sembrar la caché de OpenCode CLI."""
        cls._load_l2_once()
        with cls._lock:
            if not cls._opencode_provider_blocks:
                return None
            return json.dumps(
                sanitize_opencode_provider_blocks(cls._opencode_provider_blocks),
                ensure_ascii=False,
            )

    @classmethod
    def supports_temperature(cls, provider: str, model: str) -> bool:
        """Indica si el modelo admite `temperature` según `models.dev` y aprendizaje en runtime."""
        p = _canonical_provider(provider)
        requested = (model or "").strip().lower()
        if "/" in requested:
            requested = requested.split("/", 1)[-1].strip()
        if not p or not requested:
            return True
        cls._load_l2_once()
        with cls._lock:
            disabled = cls._temperature_unsupported.get(p)
            if not disabled:
                return True
            if requested in disabled:
                return False
            canonical_target = _CANONICAL_ALIASES.get(p, {}).get(requested)
            return not (canonical_target and canonical_target in disabled)

    @classmethod
    def mark_temperature_unsupported(cls, provider: str, model: str) -> None:
        """Registra dinámicamente en caché L1/disco un modelo que rechazó `temperature` en vivo."""
        p = _canonical_provider(provider)
        requested = (model or "").strip().lower()
        if "/" in requested:
            requested = requested.split("/", 1)[-1].strip()
        if not p or not requested:
            return
        with cls._lock:
            cls._temperature_unsupported.setdefault(p, set()).add(requested)
            snapshot_models = dict(cls._opencode_models)
            snapshot_blocks = dict(cls._opencode_provider_blocks)
            snapshot_temp = {k: set(v) for k, v in cls._temperature_unsupported.items()}
            snapshot_limited = {k: set(v) for k, v in cls._code_limited_models.items()}
        cls._persist_opencode_disk_cache(snapshot_models, snapshot_blocks, snapshot_temp, snapshot_limited)

    @classmethod
    def is_code_limited(cls, provider: str, model: str) -> bool:
        """Indica si el modelo acumuló rechazos o bloqueos de implementación en OpenCode."""
        p = _canonical_provider(provider)
        requested = (model or "").strip().lower()
        if "/" in requested:
            requested = requested.split("/", 1)[-1].strip()
        if not p or not requested:
            return False
        cls._load_l2_once()
        with cls._lock:
            limited = cls._code_limited_models.get(p)
            if not limited:
                return False
            if requested in limited:
                return True
            canonical_target = _CANONICAL_ALIASES.get(p, {}).get(requested)
            return bool(canonical_target and canonical_target in limited)

    @classmethod
    def mark_code_limited(cls, provider: str, model: str) -> None:
        """Marca un modelo en L1/disco como limitado para codegen tras rechazos en vivo."""
        p = _canonical_provider(provider)
        requested = (model or "").strip().lower()
        if "/" in requested:
            requested = requested.split("/", 1)[-1].strip()
        if not p or not requested:
            return
        with cls._lock:
            cls._code_limited_models.setdefault(p, set()).add(requested)
            snapshot_models = dict(cls._opencode_models)
            snapshot_blocks = dict(cls._opencode_provider_blocks)
            snapshot_temp = {k: set(v) for k, v in cls._temperature_unsupported.items()}
            snapshot_limited = {k: set(v) for k, v in cls._code_limited_models.items()}
        cls._persist_opencode_disk_cache(snapshot_models, snapshot_blocks, snapshot_temp, snapshot_limited)

    @classmethod
    def refresh_if_needed(
        cls,
        *,
        force: bool = False,
        missing_models: Iterable[tuple[str, str]] | None = None,
        source: BasePricingSource | None = None,
    ) -> bool:
        """Actualiza tarifas desde `models.dev` si venció el TTL o hay modelos sin tarifa."""
        if not settings.pricing_sync_enabled and source is None:
            return False

        cls._load_l2_once()
        with cls._lock:
            missing_opencode_feed = (
                (not cls._opencode_models or not cls._temperature_unsupported)
                and not cls._opencode_synced
                and not _is_test_environment()
                and source is None
            )
        needs_sync = force or cls._ttl_expired() or missing_opencode_feed
        if not needs_sync and missing_models:
            for provider_name, model_name in missing_models:
                canonical_provider = _canonical_provider(provider_name)
                if cls._lookup_in_map(
                    canonical_provider, cls._merged_rates_for(canonical_provider), model_name
                ) is None:
                    needs_sync = True
                    break

        if not needs_sync:
            return False

        now_mono = time.monotonic()
        with cls._lock:
            if (
                not force
                and cls._last_error_mono is not None
                and (now_mono - cls._last_error_mono) < _ERROR_COOLDOWN_SECONDS
            ):
                return False

        if not cls._refresh_lock.acquire(blocking=False):
            return False

        try:
            active_source = source or ModelsDevPricingSource()
            with cls._lock:
                bypass_etag = force or (
                    (not cls._opencode_models or not cls._temperature_unsupported)
                    and not cls._opencode_synced
                    and not _is_test_environment()
                    and source is None
                )
                etag = None if bypass_etag else cls._etag
            result = active_source.fetch(
                etag=etag,
                timeout=max(1.0, settings.pricing_request_timeout_seconds),
            )
            now_dt = datetime.now(UTC)

            if result.not_modified:
                with cls._lock:
                    cls._last_synced_utc = now_dt
                    cls._last_error_mono = None
                    cls._opencode_synced = True
                if _allow_l2_db():
                    try:
                        with get_sync_session() as session:
                            session.execute(update(ModelPricingRate).values(synced_at=now_dt))
                            session.commit()
                    except Exception:
                        pass
                return True

            total = sum(len(v) for v in result.rates.values()) if result.rates else 0
            if total > 0 or result.opencode_models or result.temperature_unsupported:
                with cls._lock:
                    if total > 0:
                        cls._dynamic_rates = result.rates
                    if result.opencode_models:
                        cls._opencode_models = result.opencode_models
                    if result.opencode_provider_blocks:
                        cls._opencode_provider_blocks = result.opencode_provider_blocks
                    if result.temperature_unsupported:
                        for prov, disabled_ids in result.temperature_unsupported.items():
                            cls._temperature_unsupported[prov] = set(disabled_ids)
                    cls._etag = result.etag
                    cls._last_synced_utc = now_dt
                    cls._last_error_mono = None
                    cls._opencode_synced = True
                    temp_snapshot = {k: set(v) for k, v in cls._temperature_unsupported.items()}
                    limited_snapshot = {k: set(v) for k, v in cls._code_limited_models.items()}
                if total > 0:
                    cls._persist_l2(result.rates, result.etag, now_dt)
                if result.opencode_models or result.temperature_unsupported or limited_snapshot:
                    cls._persist_opencode_disk_cache(
                        result.opencode_models or cls._opencode_models,
                        result.opencode_provider_blocks or cls._opencode_provider_blocks,
                        temp_snapshot,
                        limited_snapshot,
                    )
                logger.info("[pricing] Tarifas sincronizadas (%d modelos desde %s)", total, active_source.source_name)
                return True

            with cls._lock:
                cls._last_error_mono = time.monotonic()
            logger.warning("[pricing] Respuesta vacía o sin tarifas válidas desde %s", active_source.source_name)
            return False
        except Exception as exc:
            with cls._lock:
                cls._last_error_mono = time.monotonic()
            logger.warning("[pricing] Error refrescando catálogo dinámico (usando caché/fallback): %s", exc)
            return False
        finally:
            cls._refresh_lock.release()

    @classmethod
    def warm_cache_async(cls, on_ready: Any = None) -> None:
        """Calienta caché L1/L2 en segundo plano al arrancar sin bloquear la API."""
        if not settings.pricing_sync_enabled or _is_test_environment():
            return

        def _worker() -> None:
            cls._load_l2_once()
            cls.refresh_if_needed(force=False)
            if callable(on_ready):
                try:
                    on_ready()
                except Exception as exc:
                    logger.debug("[pricing] Error en callback post-warmup: %s", exc)

        threading.Thread(target=_worker, name="kosmo-pricing-warmup", daemon=True).start()
