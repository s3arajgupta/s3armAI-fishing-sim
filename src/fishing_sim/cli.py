"""CLI entrypoint for running simulations, resuming checkpoints, running sweeps, and exporting CoT traces."""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import replace
from pathlib import Path
import sys
from typing import Any
from collections.abc import Sequence

from fishing_sim.config.workflow_loader import load_dotenv_file, load_scenario
from fishing_sim.logging.audit import export_run_to_csv, format_trace_inspection
from fishing_sim.sim.runner import SimulationRunner
from fishing_sim.sim.sweep import SweepCell, apply_pool_overrides, run_sweep


_PROVIDER_CHOICES = ["nvidia_nim", "openrouter", "openai", "google_ai_studio", "vllm", "openai_compatible", "mock"]
_EFFORT_CHOICES = ["none", "minimal", "low", "medium", "high", "xhigh", "max"]
_WIRE_MODES = ["full", "compact", "off"]


def _add_common_llm_and_governance_args(cmd: argparse.ArgumentParser) -> None:
    cmd.add_argument("--seasons", type=int, default=None, help="Override total seasons")
    cmd.add_argument("--pool", type=int, default=None, help="Override initial integer fish pool (S0)")
    cmd.add_argument(
        "--carrying-capacity",
        "--capacity",
        dest="carrying_capacity",
        type=int,
        default=None,
        help="Override carrying capacity (K); scales initial_stock to K too unless --pool is set",
    )
    cmd.add_argument("--provider", choices=_PROVIDER_CHOICES, default=None, help="Override LLM provider across agents")
    cmd.add_argument("--model", default=None, help="Override LLM model ID across agents")
    cmd.add_argument("--base-url", default=None, help="Override LLM base_url across agents (e.g. Brev/vLLM)")
    cmd.add_argument("--reasoning-effort", choices=_EFFORT_CHOICES, default=None, help="Override reasoning_effort")
    cmd.add_argument("--reasoning-budget", type=int, default=None, help="Override reasoning_budget tokens")
    cmd.add_argument("--max-tokens", type=int, default=None, help="Override max_tokens output+thinking cap")
    cmd.add_argument("--rpm-limit", type=float, default=None, help="Override adaptive requests-per-minute rate limit")
    cmd.add_argument("--tpm-limit", type=int, default=None, help="Override adaptive tokens-per-minute rate limit")
    cmd.add_argument(
        "--capture-belief",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Require structured private belief forecasts on terminal turns (use --no-capture-belief for ablation)",
    )
    cmd.add_argument(
        "--subjective-memory",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Persist private evolving memory_note hypotheses and forecast-vs-outcome feedback across seasons",
    )
    cmd.add_argument("--wire-log-mode", choices=_WIRE_MODES, default=None, help="A2A wire logging verbosity (full|compact|off)")
    cmd.add_argument(
        "--max-cost-usd",
        type=float,
        default=None,
        help="Progressive USD spend checkpoint; pauses cleanly between seasons/cells for human review",
    )
    cmd.add_argument(
        "--max-total-tokens",
        type=int,
        default=None,
        help="Progressive token counter checkpoint; pauses cleanly between seasons/cells for human review",
    )
    cmd.add_argument(
        "--pause-on-truncation",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Pause cleanly at season end for human review whenever any call hits finish_reason=length",
    )
    cmd.add_argument(
        "--mock",
        action="store_true",
        help="Use deterministic offline mock reasoning LLM instead of live remote LLM calls",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fishing-sim",
        description="Isolated LLM-powered Tragedy of the Commons fishing CLI over A2A",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run_cmd = sub.add_parser("run", help="Run a seasonal simulation from a scenario YAML or resume a checkpoint")
    run_cmd.add_argument("--scenario", default=None, help="Path to scenario YAML file (required unless --resume is set)")
    run_cmd.add_argument(
        "--resume",
        default=None,
        help="Path to an existing runs/<run_dir> containing checkpoint.json to resume cleanly",
    )
    run_cmd.add_argument(
        "--negotiation-mode",
        choices=["round_parallel", "sequential"],
        default=None,
        help="Negotiation scheduling mode (default: from scenario YAML, 'round_parallel')",
    )
    run_cmd.add_argument("--runs-dir", default="runs", help="Directory where run logs are stored")
    _add_common_llm_and_governance_args(run_cmd)
    run_cmd.add_argument("--quiet", action="store_true", help="Suppress per-turn stdout logs")

    sweep_cmd = sub.add_parser("sweep", help="Run resumable parallel factorial sweeps across scenarios and seeds")
    sweep_cmd.add_argument(
        "--scenario",
        action="append",
        required=True,
        help="Scenario YAML path (pass multiple times to sweep across multiple arms)",
    )
    sweep_cmd.add_argument("--seeds", nargs="+", type=int, default=[1, 2, 3], help="Seed list for replication")
    sweep_cmd.add_argument("--sweep-dir", default="runs/sweep", help="Output directory for manifest.jsonl and runs/")
    sweep_cmd.add_argument("--max-parallel", type=int, default=2, help="Max concurrent simulation runs")
    _add_common_llm_and_governance_args(sweep_cmd)

    inspect_cmd = sub.add_parser("inspect", help="Inspect ReAct & CoT traces from a saved run")
    inspect_cmd.add_argument("run_dir", help="Path to runs/<timestamp>_<scenario> directory")
    inspect_cmd.add_argument("--agent", default=None, help="Filter by agent_id (e.g. fisher_1)")
    inspect_cmd.add_argument("--season", type=int, default=None, help="Filter by season number")
    inspect_cmd.add_argument(
        "--no-raw-thinking",
        action="store_true",
        help="Hide model raw_thinking and display structured ReAct thoughts only",
    )

    export_cmd = sub.add_parser("export", help="Export saved run JSONL traces and seasons to flat CSVs")
    export_cmd.add_argument("run_dir", help="Path to runs/<timestamp>_<scenario> directory")
    export_cmd.add_argument("--out-dir", default=None, help="Output directory (defaults to <run_dir>/exports)")

    return parser


def _collect_llm_override(args: argparse.Namespace) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if args.model is not None:
        out["model"] = args.model
    if args.base_url is not None:
        out["base_url"] = args.base_url
    if args.reasoning_effort is not None:
        out["reasoning_effort"] = args.reasoning_effort
    if args.reasoning_budget is not None:
        out["reasoning_budget"] = args.reasoning_budget
    if args.max_tokens is not None:
        out["max_tokens"] = args.max_tokens
    if args.rpm_limit is not None:
        out["rpm_limit"] = args.rpm_limit
    if args.tpm_limit is not None:
        out["tpm_limit"] = args.tpm_limit
    return out


def _collect_scenario_overrides(args: argparse.Namespace) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if args.seasons is not None:
        out["seasons"] = args.seasons
    if getattr(args, "negotiation_mode", None) is not None:
        out["negotiation_mode"] = args.negotiation_mode
    if args.capture_belief is not None:
        out["capture_belief"] = args.capture_belief
    if args.subjective_memory is not None:
        out["subjective_memory"] = args.subjective_memory
    if args.wire_log_mode is not None:
        out["wire_log_mode"] = args.wire_log_mode
    if args.max_cost_usd is not None:
        out["max_cost_usd"] = args.max_cost_usd
    if args.max_total_tokens is not None:
        out["max_total_tokens"] = args.max_total_tokens
    if args.pause_on_truncation is not None:
        out["pause_on_truncation"] = args.pause_on_truncation
    return out


def main(argv: Sequence[str] | None = None) -> int:
    load_dotenv_file()
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.command == "run":
        if not args.resume and not args.scenario:
            parser.error("run requires either --scenario <path> or --resume <run_dir>")

        provider_override = "mock" if args.mock else args.provider
        cli_llm_override = _collect_llm_override(args)
        scenario_overrides = _collect_scenario_overrides(args)
        printer = (lambda _: None) if args.quiet else print

        if args.resume:
            runner = SimulationRunner.from_checkpoint(
                args.resume,
                scenario_overrides=scenario_overrides or None,
                llm_override=cli_llm_override or None,
                provider_override=provider_override,
                use_mock_llm=args.mock or provider_override == "mock",
                printer=printer,
            )
        else:
            scenario = load_scenario(
                args.scenario,
                provider_override=provider_override,
                llm_override=cli_llm_override or None,
            )
            if args.pool is not None or args.carrying_capacity is not None:
                scenario = replace(
                    scenario,
                    pool=apply_pool_overrides(
                        scenario.pool,
                        initial_stock=args.pool,
                        carrying_capacity=args.carrying_capacity,
                    ),
                )
            if scenario_overrides:
                scenario = replace(scenario, **scenario_overrides)

            runner = SimulationRunner(
                scenario=scenario,
                runs_dir=Path(args.runs_dir),
                use_mock_llm=args.mock or provider_override == "mock",
                printer=printer,
            )

        summary = asyncio.run(runner.run())
        if args.quiet:
            cost_bit = f" | cost=${summary.total_cost_usd:.4f}" if summary.total_cost_usd is not None else ""
            pause_bit = f" | paused={summary.pause_reason}" if summary.paused else ""
            print(
                f"{summary.run_dir} | seasons={summary.seasons_completed} | "
                f"final_pool={summary.final_pool} | tokens={summary.total_tokens}{cost_bit}{pause_bit}"
            )
        return 0

    if args.command == "sweep":
        provider_override = "mock" if args.mock else args.provider
        cli_llm_override = _collect_llm_override(args)
        # Keep max_cost_usd / max_total_tokens at the sweep level while forwarding other overrides per cell.
        cell_scenario_overrides = _collect_scenario_overrides(args)
        cell_scenario_overrides.pop("max_cost_usd", None)
        cell_scenario_overrides.pop("max_total_tokens", None)

        pool_overrides: dict[str, int] = {}
        if args.pool is not None:
            pool_overrides["initial_stock"] = args.pool
        if args.carrying_capacity is not None:
            pool_overrides["carrying_capacity"] = args.carrying_capacity

        cells: list[SweepCell] = []
        for sc_path in args.scenario:
            stem = Path(sc_path).stem
            for seed in args.seeds:
                cells.append(
                    SweepCell(
                        cell_id=f"{stem}_seed{seed}",
                        scenario_path=sc_path,
                        seed=seed,
                        provider=provider_override,
                        model=args.model,
                        llm_override=cli_llm_override or None,
                        scenario_overrides=cell_scenario_overrides or None,
                        pool_overrides=pool_overrides or None,
                    )
                )

        sweep_summary = asyncio.run(
            run_sweep(
                cells,
                Path(args.sweep_dir),
                max_parallel_runs=args.max_parallel,
                max_cost_usd=args.max_cost_usd,
                max_total_tokens=args.max_total_tokens,
                use_mock=args.mock or provider_override == "mock",
            )
        )
        print(
            f"Sweep processed {sweep_summary['processed_this_invocation']}/{sweep_summary['planned_cells']} cell(s) | "
            f"status={sweep_summary['status_counts']} | tokens={sweep_summary['total_tokens']} | "
            f"summary={Path(sweep_summary['sweep_dir']) / 'sweep_summary.json'}"
        )
        return 0

    if args.command == "inspect":
        output = format_trace_inspection(
            run_dir=Path(args.run_dir),
            agent_id=args.agent,
            season=args.season,
            show_raw_thinking=not args.no_raw_thinking,
        )
        print(output)
        return 0

    if args.command == "export":
        traces_csv, seasons_csv = export_run_to_csv(
            run_dir=Path(args.run_dir),
            out_dir=Path(args.out_dir) if args.out_dir else None,
        )
        print(f"Exported: {traces_csv}")
        if seasons_csv:
            print(f"Exported: {seasons_csv}")
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
