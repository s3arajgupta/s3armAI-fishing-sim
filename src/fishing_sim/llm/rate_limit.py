"""Adaptive async token-bucket RPM/TPM rate limiter with shared 429 cooldown coordination."""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Sequence

from fishing_sim.llm.base import LLMMessage


class TokenBucketRateLimiter:
    """Cooperative single-thread async RPM/TPM limiter shared across agents hitting one endpoint key.

    When under quota, `acquire()` returns immediately with zero sleep overhead.
    When an endpoint still responds with HTTP 429, `on_rate_limited()` establishes a shared
    cooldown across all concurrent agents using this bucket so they pause smoothly together
    instead of triggering thundering-herd 429 retries.
    """

    def __init__(
        self,
        rpm_limit: float | None = None,
        tpm_limit: int | None = None,
        *,
        clock=time.monotonic,
    ) -> None:
        if rpm_limit is not None and rpm_limit <= 0:
            raise ValueError("rpm_limit must be positive when set")
        if tpm_limit is not None and tpm_limit <= 0:
            raise ValueError("tpm_limit must be positive when set")

        self.rpm_limit = float(rpm_limit) if rpm_limit is not None else None
        self.tpm_limit = float(tpm_limit) if tpm_limit is not None else None
        self._clock = clock
        self._lock = asyncio.Lock()

        now = self._clock()
        self._last_refill = now
        self._req_tokens: float = self.rpm_limit if self.rpm_limit is not None else 0.0
        self._tok_tokens: float = self.tpm_limit if self.tpm_limit is not None else 0.0
        self._cooldown_until: float = 0.0
        self._consecutive_429s: int = 0
        self._total_429s: int = 0
        self._rolling_output_tokens: float = 1024.0

    @property
    def total_429s(self) -> int:
        return self._total_429s

    def estimate_request_tokens(self, messages: Sequence[LLMMessage], max_tokens: int) -> int:
        """Estimate prompt + expected completion tokens without over-reserving max_tokens."""
        prompt_chars = sum(len(m.content) for m in messages)
        est_prompt = max(64, prompt_chars // 4)
        est_out = min(max_tokens, int(self._rolling_output_tokens))
        return est_prompt + max(64, est_out)

    def _refill(self, now: float) -> None:
        elapsed = max(0.0, now - self._last_refill)
        self._last_refill = now
        if self.rpm_limit is not None:
            self._req_tokens = min(self.rpm_limit, self._req_tokens + elapsed * (self.rpm_limit / 60.0))
        if self.tpm_limit is not None:
            self._tok_tokens = min(self.tpm_limit, self._tok_tokens + elapsed * (self.tpm_limit / 60.0))

    async def acquire(self, estimated_tokens: int) -> None:
        """Wait cooperatively until shared cooldown clears and RPM/TPM budgets allow dispatch."""
        while True:
            wait_seconds = 0.0
            async with self._lock:
                now = self._clock()
                self._refill(now)

                if self._cooldown_until > now:
                    wait_seconds = self._cooldown_until - now
                else:
                    need_req = 1.0 if self.rpm_limit is not None else 0.0
                    # Cap single-request reservation at bucket capacity so large prompts never deadlock.
                    need_tok = (
                        min(float(max(1, estimated_tokens)), self.tpm_limit)
                        if self.tpm_limit is not None
                        else 0.0
                    )
                    req_wait = (
                        (need_req - self._req_tokens) / (self.rpm_limit / 60.0)
                        if self.rpm_limit is not None and self._req_tokens < need_req
                        else 0.0
                    )
                    tok_wait = (
                        (need_tok - self._tok_tokens) / (self.tpm_limit / 60.0)
                        if self.tpm_limit is not None and self._tok_tokens < need_tok
                        else 0.0
                    )
                    wait_seconds = max(req_wait, tok_wait)
                    if wait_seconds <= 0.0:
                        if self.rpm_limit is not None:
                            self._req_tokens -= need_req
                        if self.tpm_limit is not None:
                            self._tok_tokens -= need_tok
                        return

            await asyncio.sleep(max(0.01, wait_seconds))

    async def reconcile(self, estimated_tokens: int, actual_total_tokens: int, actual_completion_tokens: int = 0) -> None:
        """Adjust TPM bucket after response usage arrives and reset consecutive 429 streak."""
        async with self._lock:
            now = self._clock()
            self._refill(now)
            self._consecutive_429s = 0
            if actual_completion_tokens > 0:
                self._rolling_output_tokens = 0.7 * self._rolling_output_tokens + 0.3 * float(actual_completion_tokens)
            if self.tpm_limit is not None and actual_total_tokens > 0:
                reserved = min(float(max(1, estimated_tokens)), self.tpm_limit)
                delta = float(actual_total_tokens) - reserved
                # Allow slight temporary debt so the next call paces smoothly without blocking this response.
                self._tok_tokens = max(-self.tpm_limit, min(self.tpm_limit, self._tok_tokens - delta))

    async def on_rate_limited(self, retry_after_seconds: float | None = None) -> float:
        """Coordinate a shared endpoint cooldown after HTTP 429 and return sleep duration."""
        async with self._lock:
            now = self._clock()
            self._refill(now)
            self._consecutive_429s += 1
            self._total_429s += 1

            if retry_after_seconds is not None and retry_after_seconds >= 0.0:
                delay = retry_after_seconds
            else:
                base = min(60.0, 2.0 * (2 ** min(self._consecutive_429s - 1, 5)))
                delay = base * random.uniform(0.85, 1.15)

            target_until = now + delay
            if target_until > self._cooldown_until:
                self._cooldown_until = target_until

            # Drain immediate burst capacity on 429 so waiting peers space out after cooldown.
            if self.rpm_limit is not None:
                self._req_tokens = min(self._req_tokens, 0.0)
            return max(0.0, self._cooldown_until - now)
