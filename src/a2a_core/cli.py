"""Shared CLI option helpers for provider-agnostic LLM overrides."""

from __future__ import annotations

import argparse
from typing import Any

from a2a_core.llm_config import PROVIDER_CHOICES, REASONING_EFFORT_CHOICES


def add_shared_llm_args(cmd: argparse.ArgumentParser) -> None:
    """Register shared provider, model, reasoning, and RPM/TPM rate-limit CLI overrides."""
    cmd.add_argument("--provider", choices=PROVIDER_CHOICES, default=None, help="Override LLM provider across agents")
    cmd.add_argument("--model", default=None, help="Override LLM model ID across agents")
    cmd.add_argument("--base-url", default=None, help="Override LLM base_url across agents (e.g. Brev/vLLM)")
    cmd.add_argument("--reasoning-effort", choices=REASONING_EFFORT_CHOICES, default=None, help="Override reasoning_effort")
    cmd.add_argument("--reasoning-budget", type=int, default=None, help="Override reasoning_budget tokens")
    cmd.add_argument("--max-tokens", type=int, default=None, help="Override max_tokens output+thinking cap")
    cmd.add_argument("--rpm-limit", type=float, default=None, help="Override adaptive requests-per-minute rate limit")
    cmd.add_argument("--tpm-limit", type=int, default=None, help="Override adaptive tokens-per-minute rate limit")


def collect_llm_override(args: argparse.Namespace) -> dict[str, Any]:
    """Extract non-None LLM override CLI arguments into a config dict."""
    out: dict[str, Any] = {}
    for key in ("model", "base_url", "reasoning_effort", "reasoning_budget", "max_tokens", "rpm_limit", "tpm_limit"):
        val = getattr(args, key, None)
        if val is not None:
            out[key] = val
    return out
