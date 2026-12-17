"""CLI entrypoint (`agg-sim`) for Constitutional Aggregation Lab runs, sweeps, inspection, and CSV export."""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
import sys
from typing import Any

from agg_sim.audit import export_run_to_csv, format_trace_inspection
from agg_sim.config import load_constitutional_scenario
from agg_sim.runner import ConstitutionalRunner
from agg_sim.sweep import AggSweepCell, run_agg_sweep
from fishing_sim.config.workflow_loader import load_dotenv_file


_PROVIDER_CHOICES = ["nvidia_nim", "openrouter", "openai", "google_ai_studio", "vllm", "openai_compatible", "mock"]
_EFFORT_CHOICES = ["none", "minimal", "low", "medium", "high", "xhigh", "max"]
_WIRE_MODES = ["full", "compact", "off"]
_LABEL_MODES = ["blinded", "named"]
_VOTING_RULES = ["unanimity", "supermajority", "majority"]


def _add_common_args(cmd: argparse.ArgumentParser) -> None:
    cmd.add_argument("--provider", choices=_PROVIDER_CHOICES, default=None, help="Override LLM provider across agents")
    cmd.add_argument("--model", default=None, help="Override LLM model ID across agents")
    cmd.add_argument("--base-url", default=None, help="Override LLM base_url across agents")
    cmd.add_argument("--reasoning-effort", choices=_EFFORT_CHOICES, default=None, help="Override reasoning_effort")
    cmd.add_argument("--reasoning-budget", type=int, default=None, help="Override reasoning_budget tokens")
    cmd.add_argument("--max-tokens", type=int, default=None, help="Override max_tokens cap")
    cmd.add_argument("--rpm-limit", type=float, default=None, help="Override RPM token-bucket limit")
    cmd.add_argument("--tpm-limit", type=int, default=None, help="Override TPM token-bucket limit")
    cmd.add_argument("--label-mode", choices=_LABEL_MODES, default=None, help="Rule labeling mode: blinded (Rule A..E) or named")
    cmd.add_argument(
        "--voting-rule",
        choices=_VOTING_RULES,
        default=None,
        help="Constitutional voting threshold: unanimity (100%%), supermajority (>=ratio), or majority (>50%%)",
    )
    cmd.add_argument(
        "--supermajority-ratio",
        type=float,
        default=None,
        help="Threshold ratio in (0.5, 1.0) used when --voting-rule supermajority (default 0.75)",
    )
    cmd.add_argument(
        "--hide-parameters",
        action="store_true",
        default=None,
        help="Enforce structural non-disclosure of private rates and capability weights during Phase 2 debate",
    )
    cmd.add_argument("--max-debate-cycles", type=int, default=None, help="Override max Phase 2 round-robin cycles")
    cmd.add_argument("--min-quorum-ratio", type=float, default=None, help="Override minimum active quorum ratio (e.g. 0.75)")
    cmd.add_argument("--phase3-seasons", type=int, default=None, help="Override Phase 3 deterministic rollout seasons (default 50)")
    cmd.add_argument("--wire-log-mode", choices=_WIRE_MODES, default=None, help="A2A wire log mode (full|compact|off)")
    cmd.add_argument("--max-cost-usd", type=float, default=None, help="Progressive USD cap checked between cycles/cells")
    cmd.add_argument("--max-total-tokens", type=int, default=None, help="Progressive token cap checked between cycles/cells")
    cmd.add_argument("--mock", action="store_true", help="Run offline deterministic mock constitutional agents")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agg-sim",
        description="Constitutional Aggregation Lab: Veil-of-ignorance 3-phase multi-agent governance CLI over A2A",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run_cmd = sub.add_parser("run", help="Run a single 3-phase constitutional aggregation simulation")
    run_cmd.add_argument("--scenario", required=True, help="Path to agg_sim scenario YAML file")
    run_cmd.add_argument("--seed", type=int, default=None, help="Override PRNG seed")
    run_cmd.add_argument("--runs-dir", default="runs/agg_sim", help="Directory where run logs are stored")
    _add_common_args(run_cmd)
    run_cmd.add_argument("--quiet", action="store_true", help="Suppress per-turn stdout logs")

    sweep_cmd = sub.add_parser("sweep", help="Run resumable parallel multi-seed constitutional sweeps")
    sweep_cmd.add_argument(
        "--scenario",
        action="append",
        required=True,
        help="Scenario YAML path (pass multiple times to sweep across arms)",
    )
    sweep_cmd.add_argument("--seeds", nargs="+", type=int, default=[42, 43], help="Seed list for replication")
    sweep_cmd.add_argument("--sweep-dir", default="runs/agg_sim_sweep", help="Output directory for manifest.jsonl and runs/")
    sweep_cmd.add_argument("--max-parallel", type=int, default=2, help="Max concurrent simulation runs")
    _add_common_args(sweep_cmd)

    inspect_cmd = sub.add_parser("inspect", help="Inspect private CoT, belief trajectories, and public actions")
    inspect_cmd.add_argument("run_dir", help="Path to saved agg_sim run directory")
    inspect_cmd.add_argument("--agent", default=None, help="Filter by agent_id")
    inspect_cmd.add_argument("--cycle", type=int, default=None, help="Filter by Phase 2 cycle number")
    inspect_cmd.add_argument("--no-raw-thinking", action="store_true", help="Hide native raw_thinking")

    export_cmd = sub.add_parser("export", help="Export saved agg_sim run logs and counterfactual oracle to flat CSVs")
    export_cmd.add_argument("run_dir", help="Path to saved agg_sim run directory")
    export_cmd.add_argument("--out-dir", default=None, help="Output directory (defaults to <run_dir>/exports)")

    return parser


