"""Normalización y tratamiento de errores de proveedores LLM (OpenAI, DeepSeek, Google Gemini, Anthropic).

Transforma excepciones técnicas y volcados crudos de diccionarios/JSON en estructuras limpias,
clasificadas y amigables tanto en español como en inglés.
"""

from __future__ import annotations

import ast
import contextlib
import json
import logging
import re
from typing import Any

from app.core.catalog.service import ProviderCatalogService

logger = logging.getLogger("kosmo.llm_errors")

_PROVIDER_ALIASES: dict[str, str] = {
    "google_genai": "google",
}

_FALLBACK_PROVIDER_METADATA: dict[str, dict[str, str]] = {
    "openai": {
        "label": "OpenAI",
        "billing_url": "https://platform.openai.com/settings/organization/billing",
    },
    "deepseek": {
        "label": "DeepSeek",
        "billing_url": "https://platform.deepseek.com/top_up",
    },
    "anthropic": {
        "label": "Anthropic (Claude)",
        "billing_url": "https://console.anthropic.com/settings/plans",
    },
    "google": {
        "label": "Google (Gemini)",
        "billing_url": "https://aistudio.google.com",
    },
}


def _provider_metadata_map() -> dict[str, dict[str, str]]:
    """Lee etiquetas y URLs de facturación desde el catálogo canónico con respaldo seguro."""
    catalog = ProviderCatalogService.get_default_catalog()
    metadata: dict[str, dict[str, str]] = {}
    for provider_id, entry in catalog.items():
        if not bool(entry.get("is_llm", provider_id != "github")):
            continue
        metadata[provider_id] = {
            "label": str(entry.get("label") or provider_id),
            "billing_url": str(
                entry.get("billing_url")
                or _FALLBACK_PROVIDER_METADATA.get(provider_id, {}).get("billing_url", "")
            ),
        }
    return metadata or _FALLBACK_PROVIDER_METADATA


class LLMProviderError(RuntimeError):
    """Excepción estructurada para errores de proveedores LLM con información amigable y clasificada."""

    def __init__(self, payload: dict[str, Any]):
        self.payload = payload
        msg = payload.get("message") or payload.get("description_es") or "Error del proveedor de IA"
        super().__init__(msg)


def _detect_provider(provider_hint: str = "", text: str = "") -> tuple[str, str, str | None]:
    """Determina la clave canónica del proveedor, su etiqueta y su URL de facturación."""
    p_lower = (provider_hint or "").lower().strip()
    canonical = _PROVIDER_ALIASES.get(p_lower, p_lower)
    metadata = _provider_metadata_map()

    if not canonical:
        t_lower = text.lower()
        for candidate in metadata:
            if candidate in t_lower:
                canonical = candidate
                break
        if not canonical:
            if "claude" in t_lower:
                canonical = "anthropic"
            elif "gemini" in t_lower:
                canonical = "google"

    meta = metadata.get(canonical) or metadata.get(p_lower)
    if meta:
        return p_lower or canonical, meta["label"], meta["billing_url"] or None

    # Proveedor desconocido o genérico
    label = provider_hint.title() if provider_hint else "Proveedor de IA"
    return p_lower or "unknown", label, None


def _extract_status_code(text: str) -> int | None:
    """Extrae código de estado HTTP (p. ej. 429, 401, 402, 503)."""
    match = re.search(r"\b(?:Error code|status_code|HTTP|code)?[:\s]*([45]\d\d)\b", text, re.IGNORECASE)
    if match:
        try:
            return int(match.group(1))
        except ValueError:
            pass
    return None


