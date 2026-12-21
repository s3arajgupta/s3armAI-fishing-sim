"""Backwards-compatible re-exports from `a2a_core.llm.openai_compat`."""

from __future__ import annotations

from a2a_core.llm.openai_compat import (
    _PATCHED_PROACTOR_LOOPS,
    install_windows_proactor_disconnect_filter,
    _is_local_url,
    LLMClientError,
    NvidiaNIMError,
    _clamp_reasoning_budget,
    _apply_nim_reasoning,
    _apply_chat_template_reasoning,
    _apply_openrouter_reasoning,
    _apply_openai_reasoning,
    _deep_merge_dict,
    _apply_gemini_reasoning,
    _REASONING_ADAPTERS,
    OpenAICompatLLMClient,
    NvidiaNIMClient,
)

__all__ = [
    "_PATCHED_PROACTOR_LOOPS",
    "install_windows_proactor_disconnect_filter",
    "_is_local_url",
    "LLMClientError",
    "NvidiaNIMError",
    "_clamp_reasoning_budget",
    "_apply_nim_reasoning",
    "_apply_chat_template_reasoning",
    "_apply_openrouter_reasoning",
    "_apply_openai_reasoning",
    "_deep_merge_dict",
    "_apply_gemini_reasoning",
    "_REASONING_ADAPTERS",
    "OpenAICompatLLMClient",
    "NvidiaNIMClient",
]
