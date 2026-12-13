import contextlib
import json
import logging
import re
from functools import lru_cache

from langchain.chat_models import init_chat_model

from app.core.pricing import PricingCatalogService
from app.core.provider_catalog import default_model_for

logger = logging.getLogger(__name__)

LANGCHAIN_PROVIDER_MAP = {
    "google": "google_genai",
    "openai": "openai",
    "anthropic": "anthropic",
    "deepseek": "deepseek",
}


def _normalize_reviewer_json(data: dict) -> dict:
    if not isinstance(data, dict):
        return data

    review_result = data.get("result")
    if review_result not in ("satisfied", "needs_revision", "failed"):
        data["result"] = "satisfied"

    if not data.get("explanation") or not isinstance(data["explanation"], str):
        data["explanation"] = str(
            data.get("reason") or data.get("summary") or "Evaluation completed successfully."
        )

    criteria = data.get("criteria")
    if not isinstance(criteria, list):
        criteria_list = []
        gaps = data.get("gaps")
        if isinstance(gaps, list):
            for gap in gaps:
                if isinstance(gap, str):
                    criteria_list.append({"name": "Criterion", "passed": False, "gap": gap})
                elif isinstance(gap, dict):
                    criteria_list.append(
                        {
                            "name": str(gap.get("name", "Criterion")),
                            "passed": False,
                            "gap": str(gap.get("gap", gap)),
                        }
                    )
        data["criteria"] = criteria_list
    else:
        clean_crit = []
        for criterion in criteria:
            if isinstance(criterion, dict) and "passed" in criterion:
                if not criterion["passed"] and "gap" not in criterion:
                    criterion["gap"] = "Requirements not met"
                clean_crit.append(criterion)
        data["criteria"] = clean_crit

    has_fail = any(
        isinstance(criterion, dict) and not criterion.get("passed", True)
        for criterion in data["criteria"]
    )
    if data["result"] == "satisfied" and has_fail:
        data["result"] = "needs_revision"
    elif data["result"] == "needs_revision" and not has_fail and not data["criteria"]:
        data["criteria"] = [{"name": "Review", "passed": False, "gap": data["explanation"]}]

    return data


try:
    import langchain_deepseek.chat_models as _ds

    _orig_deepseek_generate = _ds.ChatDeepSeek._generate

    def _patched_deepseek_generate(self, messages, stop=None, run_manager=None, **kwargs):
        kwargs.pop("response_format", None)
        if hasattr(self, "model_kwargs") and isinstance(self.model_kwargs, dict):
            self.model_kwargs.pop("response_format", None)

        sanitized = []
        for index, message in enumerate(messages):
            if hasattr(message, "tool_calls") and message.tool_calls:
                has_tool_resp = (index + 1 < len(messages)) and (
                    getattr(messages[index + 1], "type", None) == "tool"
                    or hasattr(messages[index + 1], "tool_call_id")
                )
                if not has_tool_resp:
                    message_copy = message.copy()
                    message_copy.tool_calls = []
                    sanitized.append(message_copy)
                    continue
            sanitized.append(message)
        messages = sanitized

        orig_payload_fn = getattr(self, "_get_request_payload", None)
        if orig_payload_fn:

            def _clean_payload(*p_args, **p_kwargs):
                p_kwargs.pop("response_format", None)
                payload = orig_payload_fn(*p_args, **p_kwargs)
                if isinstance(payload, dict):
                    payload.pop("response_format", None)
                return payload

            self._get_request_payload = _clean_payload

        try:
            generation_result = _orig_deepseek_generate(
                self, messages, stop=stop, run_manager=run_manager, **kwargs
            )
            if generation_result and hasattr(generation_result, "generations"):
                for gen in generation_result.generations:
                    msg = getattr(gen, "message", None)
                    if msg and isinstance(getattr(msg, "content", None), str):
                        content = msg.content.strip()
                        if content.startswith("{") or "```json" in content:
                            clean_str = content
                            if "```json" in clean_str:
                                clean_str = re.sub(r"^```json\s*", "", clean_str)
                                clean_str = re.sub(r"\s*```$", "", clean_str)
                            match = re.search(r"\{[\s\S]*\}", clean_str)
                            if match:
                                raw_json_str = match.group(0)
                                try:
                                    parsed = json.loads(raw_json_str)
                                    if isinstance(parsed, dict) and (
                                        "explanation" in parsed
                                        or "criteria" in parsed
                                        or "result" in parsed
                                    ):
                                        normalized = _normalize_reviewer_json(parsed)
                                        msg.content = json.dumps(normalized)
                                except Exception:
                                    pass
            return generation_result
        finally:
            if orig_payload_fn:
                self._get_request_payload = orig_payload_fn

    _ds.ChatDeepSeek._generate = _patched_deepseek_generate
