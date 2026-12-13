"""Shared LLM client interfaces and reasoning-trace parsing helpers."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any, Protocol


_THINK_BLOCK_RE = re.compile(r"<(think|thought)>(.*?)</\1>", re.DOTALL | re.IGNORECASE)
_UNCLOSED_THINK_RE = re.compile(r"<(think|thought)>(.*)\Z", re.DOTALL | re.IGNORECASE)
_CODE_FENCE_BODY_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


@dataclass(frozen=True)
class LLMMessage:
    """Single role-tagged message in a prompt."""

    role: str
    content: str


@dataclass(frozen=True)
class LLMResponse:
    """Normalized LLM output capturing native thinking separately from visible content."""

    content: str
    raw_thinking: str
    parsed_json: dict[str, Any] | None
    model: str
    finish_reason: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    latency_ms: float = 0.0
    cost_usd: float | None = None
    served_by_provider: str = ""


class LLMClient(Protocol):
    """Async interface implemented by provider-agnostic OpenAI-compatible and mock LLM clients."""

    async def complete(
        self,
        messages: list[LLMMessage],
        *,
        enable_thinking_override: bool | None = None,
        reasoning_budget_override: int | None = None,
        max_tokens_override: int | None = None,
    ) -> LLMResponse: ...


def extract_reasoning_text(message: dict[str, Any]) -> str | None:
    """Extract normalized reasoning text from provider-specific chat completion message fields."""
    parts: list[str] = []
    seen: set[str] = set()

    def _add(val: Any) -> None:
        if val is None:
            return
        text = str(val).strip()
        if text and text not in seen:
            seen.add(text)
            parts.append(text)

    _add(message.get("reasoning_content"))
    _add(message.get("reasoning"))

    extra_content = message.get("extra_content")
    if isinstance(extra_content, dict):
        google_extra = extra_content.get("google")
        if isinstance(google_extra, dict) and isinstance(google_extra.get("thought"), str):
            _add(google_extra.get("thought"))

    details = message.get("reasoning_details")
    if isinstance(details, list):
        for item in details:
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("type") or "").strip().lower()
            if item_type == "reasoning.text":
                _add(item.get("text"))
            elif item_type == "reasoning.summary":
                _add(item.get("summary"))

    return "\n\n".join(parts) if parts else None


def split_think_tags(raw_content: str, explicit_reasoning: str | None = None) -> tuple[str, str]:
    """Separate inline `<think>`/`<thought>` blocks (closed or truncated) from visible content."""
    inline_thoughts = [m.group(2).strip() for m in _THINK_BLOCK_RE.finditer(raw_content) if m.group(2).strip()]
    cleaned_content = _THINK_BLOCK_RE.sub("", raw_content).strip()

    # Handle truncated reasoning when max_tokens cut off before the closing </think> or </thought> tag.
    unclosed = _UNCLOSED_THINK_RE.search(cleaned_content)
    if unclosed:
        tail_thought = unclosed.group(2).strip()
        if tail_thought:
            inline_thoughts.append(tail_thought)
        cleaned_content = cleaned_content[: unclosed.start()].strip()

    parts: list[str] = []
    if explicit_reasoning and explicit_reasoning.strip():
        parts.append(explicit_reasoning.strip())
    for thought in inline_thoughts:
        if thought not in parts:
            parts.append(thought)

    return cleaned_content, "\n\n".join(parts)


def _scan_json_dicts(text: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    decoder = json.JSONDecoder()
    idx = 0
    length = len(text)
    while idx < length:
        brace = text.find("{", idx)
        if brace == -1:
            break
        try:
            loaded, end_offset = decoder.raw_decode(text[brace:])
            if isinstance(loaded, dict):
                found.append(loaded)
                idx = brace + max(1, end_offset)
                continue
        except json.JSONDecodeError:
            pass
        idx = brace + 1
    return found


def extract_json_object(text: str) -> dict[str, Any] | None:
    """Extract the most relevant action JSON object, ignoring earlier prose/example dicts."""
    stripped = text.strip()
    if not stripped:
        return None

    try:
        loaded = json.loads(stripped)
        if isinstance(loaded, dict):
            return loaded
    except json.JSONDecodeError:
        pass

    candidates: list[dict[str, Any]] = []
    for match in _CODE_FENCE_BODY_RE.finditer(stripped):
        candidates.extend(_scan_json_dicts(match.group(1)))

    candidates.extend(_scan_json_dicts(stripped))
    if not candidates:
        return None

    # Prefer the last dict carrying an explicit ReAct action (or direct fish_taken).
    for cand in reversed(candidates):
        if "action" in cand:
            return cand
    for cand in reversed(candidates):
        if "fish_taken" in cand or "thought" in cand:
            return cand
    return candidates[0]