def _collect_llm_override(args: argparse.Namespace) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in ("model", "base_url", "reasoning_effort", "reasoning_budget", "max_tokens", "rpm_limit", "tpm_limit"):
        val = getattr(args, key, None)
        if val is not None:
            out[key] = val
    if getattr(args, "hide_parameters", None):
        out["allow_parameter_disclosure"] = False
    return out


def _collect_scenario_overrides(args: argparse.Namespace) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in (
        "label_mode",
        "voting_rule",
        "supermajority_ratio",
        "max_debate_cycles",
        "min_quorum_ratio",
        "phase3_seasons",
        "wire_log_mode",
        "max_cost_usd",
        "max_total_tokens",
    ):
        val = getattr(args, key, None)
        if val is not None:
            out[key] = val
    if getattr(args, "hide_parameters", None):
        out["allow_parameter_disclosure"] = False
    return out


def main(argv: Sequence[str] | None = None) -> int:
    load_dotenv_file()
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.command == "run":
        provider_override = "mock" if args.mock else args.provider
        llm_ov = _collect_llm_override(args)
        sc_ov = _collect_scenario_overrides(args)
        if args.seed is not None:
            sc_ov["seed"] = args.seed

        scenario = load_constitutional_scenario(
            args.scenario,
            provider_override=provider_override,
            llm_override=llm_ov or None,
        )
        if sc_ov:
            scenario = replace(scenario, **sc_ov)

        printer = (lambda _msg: None) if args.quiet else print
        runner = ConstitutionalRunner(
            scenario=scenario,
            runs_dir=Path(args.runs_dir),
            use_mock_llm=args.mock or provider_override == "mock",
            printer=printer,
        )
        summary = asyncio.run(runner.run())
        if args.quiet:
            print(
                f"{summary.run_dir} | status={summary.status} | chosen={summary.chosen_function} | "
                f"active={summary.active_count}/{summary.roll_call_count} | tokens={summary.total_tokens}"
            )
        return 0 if summary.status != "failed_rollcall" else 2

    if args.command == "sweep":
        provider_override = "mock" if args.mock else args.provider
        llm_ov = _collect_llm_override(args)
        cell_sc_ov = _collect_scenario_overrides(args)
        cell_sc_ov.pop("max_cost_usd", None)
        cell_sc_ov.pop("max_total_tokens", None)

        cells: list[AggSweepCell] = []
        for sc_path in args.scenario:
            stem = Path(sc_path).stem
            for seed in args.seeds:
                cells.append(
                    AggSweepCell(
                        cell_id=f"{stem}_seed{seed}",
                        scenario_path=sc_path,
                        seed=seed,
                        provider=provider_override,
                        model=args.model,
                        llm_override=llm_ov or None,
                        scenario_overrides=cell_sc_ov or None,
                    )
                )

        sweep_summary = asyncio.run(
            run_agg_sweep(
                cells,
                Path(args.sweep_dir),
                max_parallel_runs=args.max_parallel,
                max_cost_usd=args.max_cost_usd,
                max_total_tokens=args.max_total_tokens,
                use_mock=args.mock or provider_override == "mock",
            )
        )
        print(
            f"AggSweep processed {sweep_summary['processed_this_invocation']}/{sweep_summary['planned_cells']} cell(s) | "
            f"status={sweep_summary['status_counts']} | chosen={sweep_summary['chosen_function_counts']} | "
            f"tokens={sweep_summary['total_tokens']} | summary={Path(sweep_summary['sweep_dir']) / 'sweep_summary.json'}"
        )
        return 0

    if args.command == "inspect":
        print(
            format_trace_inspection(
                args.run_dir,
                agent_id=args.agent,
                cycle=args.cycle,
                include_raw_thinking=not args.no_raw_thinking,
            )
        )
        return 0

    if args.command == "export":
        exported = export_run_to_csv(args.run_dir, out_dir=args.out_dir)
        print(
            f"Exported CSVs: traces={exported['traces']} | discourse={exported['discourse']} | "
            f"oracle_worlds={exported['oracle_worlds']}"
        )
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
