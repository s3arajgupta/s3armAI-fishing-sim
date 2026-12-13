"""Async factorial sweep orchestrator with shared RPM/TPM rate limiting, resumability, and budget governance."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import datetime, UTC
import json
from pathlib import Path
from typing import Any

from fishing_sim.config.workflow_loader import load_scenario
from fishing_sim.env.pool import PoolConfig
from fishing_sim.llm.rate_limit import TokenBucketRateLimiter
from fishing_sim.sim.runner import SimulationRunner


def apply_pool_overrides(
    pool: PoolConfig,
    *,
    initial_stock: int | None = None,
    carrying_capacity: int | None = None,
) -> PoolConfig:
    """Apply optional CLI initial-stock / carrying-capacity overrides safely."""
    new_k = pool.carrying_capacity if carrying_capacity is None else carrying_capacity
    if initial_stock is not None:
        new_s0 = initial_stock
    elif carrying_capacity is not None:
        new_s0 = new_k if pool.initial_stock == pool.carrying_capacity else min(pool.initial_stock, new_k)
    else:
        new_s0 = pool.initial_stock
    return replace(pool, initial_stock=new_s0, carrying_capacity=new_k)


@dataclass(frozen=True)
class SweepCell:
    """Single unit of work inside a factorial multi-seed, multi-scenario experiment sweep."""

    cell_id: str
    scenario_path: str
    seed: int
    provider: str | None = None
    model: str | None = None
    llm_override: dict[str, Any] | None = None
    scenario_overrides: dict[str, Any] | None = None
    pool_overrides: dict[str, int] | None = None


def _load_manifest_progress(manifest_path: Path) -> tuple[set[str], int, float, bool]:
    completed: set[str] = set()
    spent_tokens = 0
    spent_cost = 0.0
    has_cost = False
    if not manifest_path.is_file():
        return completed, spent_tokens, spent_cost, has_cost

    for line in manifest_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("status") == "completed":
            completed.add(str(row["cell_id"]))
        spent_tokens += int(row.get("total_tokens") or 0)
        if row.get("cost_usd") is not None:
            spent_cost += float(row["cost_usd"])
            has_cost = True
    return completed, spent_tokens, spent_cost, has_cost


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


async def run_sweep(
    cells: list[SweepCell],
    sweep_dir: Path | str,
    *,
    max_parallel_runs: int = 2,
    max_cost_usd: float | None = None,
    max_total_tokens: int | None = None,
    use_mock: bool = False,
) -> dict[str, Any]:
    """Execute factorial sweep cells concurrently with shared endpoint rate limiters and resumable budgets."""
    resolved_dir = Path(sweep_dir).resolve()
    resolved_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = resolved_dir / "manifest.jsonl"

    completed_ids, spent_tokens, spent_cost, has_cost = _load_manifest_progress(manifest_path)
    sem = asyncio.Semaphore(max(1, max_parallel_runs))
    budget_lock = asyncio.Lock()
    # One shared adaptive RPM/TPM limiter map across ALL parallel runs in this sweep.
    shared_rate_limiters: dict[tuple[str, str], TokenBucketRateLimiter] = {}
    new_rows: list[dict[str, Any]] = []

    async def _run_one(cell: SweepCell) -> None:
        nonlocal spent_tokens, spent_cost, has_cost
        if cell.cell_id in completed_ids:
            return

        async with sem:
            async with budget_lock:
                cost_exceeded = max_cost_usd is not None and has_cost and spent_cost >= max_cost_usd
                tok_exceeded = max_total_tokens is not None and spent_tokens >= max_total_tokens
                if cost_exceeded or tok_exceeded:
                    reason = (
                        f"sweep_max_cost_usd ({spent_cost:.4f} >= {max_cost_usd:.4f})"
                        if cost_exceeded
                        else f"sweep_max_total_tokens ({spent_tokens} >= {max_total_tokens})"
                    )
                    row = {
                        "timestamp": datetime.now(UTC).isoformat(),
                        "cell_id": cell.cell_id,
                        "seed": cell.seed,
                        "status": "paused_budget_cap",
                        "pause_reason": reason,
                        "cumulative_sweep_tokens": spent_tokens,
                        "cumulative_sweep_cost_usd": round(spent_cost, 6) if has_cost else None,
                    }
                    _append_jsonl(manifest_path, row)
                    new_rows.append(row)
                    return

            merged_llm = dict(cell.llm_override or {})
            if cell.model:
                merged_llm["model"] = cell.model
            provider_override = "mock" if use_mock else cell.provider

            scenario = load_scenario(
                cell.scenario_path,
                provider_override=provider_override,
                llm_override=merged_llm or None,
            )
            sc_updates: dict[str, Any] = {"seed": cell.seed, "name": cell.cell_id}
            if cell.scenario_overrides:
                sc_updates.update(cell.scenario_overrides)
            if cell.pool_overrides:
                sc_updates["pool"] = apply_pool_overrides(
                    scenario.pool,
                    initial_stock=cell.pool_overrides.get("initial_stock"),
                    carrying_capacity=cell.pool_overrides.get("carrying_capacity"),
                )
            scenario = replace(scenario, **sc_updates)

            try:
                async with SimulationRunner(
                    scenario=scenario,
                    runs_dir=resolved_dir / "runs",
                    use_mock_llm=use_mock or provider_override == "mock",
                    printer=lambda _: None,
                    shared_rate_limiters=shared_rate_limiters,
                ) as runner:
                    summary = await runner.run()

                async with budget_lock:
                    spent_tokens += summary.total_tokens
                    if summary.total_cost_usd is not None:
                        spent_cost += summary.total_cost_usd
                        has_cost = True
                    cum_tokens = spent_tokens
                    cum_cost = round(spent_cost, 6) if has_cost else None

                status = "paused_human_review" if summary.paused else "completed"
                row = {
                    "timestamp": datetime.now(UTC).isoformat(),
                    "cell_id": cell.cell_id,
                    "scenario_path": cell.scenario_path,
                    "seed": cell.seed,
                    "status": status,
                    "pause_reason": summary.pause_reason,
                    "run_dir": str(summary.run_dir),
                    "checkpoint_path": str(summary.checkpoint_path) if summary.checkpoint_path else None,
                    "seasons_completed": summary.seasons_completed,
                    "final_pool": summary.final_pool,
                    "collapsed": summary.collapsed,
                    "total_tokens": summary.total_tokens,
                    "cost_usd": summary.total_cost_usd,
                    "per_agent_usage": summary.per_agent_usage,
                    "cumulative_sweep_tokens": cum_tokens,
                    "cumulative_sweep_cost_usd": cum_cost,
                }
            except Exception as exc:  # noqa: BLE001 - isolate cell failures inside sweep
                row = {
                    "timestamp": datetime.now(UTC).isoformat(),
                    "cell_id": cell.cell_id,
                    "scenario_path": cell.scenario_path,
                    "seed": cell.seed,
                    "status": "failed",
                    "error": f"{type(exc).__name__}: {exc}",
                    "cumulative_sweep_tokens": spent_tokens,
                    "cumulative_sweep_cost_usd": round(spent_cost, 6) if has_cost else None,
                }

            _append_jsonl(manifest_path, row)
            new_rows.append(row)

    await asyncio.gather(*(_run_one(cell) for cell in cells))

    # Build aggregate sweep_summary.json across the entire manifest (including resumed runs).
    all_rows = [
        json.loads(line)
        for line in manifest_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ] if manifest_path.is_file() else []
    status_counts: dict[str, int] = {}
    per_agent_sweep: dict[str, dict[str, Any]] = {}
    total_sweep_tokens = 0
    total_sweep_cost = 0.0
    any_cost = False

    for r in all_rows:
        st = str(r.get("status") or "unknown")
        status_counts[st] = status_counts.get(st, 0) + 1
        total_sweep_tokens += int(r.get("total_tokens") or 0)
        if r.get("cost_usd") is not None:
            total_sweep_cost += float(r["cost_usd"])
            any_cost = True
        for aid, u in (r.get("per_agent_usage") or {}).items():
            agg = per_agent_sweep.setdefault(
                aid,
                {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "reasoning_tokens": 0, "truncations": 0, "cost_usd": 0.0, "has_cost": False},
            )
            agg["calls"] += int(u.get("calls") or 0)
            agg["prompt_tokens"] += int(u.get("prompt_tokens") or 0)
            agg["completion_tokens"] += int(u.get("completion_tokens") or 0)
            agg["total_tokens"] += int(u.get("total_tokens") or 0)
            agg["reasoning_tokens"] += int(u.get("reasoning_tokens") or 0)
            agg["truncations"] += int(u.get("truncations") or 0)
            if u.get("has_cost"):
                agg["cost_usd"] = round(agg["cost_usd"] + float(u.get("cost_usd") or 0.0), 6)
                agg["has_cost"] = True

    summary_payload = {
        "updated_at": datetime.now(UTC).isoformat(),
        "sweep_dir": str(resolved_dir),
        "manifest_path": str(manifest_path),
        "planned_cells": len(cells),
        "processed_this_invocation": len(new_rows),
        "status_counts": status_counts,
        "total_tokens": total_sweep_tokens,
        "total_cost_usd": round(total_sweep_cost, 6) if any_cost else None,
        "limits": {
            "max_cost_usd": max_cost_usd,
            "max_total_tokens": max_total_tokens,
        },
        "per_agent_usage": per_agent_sweep,
    }
    (resolved_dir / "sweep_summary.json").write_text(
        json.dumps(summary_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return summary_payload