def _extract_clean_text(raw_text: str) -> tuple[str, dict[str, Any] | None]:
    """
    Extrae el mensaje humano evitando diccionarios crudos de Python o volcados JSON.
    Retorna (clean_message, raw_dict_parsed).
    """
    if not raw_text:
        return "", None

    # 1. Buscar si hay estructura dict / JSON dentro del texto (ej. {'error': {...}})
    dict_match = re.search(r"(\{.*\})", raw_text, re.DOTALL)
    parsed_dict: dict[str, Any] | None = None
    extracted_msg = ""

    if dict_match:
        dict_str = dict_match.group(1)
        # Intentar JSON
        try:
            parsed_dict = json.loads(dict_str)
        except Exception:
            # Intentar literal de Python (comillas simples)
            try:
                val = ast.literal_eval(dict_str)
                if isinstance(val, dict):
                    parsed_dict = val
            except Exception:
                parsed_dict = None

    if parsed_dict and isinstance(parsed_dict, dict):
        # Casos comunes: {'error': {'message': '...', 'type': '...', 'code': '...'}}
        # o {'type': 'error', 'error': {'message': '...'}}
        err_obj = parsed_dict.get("error")
        if isinstance(err_obj, dict):
            extracted_msg = str(err_obj.get("message") or "")
        elif isinstance(err_obj, str):
            extracted_msg = err_obj
        elif "message" in parsed_dict:
            extracted_msg = str(parsed_dict["message"])

    # 2. Si es Google Gemini / gRPC: '429 Resource has been exhausted... [links { ... }] [reason: ...]'
    if not extracted_msg and ("[" in raw_text and "]" in raw_text):
        cleaned_grpc = re.sub(r"\[.*?\]", "", raw_text, flags=re.DOTALL).strip()
        # Eliminar prefijo de código 429/400
        cleaned_grpc = re.sub(r"^[45]\d\d\s*", "", cleaned_grpc).strip()
        if cleaned_grpc:
            extracted_msg = cleaned_grpc

    # 3. Si no se extrajo de dict, limpiar prefijos comunes
    if not extracted_msg:
        cleaned = raw_text
        # Quitar envoltorio 'Error al invocar el proveedor de IA (...): '
        cleaned = re.sub(r"^Error al invocar el proveedor de IA \([^)]+\):\s*", "", cleaned, flags=re.IGNORECASE)
        # Quitar 'Error code: 429 - '
        cleaned = re.sub(r"^Error code:\s*\d+\s*-\s*", "", cleaned, flags=re.IGNORECASE)
        # Si quedó un dict sin parsear, quitar llaves externas
        cleaned = re.sub(r"^\{.*\}$", "", cleaned, flags=re.DOTALL).strip() or cleaned
        extracted_msg = cleaned.strip()

    # Sanitizar comillas finales o saltos
    extracted_msg = extracted_msg.strip(" '\"\n\r")
    return extracted_msg, parsed_dict


def _extract_deprecated_model_id(raw_text: str) -> str:
    """Extrae el identificador del modelo cuando el proveedor lo incluye en el error."""
    if not raw_text:
        return ""
    patterns = (
        r"(?:the\s+)?model\s+[`'\"]([^`'\"\s]+)[`'\"]\s+(?:has been deprecated|is deprecated|does not exist|is not found|has been retired)",
        r"models/([a-z0-9._-]+)\s+is\s+not\s+found",
        r"model:\s*([a-z0-9._-]+)",
    )
    for pattern in patterns:
        match = re.search(pattern, raw_text, re.IGNORECASE)
        if match:
            return match.group(1).strip()
    return ""


_BALANCE_ERROR_PHRASES = (
    "insufficient_quota",
    "credit_balance_exhausted",
    "credit_balance_too_low",
    "credit balance is too low",
    "no credits remaining",
    "insufficient balance",
    "insufficient funds",
    "billing hard limit",
)
_AUTH_ERROR_PHRASES = (
    "invalid_api_key",
    "incorrect api key",
    "authentication fails",
    "invalid x-api-key",
    "api key not valid",
    "api_key_invalid",
    "unauthorized api key",
    "your api key has expired",
    "expired api key",
)
_MODEL_UNAVAILABLE_PHRASES = (
    "model_not_found",
    "has been deprecated",
    "is deprecated",
    "decommissioned",
    "has been retired",
    "is not found for api version",
    "model not found",
)


def is_insufficient_balance_error(searchable_text: str, status_code: int | None = None) -> bool:
    """Clasifica errores de saldo o cuota de facturación agotada."""
    text = (searchable_text or "").lower()
    return (
        status_code == 402
        or any(phrase in text for phrase in _BALANCE_ERROR_PHRASES)
        or ("quota" in text and "billing" in text)
        or ("exhausted" in text and "billing" in text)
    )


def is_invalid_api_key_error(
    searchable_text: str,
    status_code: int | None = None,
    *,
    include_forbidden: bool = True,
) -> bool:
    """Clasifica errores de credenciales o API key inválida/expirada."""
    text = (searchable_text or "").lower()
    forbidden_codes = (401, 403) if include_forbidden else (401,)
    if status_code in forbidden_codes or any(phrase in text for phrase in _AUTH_ERROR_PHRASES):
        return True
    if not include_forbidden and "invalid" in text and "api key" in text:
        return True
    return include_forbidden and ("permission denied" in text or "unauthorized" in text)