except Exception:
    pass


_OPENAI_REASONING_PATTERN = r"^(?:o[1-9]\d*|gpt-(?:[5-9]|\d{2,}))(?:$|[.-])"
_GOOGLE_THINKING_PRO_MARKERS = ("pro", "thinking", "deep-research")


def _model_max_output_limit(provider: str, model_name: str) -> int | None:
    with contextlib.suppress(Exception):
        rate = PricingCatalogService.get_rate(provider, model_name)
        if rate and isinstance(rate.max_output_tokens, int) and rate.max_output_tokens > 0:
            return rate.max_output_tokens
    return None


def _resolve_output_token_cap(
    provider: str,
    model_name: str,
    *,
    cap: int,
    default: int,
    min_floor: int = 1024,
) -> int:
    known = _model_max_output_limit(provider, model_name)
    if known is None:
        return default
    return min(max(min_floor, known), cap)


def _is_reasoning_model(provider: str, model_name: str) -> bool:
    import re

    normalized_provider = (provider or "").strip().lower()
    lower = (model_name or "").strip().lower()
    if any(keyword in lower for keyword in ("o1", "o3", "o4", "reasoner")):
        return True
    if (
        normalized_provider == "openai"
        and re.match(_OPENAI_REASONING_PATTERN, lower)
        and "chat-latest" not in lower
    ):
        return True
    if normalized_provider == "deepseek" and any(keyword in lower for keyword in ("pro", "reasoner", "r1")):
        return True
    with contextlib.suppress(Exception):
        if not PricingCatalogService.supports_temperature(normalized_provider, model_name):
            return True
    return False


def _detect_rejected_parameter(
    exc: BaseException,
    present_params: set[str] | frozenset[str] = frozenset({"temperature", "thinking_budget"}),
) -> str | None:
    """Detecta parámetros de muestreo/thinking rechazados (400/422) sin confundir errores de auth/cuota."""
    import re

    status: int | None = None
    messages: list[str] = []
    seen: set[int] = set()
    cur: BaseException | None = exc
    for _ in range(5):
        if cur is None or id(cur) in seen:
            break
        seen.add(id(cur))
        sc = getattr(cur, "status_code", None)
        if sc is None:
            resp = getattr(cur, "response", None)
            sc = getattr(resp, "status_code", None)
        if isinstance(sc, int) and status is None:
            status = sc
        messages.append(str(cur))
        cur = cur.__cause__ or cur.__context__

    if status is not None and status not in (400, 422):
        return None

    lower = "\n".join(messages).lower()
    rejection_pattern = (
        r"extra inputs are not permitted"
        r"|unsupported parameter"
        r"|unsupported value"
        r"|not supported"
        r"|does not support"
        r"|only the default(?:\s*\([^)]+\))?\s+value is supported"
        r"|cannot be set"
        r"|not allowed"
        r"|not permitted"
        r"|unknown field"
        r"|unrecognized"
        r"|invalid_request_error"
        r"|invalid argument"
    )
    if not re.search(rejection_pattern, lower):
        return None
    if "temperature" in present_params and re.search(r"\btemperature\b", lower):
        return "temperature"
    if "thinking_budget" in present_params and (
        "thinking_budget" in lower or "thinking budget" in lower or re.search(r"\bthinking\b", lower)
    ):
        return "thinking_budget"
    return None


