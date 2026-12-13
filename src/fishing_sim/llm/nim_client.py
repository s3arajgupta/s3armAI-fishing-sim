"""Backwards-compatible re-export of OpenAICompatLLMClient under legacy NIM names."""

from fishing_sim.llm.openai_compat import (
    LLMClientError,
    NvidiaNIMClient,
    NvidiaNIMError,
    OpenAICompatLLMClient,
    _is_local_url,
)

__all__ = [
    "LLMClientError",
    "NvidiaNIMClient",
    "NvidiaNIMError",
    "OpenAICompatLLMClient",
    "_is_local_url",
]
