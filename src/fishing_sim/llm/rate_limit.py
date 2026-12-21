"""Backwards-compatible re-exports from `a2a_core.llm.rate_limit`."""

from __future__ import annotations

from a2a_core.llm.rate_limit import (
    TokenBucketRateLimiter,
)

__all__ = [
    "TokenBucketRateLimiter",
]
