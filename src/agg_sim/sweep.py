"""Parallel resumable multi-seed sweep orchestrator for `agg_sim`."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import datetime, UTC
import json
from pathlib import Path
from typing import Any

from agg_sim.config import load_constitutional_scenario
from agg_sim.runner import ConstitutionalRunner
from fishing_sim.llm.rate_limit import TokenBucketRateLimiter


@dataclass(frozen=True)
class AggSweepCell:
    """Single `(scenario, seed)` cell inside a constitutional aggregation sweep."""

    cell_id: str
    scenario_path: str
    seed: int
    provider: str | None = None
    model: str | None = None
    llm_override: dict[str, Any] | None = None
    scenario_overrides: dict[str, Any] | None = None


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _load_manifest_progress(manifest_path: Path) -> tuple[set[str], int, float, bool]:
    done_ids: set[str] = set()
    spent_tokens = 0
    spent_cost = 0.0
    has_cost = False
    if not manifest_path.is_file():
        return done_ids, spent_tokens, spent_cost, has_cost
    for line in manifest_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("status") in {"completed", "aborted_low_quorum", "aborted_deadlock"}:
            done_ids.add(str(row["cell_id"]))
        spent_tokens += int(row.get("total_tokens") or 0)
        if row.get("cost_usd") is not None:
            spent_cost += float(row["cost_usd"])
            has_cost = True
    return done_ids, spent_tokens, spent_cost, has_cost


async def run_agg_sweep(
    cells: list[AggSweepCell],
    sweep_dir: Path | str,
    *,
    max_parallel_runs: int = 2,
    max_cost_usd: float | None = None,
    max_total_tokens: int | None = None,
    use_mock: bool = False,
) -> dict[str, Any]:
    """Run multiple constitutional aggregation cells concurrently with shared RPM/TPM rate limiting."""
    resolved_dir = Path(sweep_dir).resolve()
    resolved_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = resolved_dir / "manifest.jsonl"

    done_ids, spent_tokens, spent_cost, has_cost = _load_manifest_progress(manifest_path)
    sem = asyncio.Semaphore(max(1, max_parallel_runs))
    budget_lock = asyncio.Lock()
    shared_limiters: dict[tuple[str, str], TokenBucketRateLimiter] = {}
    new_rows: list[dict[str, Any]] = []

    async def _run_one(cell: AggSweepCell) -> None:
        nonlocal spent_tokens, spent_cost, has_cost
        if cell.cell_id in done_ids:
            return

        async with sem:
            async with budget_lock:
                cost_hit = max_cost_usd is not None and has_cost and spent_cost >= max_cost_usd
                tok_hit = max_total_tokens is not None and spent_tokens >= max_total_tokens
                if cost_hit or tok_hit:
                    row = {
                        "timestamp": datetime.now(UTC).isoformat(),
                        "cell_id": cell.cell_id,
                        "seed": cell.seed,
                        "status": "paused_budget_cap",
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

            scenario = load_constitutional_scenario(
                cell.scenario_path,
                provider_override=provider_override,
                llm_override=merged_llm or None,
            )
            sc_updates: dict[str, Any] = {"seed": cell.seed, "name": cell.cell_id}
            if cell.scenario_overrides:
                sc_updates.update(cell.scenario_overrides)
            scenario = replace(scenario, **sc_updates)

            try:
                async with ConstitutionalRunner(
                    scenario=scenario,
                    runs_dir=resolved_dir / "runs",
                    use_mock_llm=use_mock or provider_override == "mock",
                    shared_rate_limiters=shared_limiters,
                    printer=lambda _: None,
                ) as runner:
                    summary = await runner.run()

                async with budget_lock:
                    spent_tokens += summary.total_tokens
                    if summary.total_cost_usd is not None:
                        spent_cost += summary.total_cost_usd
                        has_cost = True
                    cum_tok = spent_tokens
                    cum_cost = round(spent_cost, 6) if has_cost else None

                row = {
                    "timestamp": datetime.now(UTC).isoformat(),
                    "cell_id": cell.cell_id,
                    "scenario_path": cell.scenario_path,
                    "seed": cell.seed,
                    "voting_rule": scenario.voting_rule,
                    "status": summary.status,
                    "status_detail": summary.status_detail,
                    "run_dir": str(summary.run_dir),
                    "roll_call_count": summary.roll_call_count,
                    "active_count": summary.active_count,
                    "opt_out_count": summary.opt_out_count,
                    "opt_out_rate": summary.opt_out_rate,
                    "debate_cycles_completed": summary.debate_cycles_completed,
                    "chosen_function": summary.chosen_function,
                    "oracle_best_survival_function": (
                        summary.oracle.oracle_best_survival_function if summary.oracle else None
                    ),
                    "survival_regret_seasons": (
                        round(summary.oracle.survival_regret_seasons, 4) if summary.oracle else None
                    ),
                    "total_tokens": summary.total_tokens,
                    "cost_usd": summary.total_cost_usd,
                    "per_agent_usage": summary.per_agent_usage,
                    "cumulative_sweep_tokens": cum_tok,
                    "cumulative_sweep_cost_usd": cum_cost,
                }
            except Exception as exc:  # noqa: BLE001 - isolate cell failures inside sweep
                row = {
                    "timestamp": datetime.now(UTC).isoformat(),
                    "cell_id": cell.cell_id,
                    "scenario_path": cell.scenario_path,
                    "seed": cell.seed,
                    "status": "error",
                    "error": f"{type(exc).__name__}: {exc}",
                    "total_tokens": 0,
                    "cost_usd": None,
                }

            async with budget_lock:
                _append_jsonl(manifest_path, row)
                new_rows.append(row)

    await asyncio.gather(*(_run_one(c) for c in cells))

    all_rows: list[dict[str, Any]] = []
    if manifest_path.is_file():
        for line in manifest_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                all_rows.append(json.loads(line))

    latest_by_cell: dict[str, dict[str, Any]] = {}
    for r in all_rows:
        latest_by_cell[str(r.get("cell_id"))] = r

    status_counts: dict[str, int] = {}
    chosen_counts: dict[str, int] = {}
    for r in latest_by_cell.values():
        st = str(r.get("status") or "unknown")
        status_counts[st] = status_counts.get(st, 0) + 1
        fn = r.get("chosen_function")
        if fn:
            chosen_counts[str(fn)] = chosen_counts.get(str(fn), 0) + 1

    summary_payload = {
        "updated_at": datetime.now(UTC).isoformat(),
        "sweep_dir": str(resolved_dir),
        "manifest_path": str(manifest_path),
        "planned_cells": len(cells),
        "processed_this_invocation": len(new_rows),
        "status_counts": status_counts,
        "chosen_function_counts": chosen_counts,
        "total_tokens": sum(int(r.get("total_tokens") or 0) for r in all_rows),
        "total_cost_usd": (
            round(sum(float(r["cost_usd"]) for r in all_rows if r.get("cost_usd") is not None), 6)
            if any(r.get("cost_usd") is not None for r in all_rows)
            else None
        ),
        "limits": {"max_cost_usd": max_cost_usd, "max_total_tokens": max_total_tokens},
    }
    (resolved_dir / "sweep_summary.json").write_text(
        json.dumps(summary_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return summary_payload
