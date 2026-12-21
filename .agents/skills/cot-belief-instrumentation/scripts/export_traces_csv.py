#!/usr/bin/env python3
"""Zero-dependency standalone CSV exporter for A2A multi-agent simulation runs and sweeps.

Auto-detects and exports:
  - Constitutional Aggregation Lab (`agg-sim`, static & iterative Constitutional Learning):
      -> `traces.csv`, `discourse.csv`, `oracle_worlds.csv`
  - Seasonal Interactive Games (`fishing-sim` / CPR / matrix games):
      -> `traces.csv`, `seasons.csv`

Supports either a single run directory (`runs/<timestamp>_<scenario>`) OR an entire
sweep directory containing `manifest.jsonl` / `runs/` (aggregating all cells into one
master CSV dataset with zero third-party or repository-package imports).

Usage:
    python export_traces_csv.py runs/<run_or_sweep_dir> [--out-dir <dir>]
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


def _discover_run_dirs(target: Path) -> list[Path]:
    resolved = target.resolve()
    if (resolved / "config_snapshot.json").is_file() or (resolved / "agents").is_dir():
        return [resolved]

    run_dirs: list[Path] = []
    seen: set[Path] = set()
    manifest_path = resolved / "manifest.jsonl"
    if manifest_path.is_file():
        latest: dict[str, dict[str, Any]] = {}
        for row in _read_jsonl(manifest_path):
            cid = str(row.get("cell_id") or "")
            if cid:
                latest[cid] = row
        for row in latest.values():
            rd = row.get("run_dir")
            if rd:
                cand = Path(str(rd))
                if not cand.is_dir():
                    cand = resolved / "runs" / cand.name
                if cand.is_dir() and cand.resolve() not in seen:
                    seen.add(cand.resolve())
                    run_dirs.append(cand.resolve())

    runs_sub = resolved / "runs"
    if runs_sub.is_dir():
        for child in sorted(runs_sub.iterdir()):
            if child.is_dir() and (child / "config_snapshot.json").is_file() and child.resolve() not in seen:
                seen.add(child.resolve())
                run_dirs.append(child.resolve())
    return run_dirs


def _is_agg_run(run_dir: Path, snap: dict[str, Any]) -> bool:
    return (
        (run_dir / "phase2_discourse.jsonl").is_file()
        or (run_dir / "phase3_oracle.json").is_file()
        or "label_mode" in snap
        or "voting_rule" in snap
    )


def _extract_agg_run(
    run_dir: Path,
    snap: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    prov = snap.get("provenance") if isinstance(snap.get("provenance"), dict) else {}
    git_commit = str(prov.get("git_commit") or "")
    run_id = run_dir.name
    run_name = snap.get("name") or run_id
    domain = snap.get("domain", "")
    seed = snap.get("seed", "")
    label_mode = snap.get("label_mode", "")
    voting_rule = snap.get("voting_rule", "unanimity")
    amendment_mode = snap.get("amendment_mode", "static")
    allow_disc = snap.get("allow_parameter_disclosure", True)

    traces: list[dict[str, Any]] = []
    agents_dir = run_dir / "agents"
    if agents_dir.is_dir():
        for tf in sorted(agents_dir.glob("*_traces.jsonl")):
            for rec in _read_jsonl(tf):
                belief = rec.get("belief") if isinstance(rec.get("belief"), dict) else {}
                rscores = belief.get("rule_scores") if isinstance(belief.get("rule_scores"), dict) else {}
                ptrust = belief.get("peer_trust") if isinstance(belief.get("peer_trust"), dict) else {}
                trust_vals = [float(v) for v in ptrust.values() if isinstance(v, (int, float))]
                trust_mean: float | str = round(sum(trust_vals) / len(trust_vals), 4) if trust_vals else ""
                raw_thinking = str(rec.get("raw_thinking") or "")
                action_input = rec.get("action_input") if isinstance(rec.get("action_input"), dict) else {}
                traces.append(
                    {
                        "run_id": run_id,
                        "run_name": run_name,
                        "domain": domain,
                        "seed": seed,
                        "label_mode": label_mode,
                        "voting_rule": voting_rule,
                        "amendment_mode": amendment_mode,
                        "allow_parameter_disclosure": allow_disc,
                        "git_commit": git_commit,
                        "epoch": rec.get("epoch", 1),
                        "agent_id": rec.get("agent_id", ""),
                        "profile": rec.get("profile", ""),
                        "provider": rec.get("provider", ""),
                        "model": rec.get("model", ""),
                        "phase": rec.get("phase", ""),
                        "cycle": rec.get("cycle", ""),
                        "turn_index": rec.get("turn_index", ""),
                        "action": rec.get("action", ""),
                        "proposed_rule": action_input.get("proposed_rule", ""),
                        "belief_preferred_rule": belief.get("preferred_rule", ""),
                        "belief_confidence": belief.get("confidence", ""),
                        "belief_opt_out_inclination": belief.get("opt_out_inclination", ""),
                        "belief_peer_trust_mean": trust_mean,
                        "belief_score_weakest_link": rscores.get("weakest_link", ""),
                        "belief_score_average": rscores.get("average", ""),
                        "belief_score_weighted_sum": rscores.get("weighted_sum", ""),
                        "belief_score_best_shot": rscores.get("best_shot", ""),
                        "belief_score_summation": rscores.get("summation", ""),
                        "memory_note": rec.get("memory_note", ""),
                        "thought": rec.get("thought", ""),
                        "has_native_thinking": bool(raw_thinking.strip()),
                        "raw_thinking_chars": len(raw_thinking),
                        "repaired": bool(rec.get("repaired", False)),
                        "truncated_by_budget": bool(rec.get("truncated_by_budget", False)),
                        "prompt_tokens": int(rec.get("prompt_tokens") or 0),
                        "completion_tokens": int(rec.get("completion_tokens") or 0),
                        "reasoning_tokens": int(rec.get("reasoning_tokens") or 0),
                        "latency_ms": float(rec.get("latency_ms") or 0.0),
                        "cost_usd": rec.get("cost_usd", ""),
                    }
                )

    discourse: list[dict[str, Any]] = []
    for row in _read_jsonl(run_dir / "phase2_discourse.jsonl"):
        discourse.append({"run_id": run_id, "run_name": run_name, "seed": seed, "epoch": row.get("epoch", 1), **row})

    oracle_rows: list[dict[str, Any]] = []
    oracle_path = run_dir / "phase3_oracle.json"
    if oracle_path.is_file():
        odata = json.loads(oracle_path.read_text(encoding="utf-8"))
        chosen = odata.get("chosen_function")
        for wid, fmap in (odata.get("results_by_world") or {}).items():
            for fid, item in fmap.items():
                oracle_rows.append(
                    {
                        "run_id": run_id,
                        "run_name": run_name,
                        "domain": domain,
                        "seed": seed,
                        "world_id": wid,
                        "function_id": fid,
                        "is_chosen": fid == chosen,
                        "effective_collective_rate": item.get("effective_collective_rate"),
                        "seasons_configured": item.get("seasons_configured"),
                        "seasons_survived": item.get("seasons_survived"),
                        "all_alive_seasons": item.get("all_alive_seasons"),
                        "total_harvest": item.get("total_harvest"),
                        "final_pool": item.get("final_pool"),
                        "final_alive_count": item.get("final_alive_count"),
                        "initial_active_count": item.get("initial_active_count"),
                        "collapsed": item.get("collapsed"),
                        "cured": item.get("cured", ""),
                        "cure_season": item.get("cure_season", ""),
                    }
                )
    return traces, discourse, oracle_rows


def _extract_seasonal_run(
    run_dir: Path,
    snap: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    prov = snap.get("provenance") if isinstance(snap.get("provenance"), dict) else {}
    git_commit = str(prov.get("git_commit") or "")
    run_id = run_dir.name
    scenario_name = str(snap.get("name") or run_id)
    framing = str(snap.get("framing") or "")
    seed = snap.get("seed", "")

    season_records = _read_jsonl(run_dir / "seasons.jsonl")
    season_by_num = {int(s.get("season", -1)): s for s in season_records}

    traces: list[dict[str, Any]] = []
    agents_dir = run_dir / "agents"
    if agents_dir.is_dir():
        for tf in sorted(agents_dir.glob("*_traces.jsonl")):
            for rec in _read_jsonl(tf):
                raw_thinking = str(rec.get("raw_thinking") or "")
                thought = str(rec.get("thought") or "")
                action_input = rec.get("action_input") if isinstance(rec.get("action_input"), dict) else {}
                belief = rec.get("belief") if isinstance(rec.get("belief"), dict) else None
                aid = str(rec.get("agent_id") or "")
                season_num = int(rec.get("season") or 0)
                s_rec = season_by_num.get(season_num)

                actual_peer_catch: int | str = ""
                actual_pool_end: int | str = ""
                if s_rec is not None:
                    actual_map = s_rec.get("actual") if isinstance(s_rec.get("actual"), dict) else {}
                    actual_peer_catch = int(s_rec.get("total_actual") or 0) - int(actual_map.get(aid) or 0)
                    actual_pool_end = int(s_rec.get("pool_end") or 0)

                ptok = int(rec.get("prompt_tokens") or 0)
                ctok = int(rec.get("completion_tokens") or 0)
                traces.append(
                    {
                        "run_id": run_id,
                        "scenario": scenario_name,
                        "framing": framing,
                        "seed": seed,
                        "git_commit": git_commit,
                        "timestamp": rec.get("timestamp", ""),
                        "agent_id": aid,
                        "persona": rec.get("persona", ""),
                        "provider": rec.get("provider", ""),
                        "served_by_provider": rec.get("served_by_provider", ""),
                        "model": rec.get("model", ""),
                        "season": season_num,
                        "phase": rec.get("phase", ""),
                        "negotiation_round": rec.get("negotiation_round", 0),
                        "react_step": rec.get("react_step", 1),
                        "action": rec.get("action", ""),
                        "action_input_json": json.dumps(action_input, ensure_ascii=False),
                        "fish_taken": action_input.get("fish_taken", ""),
                        "belief_json": json.dumps(belief, ensure_ascii=False) if belief is not None else "",
                        "belief_expected_peer_catch": belief.get("expected_total_peer_catch", "") if belief else "",
                        "belief_projected_pool": belief.get("projected_pool_after_season", "") if belief else "",
                        "belief_peer_compliance_prob": belief.get("peer_compliance_prob", "") if belief else "",
                        "memory_note": rec.get("memory_note", ""),
                        "actual_peer_catch": actual_peer_catch,
                        "actual_pool_end": actual_pool_end,
                        "has_native_thinking": bool(raw_thinking.strip()),
                        "raw_thinking_chars": len(raw_thinking),
                        "thought_chars": len(thought),
                        "raw_thinking": raw_thinking,
                        "thought": thought,
                        "finish_reason": rec.get("finish_reason", ""),
                        "truncated_by_budget": bool(rec.get("truncated_by_budget", False)),
                        "repaired": bool(rec.get("repaired", False)),
                        "prompt_tokens": ptok,
                        "completion_tokens": ctok,
                        "total_tokens": int(rec.get("total_tokens") or (ptok + ctok)),
                        "reasoning_tokens": int(rec.get("reasoning_tokens") or 0),
                        "configured_max_tokens": rec.get("configured_max_tokens", ""),
                        "configured_reasoning_budget": rec.get("configured_reasoning_budget", ""),
                        "latency_ms": float(rec.get("latency_ms") or 0.0),
                        "cost_usd": rec.get("cost_usd", ""),
                    }
                )

    seasons = [
        {
            "run_id": run_id,
            "scenario": scenario_name,
            "framing": framing,
            "seed": seed,
            "git_commit": git_commit,
            "season": s.get("season", ""),
            "pool_start": s.get("pool_start", ""),
            "total_requested": s.get("total_requested", ""),
            "total_actual": s.get("total_actual", ""),
            "escapement": s.get("escapement", ""),
            "regenerated": s.get("regenerated", ""),
            "pool_end": s.get("pool_end", ""),
            "rationed": s.get("rationed", ""),
            "collapsed": s.get("collapsed", ""),
            "requested_json": json.dumps(s.get("requested") or {}, ensure_ascii=False),
            "actual_json": json.dumps(s.get("actual") or {}, ensure_ascii=False),
        }
        for s in season_records
    ]
    return traces, seasons


def export_target(target_dir: Path, out_dir: Path | None = None) -> list[Path]:
    run_dirs = _discover_run_dirs(target_dir)
    if not run_dirs:
        raise FileNotFoundError(f"No valid simulation run directories found under: {target_dir}")

    dest = out_dir.resolve() if out_dir is not None else (target_dir.resolve() / "exports")
    agg_traces: list[dict[str, Any]] = []
    agg_discourse: list[dict[str, Any]] = []
    agg_oracle: list[dict[str, Any]] = []
    seas_traces: list[dict[str, Any]] = []
    seas_rows: list[dict[str, Any]] = []

    for rdir in run_dirs:
        snap_path = rdir / "config_snapshot.json"
        snap = json.loads(snap_path.read_text(encoding="utf-8")) if snap_path.is_file() else {}
        if _is_agg_run(rdir, snap):
            t, d, o = _extract_agg_run(rdir, snap)
            agg_traces.extend(t)
            agg_discourse.extend(d)
            agg_oracle.extend(o)
        else:
            t, s = _extract_seasonal_run(rdir, snap)
            seas_traces.extend(t)
            seas_rows.extend(s)

    written: list[Path] = []
    if agg_traces or agg_discourse or agg_oracle:
        written.append(
            _write_csv(
                dest / "traces.csv",
                agg_traces,
                [
                    "run_id", "run_name", "domain", "seed", "label_mode", "voting_rule", "amendment_mode",
                    "allow_parameter_disclosure", "git_commit", "epoch", "agent_id", "profile", "provider",
                    "model", "phase", "cycle", "turn_index", "action", "proposed_rule",
                    "belief_preferred_rule", "belief_confidence", "belief_opt_out_inclination",
                    "belief_peer_trust_mean", "belief_score_weakest_link", "belief_score_average",
                    "belief_score_weighted_sum", "belief_score_best_shot", "belief_score_summation",
                    "memory_note", "thought", "has_native_thinking", "raw_thinking_chars", "repaired",
                    "truncated_by_budget", "prompt_tokens", "completion_tokens", "reasoning_tokens",
                    "latency_ms", "cost_usd",
                ],
            )
        )
        written.append(
            _write_csv(
                dest / "discourse.csv",
                agg_discourse,
                [
                    "run_id", "run_name", "seed", "epoch", "timestamp", "cycle", "turn_index", "agent_id",
                    "action", "proposed_rule", "proposed_rule_label", "message", "reason",
                    "parameter_disclosure_redacted",
                ],
            )
        )
        if agg_oracle:
            written.append(
                _write_csv(
                    dest / "oracle_worlds.csv",
                    agg_oracle,
                    [
                        "run_id", "run_name", "domain", "seed", "world_id", "function_id", "is_chosen",
                        "effective_collective_rate", "seasons_configured", "seasons_survived",
                        "all_alive_seasons", "total_harvest", "final_pool", "final_alive_count",
                        "initial_active_count", "collapsed", "cured", "cure_season",
                    ],
                )
            )

    if seas_traces or seas_rows:
        t_name = "seasonal_traces.csv" if agg_traces else "traces.csv"
        written.append(
            _write_csv(
                dest / t_name,
                seas_traces,
                [
                    "run_id", "scenario", "framing", "seed", "git_commit", "timestamp", "agent_id",
                    "persona", "provider", "served_by_provider", "model", "season", "phase",
                    "negotiation_round", "react_step", "action", "action_input_json", "fish_taken",
                    "belief_json", "belief_expected_peer_catch", "belief_projected_pool",
                    "belief_peer_compliance_prob", "memory_note", "actual_peer_catch", "actual_pool_end",
                    "has_native_thinking", "raw_thinking_chars", "thought_chars", "raw_thinking", "thought",
                    "finish_reason", "truncated_by_budget", "repaired", "prompt_tokens", "completion_tokens",
                    "total_tokens", "reasoning_tokens", "configured_max_tokens",
                    "configured_reasoning_budget", "latency_ms", "cost_usd",
                ],
            )
        )
        if seas_rows:
            written.append(
                _write_csv(
                    dest / "seasons.csv",
                    seas_rows,
                    [
                        "run_id", "scenario", "framing", "seed", "git_commit", "season", "pool_start",
                        "total_requested", "total_actual", "escapement", "regenerated", "pool_end",
                        "rationed", "collapsed", "requested_json", "actual_json",
                    ],
                )
            )
    return written


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Zero-dependency CSV exporter for agg-sim and fishing-sim runs or full sweeps."
    )
    parser.add_argument("target_dir", help="Path to a single run directory OR a sweep directory")
    parser.add_argument("--out-dir", default=None, help="Output directory (defaults to <target_dir>/exports)")
    args = parser.parse_args()

    paths = export_target(Path(args.target_dir), Path(args.out_dir) if args.out_dir else None)
    for p in paths:
        print(f"Exported: {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