class _AdaptiveRunnable:
    """Wrapper para llamadas derivadas (structured output / tools) con autodescarte de parámetros."""

    def __init__(self, owner: "_AdaptiveChatModel", method_name: str, args: tuple, kwargs: dict):
        self._owner = owner
        self._method_name = method_name
        self._args = args
        self._kwargs = kwargs

    def _build(self):
        return getattr(self._owner._chat, self._method_name)(*self._args, **self._kwargs)

    def invoke(self, *args, **kwargs):
        return self._owner._call_with_param_healing(
            lambda call_kw: self._build().invoke(*args, **call_kw),
            kwargs,
        )

    async def ainvoke(self, *args, **kwargs):
        return await self._owner._acall_with_param_healing(
            lambda call_kw: self._build().ainvoke(*args, **call_kw),
            kwargs,
        )

    def __getattr__(self, name: str):
        return getattr(self._build(), name)


class _AdaptiveChatModel:
    """Wrapper transparente para modelos LangChain que autodescarta parámetros rechazados en runtime."""

    def __init__(
        self,
        *,
        chat,
        provider: str,
        model_name: str,
        lc_provider: str,
        init_kwargs: dict,
    ):
        import threading

        self._chat = chat
        self._provider = provider
        self._model_name = model_name
        self._lc_provider = lc_provider
        self._init_kwargs = dict(init_kwargs)
        self._lock = threading.Lock()

    def _present_params(self, call_kwargs: dict) -> set[str]:
        present: set[str] = set()
        for key in ("temperature", "thinking_budget"):
            if key in self._init_kwargs or key in call_kwargs:
                present.add(key)
        return present

    def _heal_rejected_param(self, exc: BaseException, call_kwargs: dict) -> bool:
        import logging

        with self._lock:
            present = self._present_params(call_kwargs)
            rejected = _detect_rejected_parameter(exc, present)
            if not rejected:
                return False
            changed = False
            if rejected in call_kwargs:
                call_kwargs.pop(rejected, None)
                changed = True
            if rejected in self._init_kwargs:
                self._init_kwargs.pop(rejected, None)
                self._chat = init_chat_model(
                    f"{self._lc_provider}:{self._model_name}",
                    **self._init_kwargs,
                )
                changed = True
            if rejected == "temperature":
                with contextlib.suppress(Exception):
                    PricingCatalogService.mark_temperature_unsupported(self._provider, self._model_name)
                with contextlib.suppress(Exception):
                    get_chat_model.cache_clear()
            if changed:
                logging.getLogger(__name__).warning(
                    "[ModelFactory] %s/%s rechazó '%s'; aprendiendo restricción y reintentando sin ese parámetro.",
                    self._provider,
                    self._model_name,
                    rejected,
                )
            return changed

    def _call_with_param_healing(self, model_invocation, call_kwargs: dict):
        mutable_kwargs = dict(call_kwargs)
        for _ in range(3):
            try:
                return model_invocation(mutable_kwargs)
            except Exception as exc:
                if not self._heal_rejected_param(exc, mutable_kwargs):
                    raise
        return model_invocation(mutable_kwargs)

    async def _acall_with_param_healing(self, model_invocation, call_kwargs: dict):
        mutable_kwargs = dict(call_kwargs)
        for _ in range(3):
            try:
                return await model_invocation(mutable_kwargs)
            except Exception as exc:
                if not self._heal_rejected_param(exc, mutable_kwargs):
                    raise
        return await model_invocation(mutable_kwargs)

    def invoke(self, *args, **kwargs):
        return self._call_with_param_healing(
            lambda call_kw: self._chat.invoke(*args, **call_kw),
            kwargs,
        )

    async def ainvoke(self, *args, **kwargs):
        return await self._acall_with_param_healing(
            lambda call_kw: self._chat.ainvoke(*args, **call_kw),
            kwargs,
        )

    def stream(self, *args, **kwargs):
        mutable_kw = dict(kwargs)
        for _ in range(3):
            yielded = False
            try:
                for chunk in self._chat.stream(*args, **mutable_kw):
                    yielded = True
                    yield chunk
                return
            except Exception as exc:
                if yielded or not self._heal_rejected_param(exc, mutable_kw):
                    raise

    async def astream(self, *args, **kwargs):
        mutable_kw = dict(kwargs)
        for _ in range(3):
            yielded = False
            try:
                async for chunk in self._chat.astream(*args, **mutable_kw):
                    yielded = True
                    yield chunk
                return
            except Exception as exc:
                if yielded or not self._heal_rejected_param(exc, mutable_kw):
                    raise

    def with_structured_output(self, *args, **kwargs):
        return _AdaptiveRunnable(self, "with_structured_output", args, kwargs)

    def bind_tools(self, *args, **kwargs):
        return _AdaptiveRunnable(self, "bind_tools", args, kwargs)

    def __getattr__(self, name: str):
        return getattr(self._chat, name)


