"""Provider-agnostic OpenAI-compatible async LLM client (OpenRouter, NVIDIA NIM, Brev/vLLM, OpenAI, Ollama)."""

from __future__ import annotations

import asyncio
import ipaddress
import random
import time
from typing import Any
from urllib.parse import urlparse
import weakref

import httpx

from fishing_sim.config.workflow_loader import LLMConfig
from fishing_sim.llm.base import (
    LLMMessage,
    LLMResponse,
    extract_json_object,
    extract_reasoning_text,
    split_think_tags,
)
from fishing_sim.llm.rate_limit import TokenBucketRateLimiter


_PATCHED_PROACTOR_LOOPS: weakref.WeakSet[asyncio.AbstractEventLoop] = weakref.WeakSet()


def install_windows_proactor_disconnect_filter(loop: asyncio.AbstractEventLoop) -> None:
    """Silence harmless Windows Proactor WinError 10054 noise during idle TLS socket shutdown.

    Only ignores ConnectionResetError (winerror 10054) raised inside
    `_ProactorBasePipeTransport._call_connection_lost`; all other exceptions pass through unchanged.
    """
    if loop in _PATCHED_PROACTOR_LOOPS:
        return
    prev_handler = loop.get_exception_handler()

    def _handler(target_loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        exc = context.get("exception")
        handle_repr = repr(context.get("handle", ""))
        msg = str(context.get("message", ""))
        if (
            isinstance(exc, ConnectionResetError)
            and getattr(exc, "winerror", None) in (10054, None)
            and "_call_connection_lost" in (handle_repr + msg)
        ):
            return
        if prev_handler is not None:
            prev_handler(target_loop, context)
        else:
            target_loop.default_exception_handler(context)

    loop.set_exception_handler(_handler)
    _PATCHED_PROACTOR_LOOPS.add(loop)


def _is_local_url(url: str) -> bool:
    """Return True for loopback, RFC1918 private hosts, or .local hosts so local servers bypass HTTP_PROXY."""
    host = (urlparse(url).hostname or "").strip().lower()
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private
    except ValueError:
        return False


class LLMClientError(RuntimeError):
    """Raised when an OpenAI-compatible chat completion request fails."""


# Backwards-compatible error alias for callers catching NvidiaNIMError.
NvidiaNIMError = LLMClientError


def _clamp_reasoning_budget(budget: int, max_tokens: int) -> int:
    if budget >= max_tokens:
        return max(256, max_tokens // 2)
    return max(1, budget)


def _apply_nim_reasoning(
    payload: dict[str, Any],
    cfg: LLMConfig,
    use_thinking: bool,
    reasoning_budget_override: int | None,
    max_tokens: int,
) -> None:
    payload["chat_template_kwargs"] = {"enable_thinking": bool(use_thinking)}
    if use_thinking:
        raw_budget = cfg.reasoning_budget if reasoning_budget_override is None else reasoning_budget_override
        budget = 8192 if raw_budget is None else raw_budget
        payload["reasoning_budget"] = _clamp_reasoning_budget(budget, max_tokens)


def _apply_chat_template_reasoning(
    payload: dict[str, Any],
    cfg: LLMConfig,
    use_thinking: bool,
    reasoning_budget_override: int | None,
    max_tokens: int,
) -> None:
    payload["chat_template_kwargs"] = {"enable_thinking": bool(use_thinking)}


def _apply_openrouter_reasoning(
    payload: dict[str, Any],
    cfg: LLMConfig,
    use_thinking: bool,
    reasoning_budget_override: int | None,
    max_tokens: int,
) -> None:
    if not use_thinking:
        reasoning_obj: dict[str, Any] = {"enabled": False}
    elif reasoning_budget_override is not None:
        reasoning_obj = {
            "max_tokens": _clamp_reasoning_budget(reasoning_budget_override, max_tokens),
            "exclude": False,
        }
    elif cfg.reasoning_budget is not None:
        reasoning_obj = {
            "max_tokens": _clamp_reasoning_budget(cfg.reasoning_budget, max_tokens),
            "exclude": False,
        }
    elif cfg.reasoning_effort is not None:
        reasoning_obj = {"effort": cfg.reasoning_effort, "exclude": False}
    else:
        reasoning_obj = {"enabled": True, "exclude": False}

    payload["reasoning"] = reasoning_obj
    if cfg.provider_preferences:
        payload["provider"] = dict(cfg.provider_preferences)


def _apply_openai_reasoning(
    payload: dict[str, Any],
    cfg: LLMConfig,
    use_thinking: bool,
    reasoning_budget_override: int | None,
    max_tokens: int,
) -> None:
    # Only emit reasoning_effort when configured so standard non-reasoning models do not 400.
    if cfg.reasoning_effort is None:
        return
    if use_thinking:
        payload["reasoning_effort"] = cfg.reasoning_effort
    else:
        payload["reasoning_effort"] = "none" if cfg.reasoning_effort == "none" else "low"


def _deep_merge_dict(target: dict[str, Any], updates: dict[str, Any]) -> None:
    """Recursively merge nested mapping overrides without clobbering sibling keys."""
    for key, val in updates.items():
        if isinstance(val, dict) and isinstance(target.get(key), dict):
            _deep_merge_dict(target[key], val)
        else:
            target[key] = val


def _apply_gemini_reasoning(
    payload: dict[str, Any],
    cfg: LLMConfig,
    use_thinking: bool,
    reasoning_budget_override: int | None,
    max_tokens: int,
) -> None:
    """Apply Google AI Studio OpenAI-compatible extra_body.google.thinking_config controls."""
    thinking_cfg: dict[str, Any] = {"include_thoughts": bool(use_thinking)}
    if use_thinking:
        if reasoning_budget_override is not None:
            thinking_cfg["thinking_budget"] = _clamp_reasoning_budget(reasoning_budget_override, max_tokens)
        elif cfg.reasoning_budget is not None:
            thinking_cfg["thinking_budget"] = _clamp_reasoning_budget(cfg.reasoning_budget, max_tokens)
        elif cfg.reasoning_effort is not None:
            thinking_cfg["thinking_level"] = cfg.reasoning_effort
    else:
        # Use safe non-zero floor on repair/disabled calls because Gemini 2.5 Pro and 3/4 forbid 0/none on some tiers.
        if cfg.reasoning_effort is not None:
            thinking_cfg["thinking_level"] = "low"
        elif cfg.reasoning_budget is not None or reasoning_budget_override is not None:
            thinking_cfg["thinking_budget"] = min(256, max(128, max_tokens // 8))

    payload["extra_body"] = {"google": {"thinking_config": thinking_cfg}}


_REASONING_ADAPTERS = {
    "nim": _apply_nim_reasoning,
    "chat_template": _apply_chat_template_reasoning,
    "openrouter": _apply_openrouter_reasoning,
    "openai": _apply_openai_reasoning,
    "gemini": _apply_gemini_reasoning,
}


class OpenAICompatLLMClient:
    """Async OpenAI-compatible chat client supporting OpenRouter, NIM, vLLM/Brev, OpenAI, and Ollama."""

    def __init__(
        self,
        config: LLMConfig,
        client: httpx.AsyncClient | None = None,
        semaphore: asyncio.Semaphore | None = None,
        rate_limiter: TokenBucketRateLimiter | None = None,
    ) -> None:
        self.config = config
        self._owns_client = client is None
        resolved_url = config.resolve_base_url()
        self._http = client or httpx.AsyncClient(
            timeout=config.timeout_seconds,
            trust_env=not _is_local_url(resolved_url),
        )
        self._semaphore = semaphore
        self._rate_limiter = rate_limiter

    async def close(self) -> None:
        if self._owns_client:
            await self._http.aclose()

    def build_payload(
        self,
        messages: list[LLMMessage],
        *,
        enable_thinking_override: bool | None = None,
        reasoning_budget_override: int | None = None,
        max_tokens_override: int | None = None,
    ) -> dict[str, Any]:
        """Build provider-appropriate chat completion JSON payload."""
        dialect = self.config.resolve_reasoning_dialect()
        max_tokens = self.config.max_tokens if max_tokens_override is None else max_tokens_override
        use_thinking = self.config.enable_thinking if enable_thinking_override is None else enable_thinking_override

        payload: dict[str, Any] = {
            "model": self.config.resolve_model(),
            "messages": [{"role": m.role, "content": m.content} for m in messages],
        }

        use_mct = (
            self.config.use_max_completion_tokens
            if self.config.use_max_completion_tokens is not None
            else (dialect == "openai")
        )
        payload["max_completion_tokens" if use_mct else "max_tokens"] = max_tokens

        if self.config.temperature is not None:
            payload["temperature"] = self.config.temperature
        if self.config.top_p is not None:
            payload["top_p"] = self.config.top_p

        adapter = _REASONING_ADAPTERS.get(dialect)
        if adapter is not None:
            adapter(payload, self.config, use_thinking, reasoning_budget_override, max_tokens)

        if self.config.extra_body:
            extra = dict(self.config.extra_body)
            if dialect == "gemini" and isinstance(extra.get("google"), dict):
                # Google's raw OpenAI-compat REST endpoint expects "google" nested under "extra_body".
                google_override = extra.pop("google")
                _deep_merge_dict(payload, {"extra_body": {"google": google_override}})
            if extra:
                _deep_merge_dict(payload, extra)
        return payload

    async def complete(
        self,
        messages: list[LLMMessage],
        *,
        enable_thinking_override: bool | None = None,
        reasoning_budget_override: int | None = None,
        max_tokens_override: int | None = None,
    ) -> LLMResponse:
        """Send chat completion request and separate native reasoning (<think> / reasoning_content) from JSON."""
        base_url = self.config.resolve_base_url()
        api_key = self.config.resolve_api_key()
        if self.config.requires_api_key() and not api_key:
            raise LLMClientError(
                f"Missing API key for provider {self.config.provider!r}: "
                f"set {self.config.api_key_env} in environment or .env"
            )

        url = f"{base_url.rstrip('/')}/chat/completions"
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if self.config.extra_headers:
            headers.update(self.config.extra_headers)

        payload = self.build_payload(
            messages,
            enable_thinking_override=enable_thinking_override,
            reasoning_budget_override=reasoning_budget_override,
            max_tokens_override=max_tokens_override,
        )

        max_tokens = self.config.max_tokens if max_tokens_override is None else max_tokens_override
        est_tokens = (
            self._rate_limiter.estimate_request_tokens(messages, max_tokens)
            if self._rate_limiter is not None
            else 0
        )

        start = time.perf_counter()
        if self._semaphore is not None:
            async with self._semaphore:
                data = await self._post_with_retries(url, headers, payload, estimated_tokens=est_tokens)
        else:
            data = await self._post_with_retries(url, headers, payload, estimated_tokens=est_tokens)
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)

        choices = data.get("choices") or []
        if not choices:
            raise LLMClientError(f"Model endpoint returned no choices for {self.config.resolve_model()!r}: {data}")

        choice = choices[0]
        message = choice.get("message") or {}
        raw_content = str(message.get("content") or "")
        explicit_reasoning = extract_reasoning_text(message)

        cleaned_content, raw_thinking = split_think_tags(raw_content, explicit_reasoning)
        parsed = extract_json_object(cleaned_content)

        usage = data.get("usage") or {}
        comp_details = usage.get("completion_tokens_details") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)
        reasoning_tokens = int(comp_details.get("reasoning_tokens") or 0)

        if self._rate_limiter is not None:
            await self._rate_limiter.reconcile(
                estimated_tokens=est_tokens,
                actual_total_tokens=prompt_tokens + completion_tokens,
                actual_completion_tokens=completion_tokens,
            )

        raw_cost = usage.get("cost")
        if raw_cost is not None:
            cost_usd: float | None = float(raw_cost)
        elif self.config.input_cost_per_1m is not None or self.config.output_cost_per_1m is not None:
            in_rate = self.config.input_cost_per_1m or 0.0
            out_rate = self.config.output_cost_per_1m or 0.0
            cost_usd = round((prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000.0, 8)
        else:
            cost_usd = None
        served_by_provider = str(data.get("provider") or "")

        return LLMResponse(
            content=cleaned_content,
            raw_thinking=raw_thinking,
            parsed_json=parsed,
            model=str(data.get("model") or self.config.resolve_model()),
            finish_reason=str(choice.get("finish_reason") or ""),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            reasoning_tokens=reasoning_tokens,
            latency_ms=latency_ms,
            cost_usd=cost_usd,
            served_by_provider=served_by_provider,
        )

    async def _post_with_retries(
        self,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        *,
        estimated_tokens: int = 0,
    ) -> dict[str, Any]:
        last_error: Exception | None = None
        general_attempts = 0
        rate_limit_attempts = 0

        while True:
            if self._rate_limiter is not None:
                await self._rate_limiter.acquire(estimated_tokens)

            try:
                resp = await self._http.post(url, headers=headers, json=payload)
            except httpx.HTTPError as exc:
                last_error = exc
                if general_attempts >= self.config.max_retries:
                    break
                delay = min(20.0, 1.5 * (2**general_attempts)) * random.uniform(0.8, 1.2)
                general_attempts += 1
                await asyncio.sleep(delay)
                continue

            if resp.status_code == 200:
                try:
                    body = resp.json()
                except ValueError as exc:
                    last_error = exc
                    if general_attempts >= self.config.max_retries:
                        raise LLMClientError(f"Non-JSON 200 response from {url}: {resp.text[:300]}") from exc
                    delay = min(20.0, 1.5 * (2**general_attempts)) * random.uniform(0.8, 1.2)
                    general_attempts += 1
                    await asyncio.sleep(delay)
                    continue
                if not isinstance(body, dict):
                    raise LLMClientError(f"Unexpected JSON root from {url}: expected object, got {type(body).__name__}")
                return dict(body)

            if resp.status_code == 429:
                if rate_limit_attempts >= self.config.rate_limit_retries:
                    raise LLMClientError(
                        f"HTTP 429 from {url} persisted after {rate_limit_attempts} rate-limit retries: {resp.text[:500]}"
                    )
                retry_after_raw = resp.headers.get("Retry-After")
                retry_after: float | None = None
                if retry_after_raw:
                    try:
                        retry_after = max(0.0, float(retry_after_raw))
                    except ValueError:
                        retry_after = None
                if self._rate_limiter is not None:
                    delay = await self._rate_limiter.on_rate_limited(retry_after)
                elif retry_after is not None:
                    delay = retry_after
                else:
                    delay = min(60.0, 2.0 * (2 ** min(rate_limit_attempts, 5))) * random.uniform(0.85, 1.15)
                rate_limit_attempts += 1
                await asyncio.sleep(delay)
                continue

            retryable = resp.status_code in {500, 502, 503, 504}
            if not retryable or general_attempts >= self.config.max_retries:
                raise LLMClientError(f"HTTP {resp.status_code} from {url}: {resp.text[:500]}")

            delay = min(30.0, 2.0 * (2**general_attempts)) * random.uniform(0.8, 1.2)
            general_attempts += 1
            await asyncio.sleep(delay)

        raise LLMClientError(f"Request to {url} failed after retries: {last_error}")


# Backwards-compatible client alias.
NvidiaNIMClient = OpenAICompatLLMClient
