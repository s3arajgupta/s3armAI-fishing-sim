"""Backwards-compatible re-exports from `a2a_core.a2a.models`."""

from __future__ import annotations

from a2a_core.a2a.models import (
    AgentSkill,
    AgentCard,
    A2AMessage,
    A2ATaskRequest,
    A2ATaskResponse,
)

__all__ = [
    "AgentSkill",
    "AgentCard",
    "A2AMessage",
    "A2ATaskRequest",
    "A2ATaskResponse",
]
