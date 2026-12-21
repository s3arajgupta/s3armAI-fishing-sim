"""CLI entrypoint (`agg-sim`) for Constitutional Aggregation Lab runs, sweeps, inspection, and CSV export."""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
import sys
from typing import Any

from a2a_core.cli import add_shared_llm_args, collect_llm_override
from a2a_core.llm_config import WIRE_LOG_MODE_CHOICES, load_dotenv_file
from agg_sim.audit import export_run_to_csv, format_trace_inspection
from agg_sim.config import apply_weight_regime, load_constitutional_scenario
from agg_sim.runner import ConstitutionalRunner
from agg_sim.sweep import AggSweepCell, run_agg_sweep


_LABEL_MODES = ["blinded", "named"]
_VOTING_RULES = ["unanimity", "supermajority", "majority"]
_WEIGHT_REGIMES = ["positive", "inverted"]
_ALL_VOTING_MODES = ("majority", "supermajority", "unanimity")
_ALL_WEIGHT_REGIMES = ("positive", "inverted")
_SWEEP_VOTING_CHOICES = ["all", "scenario", *_VOTING_RULES]
_SWEEP_WEIGHT_CHOICES = ["all", "scenario", *_WEIGHT_REGIMES]


def _add_common_args(cmd: argparse.ArgumentParser, *, is_sweep: bool = False) -> None:
    add_shared_llm_args(cmd)
    cmd.add_argument("--label-mode", choices=_LABEL_MODES, default=None, help="Rule labeling mode: blinded (Rule A..E) or named")
    if is_sweep:
        cmd.add_argument(
            "--voting-rule",
            nargs="+",
            choices=_SWEEP_VOTING_CHOICES,
            default=["all"],
            help=(
                "One or more voting modes to sweep: 'all' (default — runs majority, supermajority, and unanimity), "
                "'scenario' (use each YAML's voting_rule), or any subset e.g. '--voting-rule majority unanimity'"
            ),
        )
    else:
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
    if is_sweep:
        cmd.add_argument(
            "--weight-regime",
            nargs="+",
            choices=_SWEEP_WEIGHT_CHOICES,
            default=["all"],
            help=(
                "One or more capability-weight regimes to sweep: 'all' (default — positive 1..K and inverted K..1), "
                "'scenario' (use each YAML's weights as written), or any subset e.g. '--weight-regime positive'"
            ),
        )
    else:
        cmd.add_argument(
            "--weight-regime",
            choices=_WEIGHT_REGIMES,
            default=None,
            help="Optional capability-weight override: positive (1..K ascending by rate) or inverted (K..1 descending by rate)",
        )
    cmd.add_argument(
        "--num-agents",
        type=int,
        default=None,
        help=(
            "Dynamically resize the council to N participants (N >= 2), symmetrically balancing operational tiers "
            "while auto-scaling voting thresholds and fishery carrying capacity"
        ),
    )
    cmd.add_argument("--max-debate-cycles", type=int, default=None, help="Override max Phase 2 round-robin cycles")
    cmd.add_argument("--phase3-seasons", type=int, default=None, help="Override Phase 3 deterministic rollout seasons (default 50)")
    cmd.add_argument("--wire-log-mode", choices=WIRE_LOG_MODE_CHOICES, default=None, help="A2A wire log mode (full|compact|off)")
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
    _add_common_args(sweep_cmd, is_sweep=True)

    inspect_cmd = sub.add_parser("inspect", help="Inspect private CoT, belief trajectories, and public actions")
    inspect_cmd.add_argument("run_dir", help="Path to saved agg_sim run directory")
    inspect_cmd.add_argument("--agent", default=None, help="Filter by agent_id")
    inspect_cmd.add_argument("--cycle", type=int, default=None, help="Filter by Phase 2 cycle number")
    inspect_cmd.add_argument("--no-raw-thinking", action="store_true", help="Hide native raw_thinking")

    export_cmd = sub.add_parser("export", help="Export saved agg_sim run logs and counterfactual oracle to flat CSVs")
    export_cmd.add_argument("run_dir", help="Path to saved agg_sim run directory")
    export_cmd.add_argument("--out-dir", default=None, help="Output directory (defaults to <run_dir>/exports)")

    return parser


_collect_llm_override = collect_llm_override


def _expand_sweep_choices(raw_vals: Sequence[str] | str | None, all_values: tuple[str, ...]) -> tuple[str | None, ...]:
    if raw_vals is None:
        return all_values
    items = [raw_vals] if isinstance(raw_vals, str) else list(raw_vals)
    cleaned = [str(v).strip().lower() for v in items if str(v).strip()]
    if not cleaned or "all" in cleaned:
        return all_values
    if "scenario" in cleaned:
        return (None,)
    return tuple(dict.fromkeys(cleaned))


def _collect_scenario_overrides(args: argparse.Namespace) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in (
        "label_mode",
        "voting_rule",
        "supermajority_ratio",
        "max_debate_cycles",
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
            num_agents_override=args.num_agents,
        )
        if sc_ov:
            scenario = replace(scenario, **sc_ov)
        if args.weight_regime is not None:
            scenario = apply_weight_regime(scenario, args.weight_regime)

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
        raw_sweep_voting = cell_sc_ov.pop("voting_rule", ["all"])
        voting_modes = _expand_sweep_choices(raw_sweep_voting, _ALL_VOTING_MODES)
        weight_regimes = _expand_sweep_choices(args.weight_regime, _ALL_WEIGHT_REGIMES)

        cells: list[AggSweepCell] = []
        for sc_path in args.scenario:
            stem = Path(sc_path).stem
            for vmode in voting_modes:
                for wreg in weight_regimes:
                    for seed in args.seeds:
                        per_cell_ov = dict(cell_sc_ov)
                        id_parts = [stem]
                        if args.num_agents is not None:
                            id_parts.append(f"n{args.num_agents}")
                        if vmode is not None:
                            per_cell_ov["voting_rule"] = vmode
                            id_parts.append(vmode)
                        if wreg is not None:
                            id_parts.append(wreg)
                        id_parts.append(f"seed{seed}")
                        cid = "_".join(id_parts)
                        cells.append(
                            AggSweepCell(
                                cell_id=cid,
                                scenario_path=sc_path,
                                seed=seed,
                                provider=provider_override,
                                model=args.model,
                                llm_override=llm_ov or None,
                                scenario_overrides=per_cell_ov or None,
                                weight_regime=wreg,
                                num_agents=args.num_agents,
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
            f"AggSweep processed {sweep_summary['processed_this_invocation']}/{sweep_summary['planned_cells']} cell(s) "
            f"(total_manifest={sweep_summary['total_cells_in_manifest']}) | "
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
