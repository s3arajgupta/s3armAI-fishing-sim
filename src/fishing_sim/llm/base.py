"""Backwards-compatible re-exports from `a2a_core.llm.base`."""

from __future__ import annotations

from a2a_core.llm.base import (
    _THINK_BLOCK_RE,
    _UNCLOSED_THINK_RE,
    _CODE_FENCE_BODY_RE,
    LLMMessage,
    LLMResponse,
    LLMClient,
    extract_reasoning_text,
    split_think_tags,
    _scan_json_dicts,
    extract_json_object,
)

__all__ = [
    "_THINK_BLOCK_RE",
    "_UNCLOSED_THINK_RE",
    "_CODE_FENCE_BODY_RE",
    "LLMMessage",
    "LLMResponse",
    "LLMClient",
    "extract_reasoning_text",
    "split_think_tags",
    "_scan_json_dicts",
    "extract_json_object",
]