def is_model_unavailable_error(
    searchable_text: str,
    status_code: int | None = None,
    *,
    ignore_access_denied_does_not_exist: bool = False,
) -> bool:
    """Clasifica modelos retirados, deprecados o inexistentes."""
    text = (searchable_text or "").lower()
    if (
        status_code in (404, 410)
        or any(phrase in text for phrase in _MODEL_UNAVAILABLE_PHRASES)
        or ("deprecated" in text and "model" in text)
    ):
        return True
    if "does not exist" in text:
        if ignore_access_denied_does_not_exist:
            return "model" in text and "access" not in text
        return True
    return False


def normalize_llm_error(
    exc: Exception | str,
    provider: str = "",
    *,
    model_name: str = "",
) -> dict[str, Any]:
    """
    Normaliza una excepción o texto de error de un LLM en un diccionario estructurado
    con mensajes amigables y bilingües, sin cadenas crudas de diccionarios.
    """
    if isinstance(exc, LLMProviderError):
        return exc.payload

    raw_str = str(exc) if exc is not None else ""
    status_code = _extract_status_code(raw_str)
    canonical_provider, provider_label, billing_url = _detect_provider(provider, raw_str)
    clean_msg, parsed_dict = _extract_clean_text(raw_str)

    # Texto para análisis de clasificación
    searchable = f"{raw_str} {clean_msg}".lower()
    if parsed_dict:
        searchable += f" {json.dumps(parsed_dict)}".lower()

    # Clasificación del error
    code = "unknown_error"

    # 1. Saldo / Créditos insuficientes (Prioridad alta)
    if is_insufficient_balance_error(searchable, status_code):
        code = "insufficient_balance"

    # 2. Rate Limit (solicitudes/tokens por minuto)
    elif (
        status_code == 429
        or "rate_limit_exceeded" in searchable
        or "rate_limit_error" in searchable
        or "rate limit reached" in searchable
        or "rate limit" in searchable
        or "too many requests" in searchable
        or "requests per minute" in searchable
        or "tokens per minute" in searchable
        or "resource has been exhausted" in searchable
        or "tpm" in searchable
        or "rpm" in searchable
    ):
        code = "rate_limit"

    # 3. Credenciales / API Key inválida
    elif is_invalid_api_key_error(searchable, status_code, include_forbidden=True):
        code = "invalid_key"

    # 4. Modelo no encontrado o deprecado
    elif is_model_unavailable_error(searchable, status_code, ignore_access_denied_does_not_exist=False):
        code = "model_not_found"
        is_access_issue = any(
            token in searchable
            for token in ("does not have access", "permission", "not authorized", "for your tier")
        )
        is_global_deprecation = not is_access_issue and (
            "has been deprecated" in searchable
            or "is deprecated" in searchable
            or ("deprecated" in searchable and "model" in searchable)
            or "decommissioned" in searchable
            or "has been retired" in searchable
            or "is not found for api version" in searchable
            or "model_not_found" in searchable
            or "does not exist" in searchable
        )
        resolved_model_name = (model_name or _extract_deprecated_model_id(raw_str)).strip()
        if (
            is_global_deprecation
            and resolved_model_name
            and canonical_provider in ("openai", "google", "anthropic", "deepseek")
        ):
            with contextlib.suppress(Exception):
                from app.core.provider_catalog import deactivate_model

                deactivate_model(canonical_provider, resolved_model_name)

    # 5. Ventana de contexto excedida
    elif (
        "context_length_exceeded" in searchable
        or "maximum context length" in searchable
        or "prompt is too long" in searchable
        or "tokens exceed" in searchable
    ):
        code = "context_length_exceeded"

    # 6. Filtros de contenido / seguridad
    elif (
        "content_filter" in searchable
        or "blocked due to safety" in searchable
        or ("safety" in searchable and "candidate was blocked" in searchable)
    ):
        code = "content_filter"

    # 7. Red / Timeout real (no confundir con TypeErrors que mencionen 'timeout' como argumento)
    elif (
        not isinstance(exc, (TypeError, AttributeError, NameError, KeyError, IndexError, SyntaxError))
        and (
            isinstance(exc, TimeoutError)
            or "connecterror" in searchable
            or "timed out" in searchable
            or "read timeout" in searchable
            or "connect timeout" in searchable
            or "connection reset" in searchable
            or "remotedisconnected" in searchable
            or "name or service not known" in searchable
            or ("timeout" in searchable and "argument" not in searchable and "parameter" not in searchable)
        )
    ):
        code = "network_error"

    # 8. Servidor del proveedor caído / sobrecargado
    elif (
        status_code in (500, 502, 503, 504)
        or "overloaded" in searchable
        or "bad gateway" in searchable
        or "service unavailable" in searchable
        or "internal server error" in searchable
    ):
        code = "provider_unavailable"



    # Generación de títulos y descripciones amigables
    if code == "insufficient_balance":
        title_es = "Saldo o créditos agotados"
        title_en = "Insufficient balance or credits"
        desc_es = (
            f"Tu cuenta de {provider_label} no tiene saldo o créditos suficientes para completar la generación. "
            "Por favor recarga tu saldo en el portal de facturación o configura otra API Key para continuar."
        )
        desc_en = (
            f"Your {provider_label} account has run out of balance or credits. "
            "Please add credits at the billing portal or configure another API Key to continue."
        )
    elif code == "rate_limit":
        title_es = "Límite de solicitudes alcanzado"
        title_en = "Rate limit reached"
        desc_es = (
            f"Has alcanzado el límite de solicitudes por minuto (Rate Limit) de {provider_label}. "
            "Por favor espera unos instantes antes de volver a intentar."
        )
        desc_en = (
            f"You have reached the requests-per-minute limit for {provider_label}. "
            "Please wait a moment before trying again."
        )
    elif code == "invalid_key":
        title_es = "API Key inválida o no autorizada"
        title_en = "Invalid or unauthorized API Key"
        desc_es = (
            f"La clave de API proporcionada para {provider_label} es incorrecta o no tiene los permisos requeridos. "
            "Por favor verifica tu API Key en la sección de configuración."
        )
        desc_en = (
            f"The provided API Key for {provider_label} is incorrect or lacks required permissions. "
            "Please check your API Key in the settings."
        )
    elif code == "model_not_found":
        title_es = "Modelo no disponible"
        title_en = "Model unavailable"
        desc_es = (
            f"El modelo seleccionado no está disponible en tu cuenta de {provider_label}. "
            "Verifica la configuración del agente o selecciona otro modelo."
        )
        desc_en = (
            f"The selected model is not available for your {provider_label} account. "
            "Check the agent configuration or select another model."
        )
    elif code == "context_length_exceeded":
        title_es = "Límite de tokens excedido"
        title_en = "Context length exceeded"
        desc_es = (
            f"El documento o contexto supera el límite máximo permitido por {provider_label}. "
            "Intenta reducir el alcance de la especificación o dividir el módulo."
        )
        desc_en = (
            f"The document or context exceeds the maximum allowed limit for {provider_label}. "
            "Try reducing the specification scope or splitting the module."
        )
    elif code == "content_filter":
        title_es = "Filtro de seguridad activado"
        title_en = "Safety filter triggered"
        desc_es = (
            f"La solicitud fue bloqueada por los filtros de moderación o seguridad de {provider_label}."
        )
        desc_en = (
            f"The request was blocked by safety or moderation filters of {provider_label}."
        )
    elif code == "network_error":
        title_es = "Error de conexión"
        title_en = "Connection error"
        desc_es = (
            f"No fue posible establecer conexión con los servidores de {provider_label}. "
            "Revisa tu conexión a internet o VPN."
        )
        desc_en = (
            f"Could not connect to {provider_label} servers. Please check your internet connection or VPN."
        )
    elif code == "provider_unavailable":
        title_es = "Proveedor temporalmente no disponible"
        title_en = "Provider temporarily unavailable"
        desc_es = (
            f"Los servidores de {provider_label} están experimentando alta saturación o mantenimiento. "
            "Intenta de nuevo en unos momentos."
        )
        desc_en = (
            f"The {provider_label} servers are experiencing high traffic or maintenance. "
            "Please try again shortly."
        )
    else:
        title_es = "Error de generación"
        title_en = "Generation error"
        desc_es = f"Ocurrió un error al invocar {provider_label}."
        desc_en = f"An error occurred while calling {provider_label}."

    # Si clean_msg sigue pareciendo un diccionario crudo, descartarlo para no ensuciar la UI
    if clean_msg.startswith("{") and clean_msg.endswith("}"):
        clean_msg = ""
    if clean_msg:
        from app.core.crypto import redact_secrets

        clean_msg = redact_secrets(clean_msg)

    return {
        "code": code,
        "provider": canonical_provider,
        "provider_label": provider_label,
        "status_code": status_code,
        "billing_url": billing_url if code == "insufficient_balance" else None,
        "title_es": title_es,
        "title_en": title_en,
        "description_es": desc_es,
        "description_en": desc_en,
        "technical_detail": clean_msg or None,
        # 'message' fallback por retrocompatibilidad
        "message": desc_es,
    }
