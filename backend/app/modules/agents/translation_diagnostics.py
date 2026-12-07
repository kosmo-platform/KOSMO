"""Safe translation errors. Never expose provider exception text or document content."""

import re

TRANSLATION_CODES = {
    "translation_agent_missing",
    "translation_key_missing",
    "translation_invalid_provider",
    "translation_invalid_language",
    "translation_reserved_marker",
    "translation_literals_changed",
    "translation_structure_changed",
    "translation_numbers_changed",
    "translation_checkboxes_changed",
    "translation_output_truncated",
    "translation_empty_response",
    "translation_source_changed",
    "translation_project_busy",
    "translation_busy",
    "translation_failed",
}


def translation_error_code(error: Exception) -> str:
    if isinstance(error, TranslationFailureError):
        return error.code
    detail = getattr(error, "detail", None)
    if isinstance(detail, str) and detail in TRANSLATION_CODES:
        return detail
    if isinstance(error, ValueError) and str(error) in TRANSLATION_CODES:
        return str(error)
    name = type(error).__name__
    if isinstance(error, TimeoutError) or name in {
        "APITimeoutError",
        "ReadTimeout",
        "ConnectTimeout",
        "TimeoutException",
        "DeadlineExceeded",
    }:
        return "translation_provider_timeout"
    status = getattr(error, "status_code", None)
    if status is None:
        status = getattr(getattr(error, "response", None), "status_code", None)
    if status == 429 or name == "ResourceExhausted":
        return "translation_provider_rate_limit"
    if status in {401, 403} or name in {"Unauthenticated", "PermissionDenied"}:
        return "translation_provider_auth"
    if (isinstance(status, int) and status >= 500) or name in {
        "ServiceUnavailable",
        "InternalServerError",
    }:
        return "translation_provider_unavailable"
    if name in {"APIConnectionError", "ConnectError", "ConnectionError"}:
        return "translation_provider_unavailable"
    # Only structured provider codes identify a context limit. A short response
    # or a structural mismatch is not evidence of insufficient model capacity.
    provider_code = getattr(error, "code", None)
    if isinstance(provider_code, str) and provider_code in {
        "context_length_exceeded",
        "input_token_limit_exceeded",
    }:
        return "translation_context_limit"
    if status == 400 or name == "InvalidArgument":
        return "translation_provider_request"
    return "translation_failed"


def diagnostic_context(reference: str, document_id: str, phase: str, provider: str, model: str):
    def _sanitize_diagnostic_identifier(value: str) -> str:
        return value if re.fullmatch(r"[a-zA-Z0-9_.:/-]{1,128}", value) else "unknown"

    return {
        "reference": _sanitize_diagnostic_identifier(reference),
        "document_id": _sanitize_diagnostic_identifier(document_id),
        "doc_key": _sanitize_diagnostic_identifier(phase),
        "provider": _sanitize_diagnostic_identifier(provider),
        "model": _sanitize_diagnostic_identifier(model),
    }


class TranslationFailureError(ValueError):
    def __init__(self, code: str, context: dict[str, str]):
        super().__init__(code)
        self.code = code
        self.context = context
