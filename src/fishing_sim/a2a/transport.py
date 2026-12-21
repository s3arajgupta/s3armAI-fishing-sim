"""Backwards-compatible re-exports from `a2a_core.a2a.transport`."""

from __future__ import annotations

from a2a_core.a2a.transport import (
    FORBIDDEN_OUTBOUND_KEYS,
    A2APrivacyViolationError,
    AgentEndpoint,
    WireObserver,
    _find_forbidden_key,
    _compact_envelope,
    InProcessA2ATransport,
)

__all__ = [
    "FORBIDDEN_OUTBOUND_KEYS",
    "A2APrivacyViolationError",
    "AgentEndpoint",
    "WireObserver",
    "_find_forbidden_key",
    "_compact_envelope",
    "InProcessA2ATransport",
]
