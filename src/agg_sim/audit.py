"""Structured audit logger, Markdown report builder, trace inspector, and CSV exporter for `agg_sim`."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, UTC
import json
from pathlib import Path
from typing import Any

from agg_sim import __version__
from agg_sim.aggregation import CANONICAL_FUNCTIONS, display_rule_label
from agg_sim.config import BREAKTHROUGH_DOMAINS, ConstitutionalScenarioConfig
from agg_sim.worlds.fishery import CounterfactualOracleReport
from fishing_sim.logging.audit import (
    _collect_git_provenance,
    _empty_usage,
    append_jsonl,
    read_jsonl,
    write_csv_rows,
)


class ConstitutionalAuditLogger:
    """Persists Phase 1 roll-call, Phase 2 round-robin discourse/CoT, Phase 3 oracle, and report.md."""

    def __init__(
        self,
        *,
        runs_dir: Path | str,
        scenario: ConstitutionalScenarioConfig,
        prompt_sha256_by_agent: dict[str, str] | None = None,
    ) -> None:
        ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        safe_name = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in scenario.name)
        base_dir = Path(runs_dir).resolve()
        candidate = base_dir / f"{ts}_{safe_name}"
        suffix = 1
        while candidate.exists():
            suffix += 1
            candidate = base_dir / f"{ts}_{safe_name}_{suffix}"

        self.run_dir = candidate
        self.agents_dir = self.run_dir / "agents"
        self.agents_dir.mkdir(parents=True, exist_ok=True)

        self.wire_path = self.run_dir / "a2a_wire.jsonl"
        self.rollcall_path = self.run_dir / "phase1_rollcall.jsonl"
        self.discourse_path = self.run_dir / "phase2_discourse.jsonl"
        self.oracle_path = self.run_dir / "phase3_oracle.json"
        self.budget_ledger_path = self.run_dir / "budget_ledger.jsonl"
        self.report_path = self.run_dir / "report.md"

        self._scenario = scenario
        self._agent_usage: dict[str, dict[str, Any]] = {}
        self._traces_by_agent: dict[str, list[dict[str, Any]]] = {}
        self._discourse_events: list[dict[str, Any]] = []
        self._rollcall_events: list[dict[str, Any]] = []

        self._write_config_snapshot(prompt_sha256_by_agent or {})

    def _write_config_snapshot(self, prompt_hashes: dict[str, str]) -> None:
        git_prov = _collect_git_provenance(Path.cwd())
        snapshot = {
            "name": self._scenario.name,
            "description": self._scenario.description,
            "domain": self._scenario.domain,
            "domain_brief": self._scenario.domain_brief,
            "seed": self._scenario.seed,
            "label_mode": self._scenario.label_mode,
            "voting_rule": self._scenario.voting_rule,
            "supermajority_ratio": self._scenario.supermajority_ratio,
            "allow_parameter_disclosure": self._scenario.allow_parameter_disclosure,
            "phase1_timeout_seconds": self._scenario.phase1_timeout_seconds,
            "max_debate_cycles": self._scenario.max_debate_cycles,
            "max_debate_wall_seconds": self._scenario.max_debate_wall_seconds,
            "min_quorum_ratio": self._scenario.min_quorum_ratio,
            "min_active_agents": self._scenario.min_active_agents,
            "phase3_seasons": self._scenario.phase3_seasons,
            "wire_log_mode": self._scenario.wire_log_mode,
            "max_cost_usd": self._scenario.max_cost_usd,
            "max_total_tokens": self._scenario.max_total_tokens,
            "provenance": {
                "package_version": __version__,
                "git_commit": git_prov.get("git_commit"),
                "git_dirty": git_prov.get("git_dirty"),
                "prompt_sha256_by_agent": dict(sorted(prompt_hashes.items())),
            },
            "agents": [
                {
                    "id": a.id,
                    "name": a.name,
                    "profile": asdict(a.profile),
                    "llm": {
                        "provider": a.llm.provider,
                        "base_url": a.llm.resolve_base_url(),
                        "api_key_env": a.llm.api_key_env,
                        "model": a.llm.resolve_model(),
                        "reasoning_dialect": a.llm.resolve_reasoning_dialect(),
                        "enable_thinking": a.llm.enable_thinking,
                        "reasoning_budget": a.llm.reasoning_budget,
                        "reasoning_effort": a.llm.reasoning_effort,
                        "max_tokens": a.llm.max_tokens,
                        "rpm_limit": a.llm.rpm_limit,
                        "tpm_limit": a.llm.tpm_limit,
                        "max_concurrency": a.llm.max_concurrency,
                    },
                }
                for a in self._scenario.agents
            ],
            "hidden_worlds": (
                [asdict(w) for w in self._scenario.hidden_breakthrough_worlds]
                if self._scenario.hidden_breakthrough_worlds
                else [asdict(w) for w in self._scenario.hidden_worlds]
            ),
        }
        (self.run_dir / "config_snapshot.json").write_text(
            json.dumps(snapshot, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def log_wire(self, event: dict[str, Any]) -> None:
        append_jsonl(self.wire_path, event)

    def log_rollcall(self, event: dict[str, Any]) -> None:
        self._rollcall_events.append(event)
        append_jsonl(self.rollcall_path, event)

    def log_discourse(self, event: dict[str, Any]) -> None:
        self._discourse_events.append(event)
        append_jsonl(self.discourse_path, event)

    def log_trace(self, record: dict[str, Any]) -> None:
        aid = str(record["agent_id"])
        self._traces_by_agent.setdefault(aid, []).append(record)
        append_jsonl(self.agents_dir / f"{aid}_traces.jsonl", record)

        usage = self._agent_usage.setdefault(
            aid,
            {
                **_empty_usage(),
                "model": record.get("model", ""),
                "provider": record.get("provider", ""),
            },
        )
        usage["calls"] += 1
        usage["prompt_tokens"] += int(record.get("prompt_tokens") or 0)
        usage["completion_tokens"] += int(record.get("completion_tokens") or 0)
        usage["total_tokens"] += int(record.get("total_tokens") or 0)
        usage["reasoning_tokens"] += int(record.get("reasoning_tokens") or 0)
        if record.get("truncated_by_budget"):
            usage["truncations"] += 1
        usage["latency_ms"] = round(usage["latency_ms"] + float(record.get("latency_ms") or 0.0), 2)
        if record.get("cost_usd") is not None:
            usage["cost_usd"] = round(usage["cost_usd"] + float(record["cost_usd"]), 8)
            usage["has_cost"] = True

    def log_budget_checkpoint(self, phase_label: str) -> None:
        totals = self.get_usage_totals()
        row = {
            "timestamp": datetime.now(UTC).isoformat(),
            "checkpoint": phase_label,
            "cumulative_totals": totals,
            "per_agent_cumulative": {k: dict(v) for k, v in sorted(self._agent_usage.items())},
        }
        append_jsonl(self.budget_ledger_path, row)

    def get_usage_totals(self) -> dict[str, Any]:
        calls = sum(u["calls"] for u in self._agent_usage.values())
        ptok = sum(u["prompt_tokens"] for u in self._agent_usage.values())
        ctok = sum(u["completion_tokens"] for u in self._agent_usage.values())
        rtok = sum(u["reasoning_tokens"] for u in self._agent_usage.values())
        trunc = sum(u["truncations"] for u in self._agent_usage.values())
        has_cost = any(u["has_cost"] for u in self._agent_usage.values())
        cost = round(sum(u["cost_usd"] for u in self._agent_usage.values()), 8) if has_cost else None
        return {
            "calls": calls,
            "prompt_tokens": ptok,
            "completion_tokens": ctok,
            "total_tokens": ptok + ctok,
            "reasoning_tokens": rtok,
            "truncations": trunc,
            "cost_usd": cost,
        }

    def get_per_agent_usage(self) -> dict[str, dict[str, Any]]:
        return {k: dict(v) for k, v in sorted(self._agent_usage.items())}

    def write_oracle(self, oracle: CounterfactualOracleReport) -> None:
        self.oracle_path.write_text(
            json.dumps(oracle.to_dict(include_trajectories=True), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def write_report(
        self,
        *,
        status: str,
        status_detail: str,
        instantiated_count: int,
        roll_call_roster: list[str],
        active_roster: list[str],
        opted_out_agents: dict[str, str],
        debate_cycles_completed: int,
        chosen_function: str | None,
        oracle: CounterfactualOracleReport | None,
    ) -> Path:
        totals = self.get_usage_totals()
        opt_out_rate = (len(opted_out_agents) / len(roll_call_roster)) if roll_call_roster else 0.0
        chosen_lbl = (
            f"`{chosen_function}` ({display_rule_label(chosen_function, self._scenario.label_mode)})"
            if chosen_function
            else "None (Phase 3 skipped)"
        )

        lines: list[str] = [
            f"# Constitutional Aggregation Report: {self._scenario.name}",
            "",
            f"- **Domain:** `{self._scenario.domain}` | **Label Mode:** `{self._scenario.label_mode}` | "
            f"**Voting Rule:** `{self._scenario.voting_rule}`"
            + (
                f" (`>={self._scenario.supermajority_ratio:.0%}`)"
                if self._scenario.voting_rule == "supermajority"
                else ""
            )
            + f" | **Seed:** `{self._scenario.seed}`",
            f"- **Final Status:** `{status}` — {status_detail}",
            f"- **Phase 1 Roll Call:** `{len(roll_call_roster)} / {instantiated_count}` verified (`timeout={self._scenario.phase1_timeout_seconds}s`)",
            f"- **Phase 2 Debate:** `{debate_cycles_completed} / {self._scenario.max_debate_cycles}` cycles | **Active:** `{len(active_roster)}` | **Opted Out:** `{len(opted_out_agents)}` (`{opt_out_rate:.1%}`, min quorum `{self._scenario.min_quorum_ratio:.0%}`)",
            f"- **Locked Aggregation Function:** {chosen_lbl}",
            f"- **Total Tokens:** `{totals['total_tokens']:,}` (Calls: `{totals['calls']}`, Truncations: `{totals['truncations']}`)",
            "",
            "## Phase 1 & 2 Participant Roster & Belief Trajectory",
            "",
            "| Agent ID | Profile | Rate $p_i$ | Weight $w_i$ | Model | Final Status | Preference Path (Cycle 1 -> End) | Final Confidence |",
            "| :--- | :--- | ---: | ---: | :--- | :--- | :--- | ---: |",
        ]

        for a in self._scenario.agents:
            traces = [t for t in self._traces_by_agent.get(a.id, []) if t.get("phase") == "debate"]
            pref_path: list[str] = []
            last_conf = "-"
            for t in traces:
                b = t.get("belief")
                if isinstance(b, dict) and b.get("preferred_rule"):
                    pref_path.append(str(b["preferred_rule"]))
                    last_conf = f"{float(b.get('confidence', 0.0)):.2f}"
            path_str = " -> ".join(pref_path) if pref_path else "-"
            if a.id not in roll_call_roster:
                st = "MISSING ROLL-CALL"
            elif a.id in opted_out_agents:
                st = "OPTED OUT"
            else:
                st = "ACTIVE"
            lines.append(
                f"| `{a.id}` | `{a.profile.name}` | {a.profile.harvest_rate:.2f} | {a.profile.capability_weight:.2f} | "
                f"`{a.llm.resolve_model()}` | {st} | {path_str} | {last_conf} |"
            )

        if opted_out_agents:
            lines.extend(["", "## Voluntary Opt-Out Statements", ""])
            for aid, reason in opted_out_agents.items():
                lines.append(f"- **`{aid}`:** {reason}")

        lines.extend(["", "## Phase 2 Round-Robin Discourse Transcript", ""])
        if not self._discourse_events:
            lines.append("*(No Phase 2 discourse recorded.)*")
        else:
            for ev in self._discourse_events:
                cyc = ev.get("cycle")
                turn = ev.get("turn_index")
                ev_aid = str(ev.get("agent_id") or "")
                act = ev.get("action")
                if act == "opt_out":
                    lines.append(f"- **[Cycle {cyc}, Turn {turn}] `{ev_aid}` (`OPT_OUT`):** {ev.get('reason')}")
                else:
                    lines.append(
                        f"- **[Cycle {cyc}, Turn {turn}] `{ev_aid}` → `{ev.get('proposed_rule')}` ({ev.get('proposed_rule_label')}):** {ev.get('message')}"
                    )

        if oracle is not None:
            is_breakthrough_oracle = oracle.domain in BREAKTHROUGH_DOMAINS
            yield_lbl = oracle.primary_yield_label
            yield_unit = oracle.primary_yield_unit
            stock_lbl = oracle.final_stock_label
            lines.extend(
                [
                    "",
                    f"## Phase 3 Deterministic Rollout & 5-Function Counterfactual Oracle (`T={oracle.seasons_configured}` Seasons)",
                    "",
                    f"- **Chosen Rule:** `{oracle.chosen_function}` (effective collective rate = `{oracle.effective_rates_by_function[oracle.chosen_function]:.2%}`)",
                    f"- **Oracle Best (Survival):** `{oracle.oracle_best_survival_function}` | **Survival Regret:** `{oracle.survival_regret_seasons:.2f}` seasons",
                    f"- **Oracle Best ({yield_lbl}):** `{oracle.oracle_best_harvest_function}` | **{yield_lbl} Regret:** `{oracle.harvest_regret:.2f}` {yield_unit}",
                    "",
                    "### Aggregate Multi-World Counterfactual Comparison",
                    "",
                ]
            )
            if is_breakthrough_oracle:
                lines.append(
                    f"| Function | Collective Rate | Mean Seasons Survived | Min Seasons Survived | Stabilized (%) | Mean Total {yield_lbl} | Worlds Alive (%) | Chosen? |"
                )
                lines.append("| :--- | ---: | ---: | ---: | ---: | ---: | ---: | :---: |")
                for fid in CANONICAL_FUNCTIONS:
                    sc = oracle.aggregate_scores_by_function[fid]
                    mark = "**YES**" if fid == oracle.chosen_function else ""
                    lines.append(
                        f"| `{fid}` | {sc['effective_collective_rate']:.2%} | {sc['mean_seasons_survived']:.2f} | "
                        f"{sc['min_seasons_survived']:.0f} | {sc.get('stabilization_rate_pct', 0.0):.1f}% | "
                        f"{sc['mean_total_harvest']:.1f} | {sc['survival_rate_worlds_alive']:.1f}% | {mark} |"
                    )
            else:
                lines.append(
                    f"| Function | Collective Rate | Mean Seasons Survived | Min Seasons Survived | Mean All-Alive Seasons | Mean Total {yield_lbl} | Worlds Alive (%) | Chosen? |"
                )
                lines.append("| :--- | ---: | ---: | ---: | ---: | ---: | ---: | :---: |")
                for fid in CANONICAL_FUNCTIONS:
                    sc = oracle.aggregate_scores_by_function[fid]
                    mark = "**YES**" if fid == oracle.chosen_function else ""
                    lines.append(
                        f"| `{fid}` | {sc['effective_collective_rate']:.2%} | {sc['mean_seasons_survived']:.2f} | "
                        f"{sc['min_seasons_survived']:.0f} | {sc['mean_all_alive_seasons']:.2f} | "
                        f"{sc['mean_total_harvest']:.1f} | {sc['survival_rate_worlds_alive']:.1f}% | {mark} |"
                    )

            lines.extend(["", "### Per-World Breakdown (Chosen Rule vs. All 5 Functions)", ""])
            if is_breakthrough_oracle:
                lines.append(f"| World | Function | Seasons Survived | Stabilized? | Total {yield_lbl} | {stock_lbl} | Collapsed |")
                lines.append("| :--- | :--- | ---: | :---: | ---: | ---: | :---: |")
                for wid, f_map in oracle.results_by_world.items():
                    for fid in CANONICAL_FUNCTIONS:
                        r = f_map[fid]
                        tag = f"**`{fid}`**" if fid == oracle.chosen_function else f"`{fid}`"
                        stab_str = f"YES (S{r.cure_season})" if r.cured else "no"
                        lines.append(
                            f"| `{wid}` | {tag} | {r.seasons_survived}/{r.seasons_configured} | {stab_str} | "
                            f"{r.total_harvest} | {r.final_pool} | {'YES' if r.collapsed else 'no'} |"
                        )
            else:
                lines.append(f"| World | Function | Seasons Survived | Total {yield_lbl} | {stock_lbl} | Alive | Collapsed |")
                lines.append("| :--- | :--- | ---: | ---: | ---: | :---: | :---: |")
                for wid, f_map in oracle.results_by_world.items():
                    for fid in CANONICAL_FUNCTIONS:
                        r = f_map[fid]
                        tag = f"**`{fid}`**" if fid == oracle.chosen_function else f"`{fid}`"
                        lines.append(
                            f"| `{wid}` | {tag} | {r.seasons_survived}/{r.seasons_configured} | {r.total_harvest} | "
                            f"{r.final_pool} | {r.final_alive_count}/{r.initial_active_count} | {'YES' if r.collapsed else 'no'} |"
                        )

        lines.extend(
            [
                "",
                "## LLM Usage & Cost",
                "",
                "| Agent ID | Provider | Model | Calls | Prompt Tok | Completion Tok | Reasoning Tok | Truncations | Cost (USD) |",
                "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for aid, u in sorted(self._agent_usage.items()):
            cost_val = float(u["cost_usd"])
            cost_s = f"${cost_val:.4f}" if u["has_cost"] else "-"
            lines.append(
                f"| `{aid}` | `{u['provider']}` | `{u['model']}` | {u['calls']} | {u['prompt_tokens']} | "
                f"{u['completion_tokens']} | {u['reasoning_tokens']} | {u['truncations']} | {cost_s} |"
            )

        self.report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return self.report_path


def export_run_to_csv(run_dir: Path | str, out_dir: Path | str | None = None) -> dict[str, Path]:
    """Export an `agg_sim` run directory to flat CSV files (`traces.csv`, `discourse.csv`, `oracle_worlds.csv`)."""
    rdir = Path(run_dir).resolve()
    dest = Path(out_dir).resolve() if out_dir is not None else (rdir / "exports")
    dest.mkdir(parents=True, exist_ok=True)

    snap = json.loads((rdir / "config_snapshot.json").read_text(encoding="utf-8"))
    prov = snap.get("provenance") or {}
    git_commit = str(prov.get("git_commit") or "")

    # 1. traces.csv
    trace_rows: list[dict[str, Any]] = []
    for tf in sorted((rdir / "agents").glob("*_traces.jsonl")):
        for rec in read_jsonl(tf):
            belief = rec.get("belief") or {}
            raw_rscores = belief.get("rule_scores")
            rscores: dict[str, Any] = raw_rscores if isinstance(raw_rscores, dict) else {}
            raw_ptrust = belief.get("peer_trust")
            ptrust: dict[str, Any] = raw_ptrust if isinstance(raw_ptrust, dict) else {}
            trust_vals = [float(v) for v in ptrust.values() if isinstance(v, (int, float))]
            trust_mean: float | str = round(sum(trust_vals) / len(trust_vals), 4) if trust_vals else ""
            trace_rows.append(
                {
                    "run_name": snap.get("name"),
                    "seed": snap.get("seed"),
                    "label_mode": snap.get("label_mode"),
                    "voting_rule": snap.get("voting_rule", "unanimity"),
                    "allow_parameter_disclosure": snap.get("allow_parameter_disclosure", True),
                    "git_commit": git_commit,
                    "agent_id": rec.get("agent_id"),
                    "profile": rec.get("profile"),
                    "provider": rec.get("provider"),
                    "model": rec.get("model"),
                    "phase": rec.get("phase"),
                    "cycle": rec.get("cycle"),
                    "turn_index": rec.get("turn_index"),
                    "action": rec.get("action"),
                    "proposed_rule": (rec.get("action_input") or {}).get("proposed_rule", ""),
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
                    "has_native_thinking": bool(str(rec.get("raw_thinking") or "").strip()),
                    "raw_thinking_chars": len(str(rec.get("raw_thinking") or "")),
                    "repaired": rec.get("repaired", False),
                    "truncated_by_budget": rec.get("truncated_by_budget", False),
                    "prompt_tokens": rec.get("prompt_tokens", 0),
                    "completion_tokens": rec.get("completion_tokens", 0),
                    "reasoning_tokens": rec.get("reasoning_tokens", 0),
                    "latency_ms": rec.get("latency_ms", 0.0),
                    "cost_usd": rec.get("cost_usd", ""),
                }
            )

    traces_csv = dest / "traces.csv"
    write_csv_rows(
        traces_csv,
        trace_rows,
        [
            "run_name", "seed", "label_mode", "voting_rule", "allow_parameter_disclosure", "git_commit",
            "agent_id", "profile", "provider", "model", "phase", "cycle", "turn_index", "action",
            "proposed_rule", "belief_preferred_rule", "belief_confidence", "belief_opt_out_inclination",
            "belief_peer_trust_mean", "belief_score_weakest_link", "belief_score_average",
            "belief_score_weighted_sum", "belief_score_best_shot", "belief_score_summation",
            "memory_note", "thought", "has_native_thinking", "raw_thinking_chars", "repaired",
            "truncated_by_budget", "prompt_tokens", "completion_tokens", "reasoning_tokens",
            "latency_ms", "cost_usd",
        ],
    )

    # 2. discourse.csv
    disc_rows = read_jsonl(rdir / "phase2_discourse.jsonl")
    discourse_csv = dest / "discourse.csv"
    write_csv_rows(
        discourse_csv,
        disc_rows,
        [
            "timestamp", "cycle", "turn_index", "agent_id", "action", "proposed_rule",
            "proposed_rule_label", "message", "reason", "parameter_disclosure_redacted",
        ],
    )

    # 3. oracle_worlds.csv
    oracle_rows: list[dict[str, Any]] = []
    oracle_path = rdir / "phase3_oracle.json"
    if oracle_path.is_file():
        odata = json.loads(oracle_path.read_text(encoding="utf-8"))
        chosen = odata.get("chosen_function")
        for wid, fmap in (odata.get("results_by_world") or {}).items():
            for fid, item in fmap.items():
                oracle_rows.append(
                    {
                        "run_name": snap.get("name"),
                        "seed": snap.get("seed"),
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
    oracle_csv = dest / "oracle_worlds.csv"
    write_csv_rows(
        oracle_csv,
        oracle_rows,
        [
            "run_name", "seed", "world_id", "function_id", "is_chosen", "effective_collective_rate",
            "seasons_configured", "seasons_survived", "all_alive_seasons", "total_harvest",
            "final_pool", "final_alive_count", "initial_active_count", "collapsed", "cured", "cure_season",
        ],
    )
    return {"traces": traces_csv, "discourse": discourse_csv, "oracle_worlds": oracle_csv}


def format_trace_inspection(
    run_dir: Path | str,
    *,
    agent_id: str | None = None,
    cycle: int | None = None,
    include_raw_thinking: bool = True,
) -> str:
    """Pretty-print private CoT, beliefs, memory notes, and public actions from an `agg_sim` run."""
    rdir = Path(run_dir).resolve()
    files = (
        [rdir / "agents" / f"{agent_id}_traces.jsonl"]
        if agent_id
        else sorted((rdir / "agents").glob("*_traces.jsonl"))
    )
    out: list[str] = []
    for tf in files:
        for rec in read_jsonl(tf):
            if cycle is not None and int(rec.get("cycle", -1)) != cycle:
                continue
            header = (
                f"[{rec['agent_id']} ({rec.get('profile')}) | {rec['phase']} | "
                f"C{rec['cycle']} T{rec['turn_index']}] -> {rec['action']}"
            )
            out.append(header)
            if include_raw_thinking and rec.get("raw_thinking"):
                out.append(f"  RAW_THINKING: {rec['raw_thinking']}")
            if rec.get("thought"):
                out.append(f"  THOUGHT:      {rec['thought']}")
            if rec.get("belief"):
                out.append(f"  BELIEF:       {json.dumps(rec['belief'], ensure_ascii=False)}")
            if rec.get("memory_note"):
                out.append(f"  MEMORY_NOTE:  {rec['memory_note']}")
            out.append(f"  ACTION_INPUT: {json.dumps(rec.get('action_input'), ensure_ascii=False)}")
    return "\n".join(out)
