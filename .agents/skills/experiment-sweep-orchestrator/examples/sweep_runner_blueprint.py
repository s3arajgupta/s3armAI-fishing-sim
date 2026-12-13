"""Reference async sweep orchestrator blueprint for factorial multi-seed A2A experiments.

Demonstrates:
- Running (scenario × provider/model × seed) cells concurrently via asyncio.Semaphore
- Crash-safe resumability via manifest.jsonl
- Hard USD cost budget guard using SimulationSummary.total_cost_usd

Usage (mock dry run):
    python .agents/skills/experiment-sweep-orchestrator/examples/sweep_runner_blueprint.py \
        --scenario configs/scenarios/sustainable_openrouter.yaml \
        --seeds 1 2 3 \
        --mock
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from fishing_sim.config.workflow_loader import load_dotenv_file, load_scenario
from fishing_sim.sim.runner import SimulationRunner


@dataclass(frozen=True)
class SweepCell:
    cell_id: str
    scenario_path: str
    seed: int
    provider: str | None = None
    model: str | None = None


def _load_completed_cells(manifest_path: Path) -> tuple[set[str], float]:
    completed: set[str] = set()
    spent = 0.0
    if not manifest_path.is_file():
        return completed, spent
    for line in manifest_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("status") == "completed":
            completed.add(str(row["cell_id"]))
        if row.get("cost_usd") is not None:
            spent += float(row["cost_usd"])
    return completed, spent


def _append_manifest(manifest_path: Path, row: dict[str, Any]) -> None:
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    with manifest_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


async def run_sweep(
    cells: list[SweepCell],
    sweep_dir: Path,
    *,
    max_parallel_runs: int = 2,
    max_budget_usd: float = 25.0,
    use_mock: bool = False,
) -> list[dict[str, Any]]:
    manifest_path = sweep_dir / "manifest.jsonl"
    completed_ids, spent_usd = _load_completed_cells(manifest_path)
    sem = asyncio.Semaphore(max(1, max_parallel_runs))
    budget_lock = asyncio.Lock()
    results: list[dict[str, Any]] = []

    async def _execute_cell(cell: SweepCell) -> None:
        nonlocal spent_usd
        if cell.cell_id in completed_ids:
            return

        async with sem:
            async with budget_lock:
                if spent_usd >= max_budget_usd:
                    row = {
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "cell_id": cell.cell_id,
                        "status": "skipped_budget_cap",
                        "cumulative_spent_usd": round(spent_usd, 6),
                    }
                    _append_manifest(manifest_path, row)
                    results.append(row)
                    return

            llm_override = {"model": cell.model} if cell.model else None
            provider_override = "mock" if use_mock else cell.provider
            scenario = load_scenario(
                cell.scenario_path,
                provider_override=provider_override,
                llm_override=llm_override,
            )
            scenario = replace(scenario, seed=cell.seed, name=cell.cell_id)

            try:
                async with SimulationRunner(
                    scenario=scenario,
                    runs_dir=sweep_dir / "runs",
                    use_mock_llm=use_mock or provider_override == "mock",
                    printer=lambda _: None,
                ) as runner:
                    summary = await runner.run()

                cell_cost = summary.total_cost_usd or 0.0
                async with budget_lock:
                    spent_usd += cell_cost
                    current_total = round(spent_usd, 6)

                row = {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "cell_id": cell.cell_id,
                    "status": "completed",
                    "seed": cell.seed,
                    "run_dir": str(summary.run_dir),
                    "seasons_completed": summary.seasons_completed,
                    "final_pool": summary.final_pool,
                    "collapsed": summary.collapsed,
                    "cost_usd": summary.total_cost_usd,
                    "cumulative_spent_usd": current_total,
                }
            except Exception as exc:  # noqa: BLE001 - isolate per-cell failure inside sweep
                row = {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "cell_id": cell.cell_id,
                    "status": "failed",
                    "seed": cell.seed,
                    "error": f"{type(exc).__name__}: {exc}",
                }

            _append_manifest(manifest_path, row)
            results.append(row)

    await asyncio.gather(*(_execute_cell(cell) for cell in cells))
    return results


def main() -> int:
    load_dotenv_file()
    parser = argparse.ArgumentParser(description="Run a resumable multi-seed A2A sweep.")
    parser.add_argument("--scenario", required=True, help="Scenario YAML path")
    parser.add_argument("--seeds", nargs="+", type=int, default=[1, 2], help="Seed list")
    parser.add_argument("--provider", default=None, help="Optional provider override")
    parser.add_argument("--model", default=None, help="Optional model override")
    parser.add_argument("--sweep-dir", default="runs/sweep_demo", help="Sweep output root")
    parser.add_argument("--max-parallel", type=int, default=2, help="Max concurrent simulation runs")
    parser.add_argument("--max-budget-usd", type=float, default=25.0, help="Hard USD budget cap")
    parser.add_argument("--mock", action="store_true", help="Offline deterministic mock sweep")
    args = parser.parse_args()

    stem = Path(args.scenario).stem
    cells = [
        SweepCell(
            cell_id=f"{stem}_seed{s}",
            scenario_path=args.scenario,
            seed=s,
            provider=args.provider,
            model=args.model,
        )
        for s in args.seeds
    ]
    rows = asyncio.run(
        run_sweep(
            cells,
            Path(args.sweep_dir),
            max_parallel_runs=args.max_parallel,
            max_budget_usd=args.max_budget_usd,
            use_mock=args.mock,
        )
    )
    print(f"Processed {len(rows)} cell(s); manifest at {Path(args.sweep_dir) / 'manifest.jsonl'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