@lru_cache(maxsize=32)
def get_chat_model(
    provider: str,
    model_name: str,
    api_key: str,
    timeout: float | None = None,
    max_retries: int | None = None,
    temperature: float | None = None,
    **kwargs,
):
    del kwargs
    if not api_key or not str(api_key).strip():
        raise ValueError("API key explícita del usuario requerida; el fallback de entorno está prohibido.")
    lc_provider = LANGCHAIN_PROVIDER_MAP.get(provider, provider)
    lower_model_name = (model_name or "").lower()

    extra_kwargs = {}
    if timeout is not None:
        extra_kwargs["timeout"] = timeout

    if lc_provider == "openai":
        if not lower_model_name or any(marker in lower_model_name for marker in ["gemini", "claude", "deepseek"]):
            model_name = default_model_for("openai")
        extra_kwargs["max_tokens"] = _resolve_output_token_cap(
            "openai", model_name, cap=32768, default=16384
        )
    elif lc_provider in ("google_genai", "google"):
        lc_provider = "google_genai"
        if not lower_model_name or any(marker in lower_model_name for marker in ["gpt", "claude", "deepseek"]):
            model_name = default_model_for("google")
        extra_kwargs["max_output_tokens"] = _resolve_output_token_cap(
            "google", model_name, cap=32768, default=16384
        )
        lower_google = (model_name or "").lower()
        if not any(marker in lower_google for marker in _GOOGLE_THINKING_PRO_MARKERS):
            extra_kwargs["thinking_budget"] = 0
    elif lc_provider == "anthropic":
        if not lower_model_name or any(marker in lower_model_name for marker in ["gpt", "gemini", "deepseek"]):
            model_name = default_model_for("anthropic")
        # Tope <= 16384 evita el umbral non-streaming (21333) del SDK de Anthropic.
        extra_kwargs["max_tokens"] = _resolve_output_token_cap(
            "anthropic", model_name, cap=16384, default=8192
        )
    elif lc_provider == "deepseek":
        lc_provider = "openai"
        extra_kwargs["base_url"] = "https://api.deepseek.com"
        if not lower_model_name or any(marker in lower_model_name for marker in ["gpt", "gemini", "claude"]):
            model_name = default_model_for("deepseek")
        lower_model = (model_name or "").lower()
        thinking_enabled = any(keyword in lower_model for keyword in ("pro", "reasoner", "r1"))
        extra_kwargs["extra_body"] = {
            "thinking": {"type": "enabled" if thinking_enabled else "disabled"}
        }
        extra_kwargs["max_tokens"] = (
            _resolve_output_token_cap("deepseek", model_name, cap=32768, default=32768)
            if thinking_enabled
            else 8192
        )

    is_reasoning = _is_reasoning_model(provider, model_name)
    init_kwargs = {
        "api_key": api_key,
        "max_retries": max_retries if max_retries is not None else 2,
        **extra_kwargs,
    }
    if not is_reasoning:
        init_kwargs["temperature"] = 0.2 if temperature is None else temperature

    chat = init_chat_model(
        f"{lc_provider}:{model_name}",
        **init_kwargs,
    )
    return _AdaptiveChatModel(
        chat=chat,
        provider=provider,
        model_name=model_name,
        lc_provider=lc_provider,
        init_kwargs=init_kwargs,
    )


_resolve_model = get_chat_model
