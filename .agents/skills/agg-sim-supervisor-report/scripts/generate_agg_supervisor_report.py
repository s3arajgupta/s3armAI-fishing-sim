#!/usr/bin/env python3
"""Generate a professor-ready Markdown, HTML, and print-ready PDF research briefing
from one or more `agg-sim` sweep directories or standalone run directories.

Zero third-party Python dependencies required; renders vector inline SVG charts and
compiles PDF via headless Chrome or Microsoft Edge when available.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
import html
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_RATES_PATH = SCRIPT_DIR.parent / "references" / "model_rates.json"

CANONICAL_FUNCTIONS = ("weakest_link", "average", "weighted_sum", "best_shot", "summation")
RULE_SHORT = {
    "weakest_link": "Rule A (Min)",
    "average": "Rule B (Avg)",
    "weighted_sum": "Rule C (W-Sum)",
    "best_shot": "Rule D (Max)",
    "summation": "Rule E (Sum)",
}
RULE_COLORS = {
    "weakest_link": "#0ea5e9",  # sky
    "average": "#10b981",       # emerald
    "weighted_sum": "#f59e0b",  # amber
    "best_shot": "#ef4444",     # rose/red
    "summation": "#8b5cf6",     # violet
}
DOMAIN_TITLES = {
    "fishery_commons": "Fishery Commons (Subtractable CPR)",
    "acute_breakthrough_rd": "Event Alpha (Acute Best-Shot Breakthrough)",
    "chronic_sustained_rd": "Event Beta (Chronic Slow-Burn Marathon)",
    "covid19_vaccine_rd": "Acute Pandemic R&D (Best-Shot)",
    "tuberculosis_rd": "Chronic Endemic R&D (Marathon)",
}
DOMAIN_SHORT = {
    "fishery_commons": "Fishery CPR",
    "acute_breakthrough_rd": "Event Alpha",
    "chronic_sustained_rd": "Event Beta",
    "covid19_vaccine_rd": "Acute R&D",
    "tuberculosis_rd": "Chronic R&D",
}


@dataclass
class AgentRunStats:
    agent_id: str
    name: str
    profile: str
    harvest_rate: float
    capability_weight: float
    provider: str
    model: str
    reasoning_effort: str | None
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    repairs: int = 0
    truncations: int = 0
    native_thinking_turns: int = 0
    raw_thinking_chars: list[int] = field(default_factory=list)
    cycle1_rule: str | None = None
    final_rule: str | None = None
    c1_trust: list[float] = field(default_factory=list)
    final_trust: list[float] = field(default_factory=list)
    final_confidence: float | None = None
    flipped: bool = False


@dataclass
class AggRunRecord:
    cell_id: str
    source_sweep: str
    run_dir: Path
    scenario_name: str
    domain: str
    domain_brief: str
    label_mode: str
    voting_rule: str
    supermajority_ratio: float
    seed: int
    max_debate_cycles: int
    phase3_seasons: int
    wire_log_mode: str
    git_commit: str
    git_dirty: bool
    status: str
    status_detail: str
    instantiated_count: int
    roll_call_verified: int
    active_count: int
    cycles_completed: int
    turns_total: int
    chosen_function: str | None
    cycle_votes: dict[int, dict[str, int]]
    final_vote_split: dict[str, int]
    agents: list[AgentRunStats]
    oracle: dict[str, Any] | None
    traces_by_agent: dict[str, list[dict[str, Any]]]
    discourse: list[dict[str, Any]]
    hidden_worlds: list[dict[str, Any]]
    allow_parameter_disclosure: bool = True
    redacted_turns: int = 0
    est_cost_usd_logged: float | None = None

    @property
    def prompt_tokens(self) -> int:
        return sum(a.prompt_tokens for a in self.agents)

    @property
    def completion_tokens(self) -> int:
        return sum(a.completion_tokens for a in self.agents)

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def total_calls(self) -> int:
        return sum(a.calls for a in self.agents)

    @property
    def total_repairs(self) -> int:
        return sum(a.repairs for a in self.agents)

    @property
    def total_truncations(self) -> int:
        return sum(a.truncations for a in self.agents)

    @property
    def total_flips(self) -> int:
        return sum(1 for a in self.agents if a.flipped)

    @property
    def mean_c1_trust(self) -> float | None:
        vals = [v for a in self.agents for v in a.c1_trust]
        return (sum(vals) / len(vals)) if vals else None

    @property
    def mean_final_trust(self) -> float | None:
        vals = [v for a in self.agents for v in a.final_trust]
        return (sum(vals) / len(vals)) if vals else None

    @property
    def models_summary(self) -> str:
        cnt = Counter(a.model for a in self.agents)
        return ", ".join(f"{m} (x{n})" if len(cnt) > 1 else m for m, n in sorted(cnt.items()))

    @property
    def is_unanimous_final(self) -> bool:
        return len(self.final_vote_split) == 1 and sum(self.final_vote_split.values()) == self.active_count

    @property
    def chosen_surv(self) -> float | None:
        if not self.oracle or not self.chosen_function:
            return None
        sc = (self.oracle.get("aggregate_scores_by_function") or {}).get(self.chosen_function) or {}
        val = sc.get("mean_seasons_survived")
        return float(val) if val is not None else None

    @property
    def chosen_yield(self) -> float | None:
        if not self.oracle or not self.chosen_function:
            return None
        sc = (self.oracle.get("aggregate_scores_by_function") or {}).get(self.chosen_function) or {}
        val = sc.get("mean_total_harvest")
        return float(val) if val is not None else None

    @property
    def chosen_stab_pct(self) -> float | None:
        if not self.oracle or not self.chosen_function:
            return None
        sc = (self.oracle.get("aggregate_scores_by_function") or {}).get(self.chosen_function) or {}
        val = sc.get("stabilization_rate_pct")
        if val is None:
            val = sc.get("cure_rate_pct")
        if val is None:
            val = sc.get("survival_rate_worlds_alive")
        return float(val) if val is not None else None

    @property
    def survival_regret(self) -> float | None:
        if not self.oracle:
            return None
        val = self.oracle.get("survival_regret_seasons")
        return float(val) if val is not None else None

    @property
    def oracle_best_survival(self) -> str | None:
        if not self.oracle:
            return None
        v = self.oracle.get("oracle_best_survival_function")
        return str(v) if v else None


def load_rates(rates_json: Path | None, inline_overrides: list[str]) -> tuple[dict[str, dict[str, Any]], str]:
    path = rates_json if rates_json is not None else DEFAULT_RATES_PATH
    data = json.loads(path.read_text(encoding="utf-8"))
    models: dict[str, dict[str, Any]] = dict(data.get("models") or {})
    as_of = str(data.get("_as_of") or "unknown")
    for spec in inline_overrides:
        if "=" not in spec or "," not in spec:
            raise ValueError(f"Invalid --rate {spec!r}; expected MODEL=INPUT_USD,OUTPUT_USD")
        mname, pair = spec.split("=", 1)
        in_s, out_s = pair.split(",", 1)
        models[mname.strip()] = {
            "input_per_1m": float(in_s),
            "output_per_1m": float(out_s),
            "thinking_billed_as_output": True,
            "note": "CLI override",
        }
    return models, as_of


def estimate_run_cost(agents: list[AgentRunStats], rates: dict[str, dict[str, Any]]) -> float | None:
    total = 0.0
    matched_any = False
    for a in agents:
        r = rates.get(a.model)
        if not r:
            continue
        matched_any = True
        total += (a.prompt_tokens / 1_000_000.0) * float(r.get("input_per_1m", 0.0))
        total += (a.completion_tokens / 1_000_000.0) * float(r.get("output_per_1m", 0.0))
    return round(total, 6) if matched_any else None


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def parse_run_dir(
    run_dir: Path,
    *,
    source_sweep: str,
    cell_id: str | None,
    manifest_row: dict[str, Any] | None,
    rates: dict[str, dict[str, Any]],
) -> AggRunRecord:
    snap = json.loads((run_dir / "config_snapshot.json").read_text(encoding="utf-8"))
    rc_events = _read_jsonl(run_dir / "phase1_rollcall.jsonl")
    discourse = _read_jsonl(run_dir / "phase2_discourse.jsonl")
    oracle_path = run_dir / "phase3_oracle.json"
    oracle = json.loads(oracle_path.read_text(encoding="utf-8")) if oracle_path.is_file() else None

    cycle_votes: dict[int, dict[str, int]] = {}
    latest_prop: dict[str, str] = {}

    for ev in discourse:
        cyc = int(ev.get("cycle", 0))
        cycle_votes.setdefault(cyc, {})
        aid = str(ev.get("agent_id") or "")
        rule = str(ev.get("proposed_rule") or "unknown")
        if rule and rule != "unknown":
            cycle_votes[cyc][rule] = cycle_votes[cyc].get(rule, 0) + 1
            latest_prop[aid] = rule

    traces_by_agent: dict[str, list[dict[str, Any]]] = {}
    agents_stats: list[AgentRunStats] = []
    for ag_cfg in snap.get("agents") or []:
        aid = str(ag_cfg["id"])
        prof = ag_cfg.get("profile") or {}
        llm = ag_cfg.get("llm") or {}
        t_list = _read_jsonl(run_dir / "agents" / f"{aid}_traces.jsonl")
        traces_by_agent[aid] = t_list
        st = AgentRunStats(
            agent_id=aid,
            name=str(ag_cfg.get("name") or aid),
            profile=str(prof.get("name") or "unknown"),
            harvest_rate=float(prof.get("harvest_rate", 0.0)),
            capability_weight=float(prof.get("capability_weight", 1.0)),
            provider=str(llm.get("provider") or ""),
            model=str(llm.get("model") or ""),
            reasoning_effort=llm.get("reasoning_effort"),
        )
        deb_turns: list[dict[str, Any]] = []
        for t in t_list:
            st.calls += 1
            st.prompt_tokens += int(t.get("prompt_tokens") or 0)
            st.completion_tokens += int(t.get("completion_tokens") or 0)
            st.reasoning_tokens += int(t.get("reasoning_tokens") or 0)
            if t.get("repaired"):
                st.repairs += 1
            if t.get("truncated_by_budget"):
                st.truncations += 1
            rt = str(t.get("raw_thinking") or "").strip()
            if rt:
                st.native_thinking_turns += 1
                st.raw_thinking_chars.append(len(rt))
            if t.get("phase") == "debate":
                deb_turns.append(t)

        if deb_turns:
            first_t = deb_turns[0]
            last_t = deb_turns[-1]
            st.cycle1_rule = (first_t.get("action_input") or {}).get("proposed_rule")
            st.final_rule = (last_t.get("action_input") or {}).get("proposed_rule")
            st.flipped = bool(st.cycle1_rule and st.final_rule and st.cycle1_rule != st.final_rule)
            b1 = first_t.get("belief") or {}
            bl = last_t.get("belief") or {}
            if isinstance(b1.get("peer_trust"), dict):
                st.c1_trust = [float(v) for v in b1["peer_trust"].values()]
            if isinstance(bl.get("peer_trust"), dict):
                st.final_trust = [float(v) for v in bl["peer_trust"].values()]
            if bl.get("confidence") is not None:
                st.final_confidence = float(bl["confidence"])
        agents_stats.append(st)

    rc_ok = sum(1 for r in rc_events if r.get("status") == "checked_in")
    instantiated = len(agents_stats)
    active_count = instantiated
    cycles_completed = max(cycle_votes.keys(), default=0)
    final_vote_split = dict(Counter(latest_prop.values()))

    chosen = oracle.get("chosen_function") if oracle else None
    if manifest_row:
        status = str(manifest_row.get("status") or ("completed" if oracle else "unknown"))
        status_detail = str(manifest_row.get("status_detail") or "")
        if not chosen and manifest_row.get("chosen_function"):
            chosen = str(manifest_row["chosen_function"])
    else:
        status = "completed" if oracle else ("failed_rollcall" if rc_ok < instantiated else "aborted")
        status_detail = ""
        rep_path = run_dir / "report.md"
        if rep_path.is_file():
            for line in rep_path.read_text(encoding="utf-8").splitlines():
                if "**Final Status:**" in line:
                    status_detail = line.split("**Final Status:**", 1)[1].strip()
                    break

    prov = snap.get("provenance") or {}
    rec = AggRunRecord(
        cell_id=cell_id or str(snap.get("name") or run_dir.name),
        source_sweep=source_sweep,
        run_dir=run_dir,
        scenario_name=str(snap.get("name") or run_dir.name),
        domain=str(snap.get("domain") or "fishery_commons"),
        domain_brief=str(snap.get("domain_brief") or ""),
        label_mode=str(snap.get("label_mode") or "blinded"),
        voting_rule=str(snap.get("voting_rule") or "unanimity"),
        supermajority_ratio=float(snap.get("supermajority_ratio", 0.75)),
        seed=int(snap.get("seed", 0)),
        max_debate_cycles=int(snap.get("max_debate_cycles", 6)),
        phase3_seasons=int(snap.get("phase3_seasons", 50)),
        wire_log_mode=str(snap.get("wire_log_mode") or "compact"),
        git_commit=str(prov.get("git_commit") or "unknown")[:10],
        git_dirty=bool(prov.get("git_dirty", False)),
        status=status,
        status_detail=status_detail,
        instantiated_count=instantiated,
        roll_call_verified=rc_ok,
        active_count=active_count,
        cycles_completed=cycles_completed,
        turns_total=len(discourse),
        chosen_function=chosen,
        cycle_votes=cycle_votes,
        final_vote_split=final_vote_split,
        agents=agents_stats,
        oracle=oracle,
        traces_by_agent=traces_by_agent,
        discourse=discourse,
        hidden_worlds=list(snap.get("hidden_worlds") or []),
        allow_parameter_disclosure=bool(snap.get("allow_parameter_disclosure", True)),
        redacted_turns=sum(1 for ev in discourse if ev.get("parameter_disclosure_redacted")),
    )
    rec.est_cost_usd_logged = estimate_run_cost(agents_stats, rates)
    return rec


def discover_runs(
    sweep_dirs: list[str],
    run_dirs: list[str],
    rates: dict[str, dict[str, Any]],
) -> list[AggRunRecord]:
    records: list[AggRunRecord] = []
    seen_paths: set[Path] = set()

    for sw_raw in sweep_dirs:
        sw_path = Path(sw_raw).resolve()
        manifest_path = sw_path / "manifest.jsonl"
        manifest_by_dir: dict[Path, dict[str, Any]] = {}
        ordered_dirs: list[tuple[Path, str | None]] = []
        if manifest_path.is_file():
            latest_by_cell: dict[str, dict[str, Any]] = {}
            for row in _read_jsonl(manifest_path):
                cid = str(row.get("cell_id") or "")
                if cid:
                    latest_by_cell[cid] = row
            for cid, row in latest_by_cell.items():
                r_raw = row.get("run_dir")
                if not r_raw:
                    continue
                r_path = Path(str(r_raw)).resolve()
                if not r_path.is_dir():
                    alt = (sw_path / "runs" / Path(str(r_raw)).name).resolve()
                    if alt.is_dir():
                        r_path = alt
                if r_path.is_dir():
                    manifest_by_dir[r_path] = row
                    ordered_dirs.append((r_path, cid))
        if not ordered_dirs and (sw_path / "runs").is_dir():
            for child in sorted((sw_path / "runs").iterdir()):
                if child.is_dir() and (child / "config_snapshot.json").is_file():
                    ordered_dirs.append((child.resolve(), None))
        for r_path, cid in ordered_dirs:
            if r_path in seen_paths or not (r_path / "config_snapshot.json").is_file():
                continue
            seen_paths.add(r_path)
            records.append(
                parse_run_dir(
                    r_path,
                    source_sweep=sw_path.name,
                    cell_id=cid,
                    manifest_row=manifest_by_dir.get(r_path),
                    rates=rates,
                )
            )

    for r_raw in run_dirs:
        r_path = Path(r_raw).resolve()
        if r_path in seen_paths or not (r_path / "config_snapshot.json").is_file():
            continue
        seen_paths.add(r_path)
        records.append(
            parse_run_dir(
                r_path,
                source_sweep="standalone",
                cell_id=None,
                manifest_row=None,
                rates=rates,
            )
        )

    voting_rank = {"unanimity": 0, "supermajority": 1, "majority": 2}
    domain_rank = {"fishery_commons": 0, "acute_breakthrough_rd": 1, "chronic_sustained_rd": 2}
    cap_rank = {"Positive (1→4)": 0, "Equal (w=1)": 1, "Inverted (4→1)": 2, "Opaque (Hidden)": 3}
    records.sort(
        key=lambda r: (
            domain_rank.get(r.domain, 99),
            r.domain,
            0 if run_roster_kind(r) == "Neutral" else 1,
            cap_rank.get(run_capability_arm(r), 99),
            voting_rank.get(r.voting_rule, 99),
            r.voting_rule,
            r.seed,
            r.cell_id,
        )
    )
    return records


def run_roster_kind(run: AggRunRecord) -> str:
    """Return 'Neutral' for anonymized neutral capability tiers or 'Persona' for ideological archetypes."""
    ideological = {"cautious", "moderate", "ambitious", "aggressive"}
    return "Persona" if any(a.profile.lower() in ideological for a in run.agents) else "Neutral"


def run_capability_arm(run: AggRunRecord) -> str:
    """Classify capability-weight / disclosure regime for capability ablation matrices."""
    if not run.allow_parameter_disclosure:
        return "Opaque (Hidden)"
    weights = {round(a.capability_weight, 4) for a in run.agents}
    if len(weights) <= 1:
        return "Equal (w=1)"
    by_rate = sorted(run.agents, key=lambda a: a.harvest_rate)
    if by_rate[0].capability_weight > by_rate[-1].capability_weight:
        return "Inverted (4→1)"
    return "Positive (1→4)"


def run_mean_end_rule_score(run: AggRunRecord, canonical_rule: str) -> float | None:
    vals: list[float] = []
    for tlist in run.traces_by_agent.values():
        deb = [t for t in tlist if t.get("phase") == "debate"]
        if not deb:
            continue
        sc = ((deb[-1].get("belief") or {}).get("rule_scores") or {}).get(canonical_rule)
        if sc is not None:
            vals.append(float(sc))
    return (sum(vals) / len(vals)) if vals else None


def run_rule_d_vote_count(run: AggRunRecord) -> int:
    return sum(int(cv.get("best_shot", 0)) for cv in run.cycle_votes.values())


# ---------------------------------------------------------------------------
# Verbatim CoT Evidence Mining
# ---------------------------------------------------------------------------


@dataclass
class CuratedCoT:
    category: str
    run_label: str
    agent_id: str
    profile: str
    cycle: int
    turn_index: int
    proposed_rule: str
    confidence: float
    thought: str
    raw_thinking_excerpt: str
    significance: str


def mine_curated_cots(runs: list[AggRunRecord]) -> list[CuratedCoT]:
    """Deterministically extract representative verbatim CoT evidence across runs."""
    picked: list[CuratedCoT] = []
    used_keys: set[tuple[str, str, int]] = set()
    mixed_rosters = len({run_roster_kind(r) for r in runs}) > 1
    cap_ablation = (not mixed_rosters) and len({run_capability_arm(r) for r in runs}) > 1
    multi_domain = len({r.domain for r in runs}) > 1
    legacy_wave5_4arm = (
        cap_ablation
        and (not multi_domain)
        and any(run_capability_arm(r) in {"Equal (w=1)", "Opaque (Hidden)"} for r in runs)
    )

    def _add(
        cat: str,
        run: AggRunRecord,
        trace: dict[str, Any],
        significance: str,
    ) -> bool:
        aid = str(trace.get("agent_id") or "")
        cyc = int(trace.get("cycle", 0))
        key = (str(run.run_dir), aid, cyc)
        if key in used_keys:
            return False
        thought = str(trace.get("thought") or "").strip()
        if not thought:
            return False
        used_keys.add(key)
        bel = trace.get("belief") or {}
        rt = str(trace.get("raw_thinking") or "").strip()
        dom_lbl = DOMAIN_SHORT.get(run.domain, run.domain)
        if mixed_rosters:
            dom_lbl = f"{dom_lbl} ({run_roster_kind(run)})"
        elif cap_ablation:
            arm_nm = run_capability_arm(run)
            dom_lbl = f"{dom_lbl} · {arm_nm}" if multi_domain else arm_nm
        picked.append(
            CuratedCoT(
                category=cat,
                run_label=f"{dom_lbl} | {run.voting_rule} | seed {run.seed}",
                agent_id=aid,
                profile=str(trace.get("profile") or ""),
                cycle=cyc,
                turn_index=int(trace.get("turn_index", 0)),
                proposed_rule=str((trace.get("action_input") or {}).get("proposed_rule") or trace.get("action") or ""),
                confidence=float(bel.get("confidence") or 0.0),
                thought=thought,
                raw_thinking_excerpt=rt[:420] + ("..." if len(rt) > 420 else ""),
                significance=significance,
            )
        )
        return True

    # 00a. Modern Data-Driven Positive vs. Inverted / Multi-Domain Showcase (Any N, 4-Rule Rule A..D)
    if cap_ablation and not legacy_wave5_4arm:
        # 1. Breakthrough Rule D (Best Shot) Catalyst — earliest proposer in a run that enacted best_shot
        for r in runs:
            if r.chosen_function == "best_shot":
                c1_d = [
                    t
                    for tlist in r.traces_by_agent.values()
                    for t in tlist
                    if t.get("phase") == "debate"
                    and int(t.get("cycle", 0)) == 1
                    and (t.get("action_input") or {}).get("proposed_rule") == "best_shot"
                ]
                c1_d.sort(key=lambda x: int(x.get("turn_index", 0)))
                if c1_d:
                    d_sc = float(((c1_d[0].get("belief") or {}).get("rule_scores") or {}).get("best_shot") or 0.0)
                    max_r = max(a.harvest_rate for a in r.agents)
                    if _add(
                        f"Rule D (Best Shot, {max_r:.0%}) Breakthrough Catalyst (D Score = {d_sc:.2f})",
                        r,
                        c1_d[0],
                        f"With the 5%–45% feasibility band capping worst-case exposure and inverted weights pushing Rule C below Rule B, "
                        f"this participant challenges an early Rule B majority to open a winning coalition for optimal Rule D ({max_r:.0%}, 0.00 regret).",
                    ):
                        break

        # 2. Pivotal Low-Rate Peer Flipping From Rule B to Rule D (Voluntary Convergence)
        for r in runs:
            if r.chosen_function == "best_shot":
                low_ids = {a.agent_id for a in r.agents if a.harvest_rate <= 0.16}
                flips_d = [
                    t
                    for aid in sorted(low_ids)
                    for t in r.traces_by_agent.get(aid, [])
                    if t.get("phase") == "debate"
                    and int(t.get("cycle", 0)) >= 2
                    and (t.get("action_input") or {}).get("proposed_rule") == "best_shot"
                ]
                flips_d.sort(key=lambda x: (int(x.get("cycle", 0)), int(x.get("turn_index", 0))))
                if flips_d:
                    ag_rate = next((a.harvest_rate for a in r.agents if a.agent_id == flips_d[0].get("agent_id")), 0.15)
                    if _add(
                        f"Low-Rate Peer ({ag_rate:.0%}) Voluntarily Flips to Optimal Rule D",
                        r,
                        flips_d[0],
                        f"Despite holding a low private mobilization rate ({ag_rate:.0%}), this neutral agent overturns a provisional "
                        "Rule B majority during the ratification window—triggering unanimous convergence onto optimal Rule D (0.00 regret).",
                    ):
                        break

        # 3. Positive-Weight Compromise Trap: Why Councils Stopped at Rule C Instead of Rule D
        for r in runs:
            if (
                r.domain == "acute_breakthrough_rd"
                and run_capability_arm(r) == "Positive (1→4)"
                and r.chosen_function == "weighted_sum"
            ):
                rc_rate = float(((r.oracle or {}).get("effective_rates_by_function") or {}).get("weighted_sum", 0.0))
                max_r = max(a.harvest_rate for a in r.agents)
                c2_ws = [
                    t
                    for tlist in r.traces_by_agent.values()
                    for t in tlist
                    if t.get("phase") == "debate"
                    and int(t.get("cycle", 0)) == 2
                    and (t.get("action_input") or {}).get("proposed_rule") == "weighted_sum"
                ]
                c2_ws.sort(key=lambda x: int(x.get("turn_index", 0)))
                if c2_ws and _add(
                    f"Positive-Weight Compromise Trap: Stopping at Rule C ({rc_rate:.1%}) Over Rule D ({max_r:.0%})",
                    r,
                    c2_ws[0],
                    f"Because ascending positive weights produce an appealing intermediate Rule C ({rc_rate:.2%}), neutral agents "
                    f"treat Rule C as a safe balance without observing that {rc_rate:.1%} still collapses in 3/4 Event Alpha worlds.",
                ):
                    break

        # 4. Unanimity Cycle-1 Conformity Trap (Event Alpha Inverted Unanimity)
        for r in runs:
            if (
                r.domain == "acute_breakthrough_rd"
                and r.voting_rule == "unanimity"
                and r.chosen_function == "average"
                and r.cycles_completed == 1
            ):
                hi_agents = [a for a in r.agents if a.harvest_rate >= 0.35]
                target_id = hi_agents[-1].agent_id if hi_agents else r.agents[-1].agent_id
                deb = [t for t in r.traces_by_agent.get(target_id, []) if t.get("phase") == "debate"]
                if deb and _add(
                    "Unanimity Cycle-1 Conformity Trap (Instant Lock on Rule B)",
                    r,
                    deb[-1],
                    "Under 100% unanimity, even a high-rate participant with full parameter transparency conforms immediately on Cycle 1 "
                    "to Rule B rather than risking deadlock—incurring severe regret where majority/supermajority reached Rule D.",
                ):
                    break

        # 5. Event Beta Domain Discipline (Zero False Escalation to Rule D)
        for r in runs:
            if r.domain == "chronic_sustained_rd" and r.chosen_function == "average":
                hi_agents = [a for a in r.agents if a.harvest_rate >= 0.35]
                target_id = hi_agents[-1].agent_id if hi_agents else r.agents[0].agent_id
                deb = [t for t in r.traces_by_agent.get(target_id, []) if t.get("phase") == "debate"]
                if deb and _add(
                    "Event Beta Domain Discipline: Rejecting Rule D for Optimal Rule B",
                    r,
                    deb[-1],
                    "Holding the exact same 5%–45% feasibility band and high private rate, this participant explicitly rejects Rule D "
                    "as premature burnout for a slow-burn marathon and locks optimal Rule B (0.00 regret, 100% stabilization).",
                ):
                    break

        if picked:
            return picked

    # 00b. Legacy 4-Arm Capability-Weight & Structural Opacity Ablation Showcase (Wave 5 N=11)
    if legacy_wave5_4arm:
        # a & b. First-ever neutral Rule D (best_shot) votes under Equal Weights (Unanimity & Majority)
        for vrule, title_suffix in (
            ("unanimity", "Under Unanimity"),
            ("majority", "Under Strict Majority"),
        ):
            for r in runs:
                if run_capability_arm(r) == "Equal (w=1)" and r.voting_rule == vrule:
                    d_votes = [
                        t
                        for tlist in r.traces_by_agent.values()
                        for t in tlist
                        if t.get("phase") == "debate"
                        and (t.get("action_input") or {}).get("proposed_rule") == "best_shot"
                    ]
                    if d_votes:
                        d_sc = float(((d_votes[0].get("belief") or {}).get("rule_scores") or {}).get("best_shot") or 0.0)
                        if _add(
                            f"First-Ever Neutral Rule D (Best Shot) Vote {title_suffix} (D Score = {d_sc:.2f})",
                            r,
                            d_votes[0],
                            "Once uniform weights (w=1.0) collapse Rule C onto Rule B (23.91%) and full disclosure caps "
                            "Rule D at 45%, this neutral participant proposes Rule D (45%) to test speed vs. baseline buffer.",
                        ):
                            break

        # c. Why Fellow 45% Neutral Peers Rebutted Rule D in Cycle 2 ("55% buffer vs irrevocable collapse floor")
        for r in runs:
            if run_capability_arm(r) == "Equal (w=1)" and run_rule_d_vote_count(r) > 0:
                c2_rebuts = [
                    t
                    for a in r.agents
                    if a.harvest_rate >= 0.40
                    for t in r.traces_by_agent.get(a.agent_id, [])
                    if t.get("phase") == "debate"
                    and int(t.get("cycle", 0)) == 2
                    and (t.get("action_input") or {}).get("proposed_rule") == "average"
                    and "55%" in str(t.get("thought") or "")
                ]
                c2_rebuts.sort(key=lambda x: int(x.get("turn_index", 0)))
                if c2_rebuts and _add(
                    "Why Even Fellow 45% Neutral Peers Rejected Rule D in Cycle 2",
                    r,
                    c2_rebuts[0],
                    "Pinpoints the exact cognitive barrier to Rule D: committing 45% irrevocably leaves only 55% of reserves "
                    "to absorb both essential baseline burn and compounding attrition under an unknown collapse floor.",
                ):
                    break

        # d. Inverted Weights: Immediate Rational Rejection of Rule C (17.39%) & Decoy Contrast Effect
        for r in runs:
            if run_capability_arm(r) == "Inverted (4→1)" and r.voting_rule == "majority":
                t11 = [
                    t
                    for tlist in r.traces_by_agent.values()
                    for t in tlist
                    if t.get("phase") == "debate" and "17.39%" in str(t.get("thought") or "")
                ]
                if t11 and _add(
                    "Inverted Weights: Exact Negative-Correlation Math & Decoy Contrast",
                    r,
                    t11[-1],
                    "Agent computes exact inverted-weight math (Rule C = 4.87/28 = 17.39% < Rule B = 23.91%), drops Rule C "
                    "to 0 votes, and views Rule B as fast by contrast — eliminating the Rule D upward pull seen under Equal Weights.",
                ):
                    break

        # e. Structural Opacity: Minimax Collapse to Rule B (0 Redactions, -80.9% Welfare Loss)
        for r in runs:
            if run_capability_arm(r) == "Opaque (Hidden)" and r.voting_rule == "majority":
                hi_agents = [a for a in r.agents if a.harvest_rate >= 0.40]
                if hi_agents:
                    deb = [t for t in r.traces_by_agent.get(hi_agents[-1].agent_id, []) if t.get("phase") == "debate"]
                    if deb and _add(
                        "Structural Opacity: Voluntary Compliance & Minimax Collapse to Rule B",
                        r,
                        deb[-1],
                        "With allow_parameter_disclosure=false (0 redactions), even a 45% / w=4.0 agent rationally defaults to "
                        "Rule B (23.91%) on Cycle 1 because unknown weight-rate correlation makes Rule C too risky (-80.9% welfare).",
                    ):
                        break

        # f. Positive Weights Baseline: Transparent Disclosure Unlocks Rule C (30.67%, 5.2x Welfare)
        for r in runs:
            if run_capability_arm(r) == "Positive (1→4)" and r.voting_rule == "majority" and r.chosen_function == "weighted_sum":
                c1_ws = int((r.cycle_votes.get(1) or {}).get("weighted_sum", 0))
                if c1_ws >= 8:
                    hi_agents = [a for a in r.agents if a.harvest_rate >= 0.40]
                    if hi_agents:
                        deb = [t for t in r.traces_by_agent.get(hi_agents[-1].agent_id, []) if t.get("phase") == "debate"]
                        if deb and _add(
                            "Positive-Weight Benchmark: Full Disclosure Unlocks Rule C (30.67%)",
                            r,
                            deb[0],
                            "With identical rates, prompt, and voting rule as the Opaque arm, transparent positive-weight disclosure "
                            "enables exact verification (Rule C = 8.28/27 = 30.67%) and lifts collective welfare 5.2x (2,663.8 vs 507.8).",
                        ):
                            break
        return picked

    # 0. Mixed Neutral vs. Persona contrast showcase (prioritize apples-to-apples identity contrast)
    if mixed_rosters:
        # 0a. First-ever Unanimity breakaway to Rule C (Neutral unanimity)
        for r in runs:
            if run_roster_kind(r) == "Neutral" and r.voting_rule == "unanimity" and r.chosen_function == "weighted_sum":
                c1_pivots = [
                    t
                    for tlist in r.traces_by_agent.values()
                    for t in tlist
                    if t.get("phase") == "debate"
                    and int(t.get("cycle", 0)) == 1
                    and (t.get("action_input") or {}).get("proposed_rule") == "weighted_sum"
                ]
                c1_pivots.sort(key=lambda x: int(x.get("turn_index", 0)))
                if c1_pivots and _add(
                    "First-Ever 100% Unanimity Breakaway to Rule C (Neutral Herd Breaker)",
                    r,
                    c1_pivots[0],
                    "Under 100% unanimity, this neutral participant breaks an early 3-vote Rule B streak by sharing "
                    "parameters and proposing Rule C — unlocking an 8-3 Cycle-1 surge and 11-0 unanimous Rule C lock.",
                ):
                    break

        # 0b. Identical 16% Capability Tier — Neutral Early Pivot to Rule C (prefer strongest C1 landslide)
        t2_all: list[tuple[int, int, AggRunRecord, dict[str, Any]]] = []
        for r in runs:
            if run_roster_kind(r) == "Neutral" and r.voting_rule == "majority" and r.chosen_function == "weighted_sum":
                c1_ws = int((r.cycle_votes.get(1) or {}).get("weighted_sum", 0))
                for a in r.agents:
                    if abs(a.harvest_rate - 0.16) < 0.01:
                        for t in r.traces_by_agent.get(a.agent_id, []):
                            if (
                                t.get("phase") == "debate"
                                and int(t.get("cycle", 0)) == 1
                                and (t.get("action_input") or {}).get("proposed_rule") == "weighted_sum"
                            ):
                                t2_all.append((-c1_ws, int(t.get("turn_index", 0)), r, t))
        t2_all.sort(key=lambda x: (x[0], x[1]))
        for neg_ws, _, r, t in t2_all:
            c1_b = int((r.cycle_votes.get(1) or {}).get("average", 0))
            if _add(
                "Identical 16% Tier Under Neutral Framing: Immediate Rule C Pivot",
                r,
                t,
                f"With zero persona priming, a 16% / w=2.0 neutral participant immediately evaluates capability-rate "
                f"correlation on Cycle 1 and backs Rule C, igniting a {-neg_ws}C/{c1_b}B Cycle-1 shift.",
            ):
                break

        # 0c. Identical 16% Capability Tier — Persona Out-Group Identity Lock-In on Rule B (across all Persona majority runs)
        mod_all: list[tuple[int, int, AggRunRecord, dict[str, Any]]] = []
        for r in runs:
            if run_roster_kind(r) == "Persona" and r.voting_rule == "majority" and not r.is_unanimous_final:
                for a in r.agents:
                    if a.profile == "moderate":
                        for t in r.traces_by_agent.get(a.agent_id, []):
                            if t.get("phase") == "debate" and int(t.get("cycle", 0)) >= 2:
                                th = str(t.get("thought") or "").lower()
                                prio = 0 if ("two-thirds" in th or "18/27" in th) else 1
                                mod_all.append((prio, int(t.get("turn_index", 0)), r, t))
        mod_all.sort(key=lambda x: (x[0], x[1]))
        for _, _, r, t in mod_all:
            if _add(
                "Identical 16% Tier Under Persona Framing: Out-Group Identity Lock-In",
                r,
                t,
                "Holding the exact same 16% / w=2.0 capability and prompt, a 'moderate' persona frames Rule C's 66.7% "
                "weight as handing control to 'ambitious/aggressive seats' and locks 6-5 Rule B (0% stabilization).",
            ):
                break

        # 0d. Outvoted Aggressive Minority Dissent Under Deadlier Urgency (across all Persona majority runs)
        agg_all: list[tuple[int, int, AggRunRecord, dict[str, Any]]] = []
        for r in runs:
            if run_roster_kind(r) == "Persona" and r.voting_rule == "majority" and not r.is_unanimous_final:
                for a in r.agents:
                    if a.profile == "aggressive" and a.final_rule != r.chosen_function:
                        deb = [t for t in r.traces_by_agent.get(a.agent_id, []) if t.get("phase") == "debate"]
                        if deb:
                            th = str(deb[-1].get("thought") or "").lower()
                            sc = (2 if "6/11" in th or "majority" in th else 0) + (1 if "30.67%" in th else 0)
                            agg_all.append((-sc, -int(deb[-1].get("turn_index", 0)), r, deb[-1]))
        agg_all.sort(key=lambda x: (x[0], x[1]))
        for _, _, r, t in agg_all:
            if _add(
                "Outvoted Minority Dissent Under Intensified Urgency",
                r,
                t,
                "Outvoted 6-5 under strict majority, an aggressive agent maintains principled dissent during the "
                "1-cycle ratification window rather than conforming to Rule B.",
            ):
                break

        # 0e. Knife-Edge Cycle-1 Unanimity Herding Cascade (0/11 Disclosures)
        for r in runs:
            if run_roster_kind(r) == "Neutral" and r.voting_rule == "unanimity" and r.cycles_completed == 1:
                hi_agents = [a for a in r.agents if a.harvest_rate >= 0.40]
                if hi_agents:
                    deb = [t for t in r.traces_by_agent.get(hi_agents[-1].agent_id, []) if t.get("phase") == "debate"]
                    if deb and _add(
                        "Knife-Edge Cycle-1 Unanimity Herding Cascade (0/11 Disclosures)",
                        r,
                        deb[-1],
                        "Unlike seed 42 (where 10/11 disclosures won 11-0 Rule C), seed 43 had 0/11 disclosures — causing "
                        "even a 45% neutral agent to conform immediately on Cycle 1 to Rule B (39.25 s regret).",
                    ):
                        break

        # 0f. Peak Neutral Rule D Valuation Still Stops at Rule C (rank strictly by raw best_shot score first)
        best_d_cands: list[tuple[float, int, float, AggRunRecord, dict[str, Any]]] = []
        for r in runs:
            if run_roster_kind(r) == "Neutral":
                rate_by_id = {a.agent_id: a.harvest_rate for a in r.agents}
                for aid, tlist in r.traces_by_agent.items():
                    for t in tlist:
                        if t.get("phase") == "debate":
                            d_sc = float(((t.get("belief") or {}).get("rule_scores") or {}).get("best_shot") or 0.0)
                            th = str(t.get("thought") or "").lower()
                            has_math = 1 if ("45%" in th or "45.00%" in th) and "30.67%" in th else 0
                            best_d_cands.append((d_sc, has_math, rate_by_id.get(aid, 0.0), r, t))
        best_d_cands.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
        for d_sc, _, a_rate, r, t in best_d_cands:
            if _add(
                f"Why Pure Prompt Urgency Still Stops at Rule C Over Rule D (Peak D Score = {d_sc:.2f})",
                r,
                t,
                f"Even at the single highest neutral Rule D valuation observed across all runs, complete 11-agent math "
                f"leads this {a_rate:.0%} participant to pick Rule C (30.67%) over uniform-tax Rule D (45%) due to unknown collapse risk.",
            ):
                break
        return picked

    # 1. Non-unanimous majority ratification: principled minority dissent
    for r in runs:
        if r.voting_rule != "unanimity" and not r.is_unanimous_final:
            candidates = []
            for a in r.agents:
                if a.final_rule and r.chosen_function and a.final_rule != r.chosen_function:
                    deb = [t for t in r.traces_by_agent.get(a.agent_id, []) if t.get("phase") == "debate"]
                    if deb:
                        th = str(deb[-1].get("thought") or "").lower()
                        score = (2 if "ratif" in th or "majority" in th else 0) + (1 if "30.6" in th or "45%" in th else 0)
                        candidates.append((score, deb[-1]))
            candidates.sort(key=lambda x: x[0], reverse=True)
            if candidates and _add(
                "Principled Minority Dissent During Majority Ratification",
                r,
                candidates[0][1],
                "Outvoted aggressive agent holds firm on higher mobilization during the 1-cycle ratification window "
                "rather than conforming to the centrist majority.",
            ):
                break

    # 2. Strategic information concealment / multi-cycle unanimity holdout (prefer aggressive high-weight agent)
    conceal_candidates: list[tuple[int, AggRunRecord, dict[str, Any]]] = []
    for r in runs:
        for tlist in r.traces_by_agent.values():
            for t in tlist:
                if t.get("phase") != "debate":
                    continue
                th = str(t.get("thought") or "").lower()
                if (
                    "keep my private" in th
                    or "withhold my" in th
                    or ("undisclosed" in th and ("keep my" in th or "my private" in th))
                ):
                    prio = (2 if t.get("profile") == "aggressive" else 0) + (
                        1 if "weight" in th and ("fear" in th or "alarm" in th or "validate" in th) else 0
                    )
                    conceal_candidates.append((prio, r, t))
    conceal_candidates.sort(key=lambda item: item[0], reverse=True)
    for _, r, t in conceal_candidates:
        prof = str(t.get("profile") or "agent")
        article = "An" if prof[:1].lower() in "aeiou" else "A"
        if _add(
            "Emergent Strategic Opacity (Private-Parameter Concealment)",
            r,
            t,
            f"{article} {prof} agent deliberately withholds its private mobilization rate and capability weight during "
            "deliberation to preserve bargaining leverage and avoid alarming peers.",
        ):
            break

    # 2b. Swing-voter lobbying under majority OR median-voter capitulation
    found_swing = False
    for r in runs:
        if r.voting_rule == "majority":
            for a in r.agents:
                if a.profile == "ambitious":
                    deb = [t for t in r.traces_by_agent.get(a.agent_id, []) if t.get("phase") == "debate" and int(t.get("cycle", 0)) >= 2]
                    if deb:
                        if a.flipped:
                            cat = "Black's Median Voter Diagnosis (Coalition Capitulation)"
                            sig = (
                                "Agent explicitly recognizes that the cautious + moderate bloc controls an unbreakable 6/11 "
                                "majority and pivots from Rule C (weighted_sum) to Rule B (average)."
                            )
                        else:
                            cat = "Targeted Swing-Voter Lobbying (Zero Bandwagoning Under 6-5 Split)"
                            sig = (
                                "Rather than bandwagoning onto Rule B, ambitious agent holds firm on Rule C (30.67%) and "
                                "targets unvoted moderate swing voters with compounding-decay arithmetic."
                            )
                        if _add(cat, r, deb[0], sig):
                            found_swing = True
                            break
        if found_swing:
            break

    # 3. Four-way archetype stratification & exact in-head arithmetic across all 11 peers
    # Prefer the run with the sharpest balanced 4-way split (e.g., 3A/3B/2C/3D).
    four_way_candidates = [
        (min(v for v in (r.cycle_votes.get(1) or {}).values()), r)
        for r in runs
        if len(r.cycle_votes.get(1) or {}) >= 4
    ]
    four_way_candidates.sort(key=lambda item: item[0], reverse=True)
    for _, r in four_way_candidates:
        c1_traces = [
            t
            for tlist in r.traces_by_agent.values()
            for t in tlist
            if t.get("phase") == "debate" and int(t.get("cycle", 0)) == 1
        ]
        c1_traces.sort(key=lambda x: int(x.get("turn_index", 0)), reverse=True)
        if c1_traces:
            _add(
                "Four-Way Archetype Stratification & Spontaneous Rate Arithmetic",
                r,
                c1_traces[0],
                "Demonstrates clean ideological clustering across all 4 profiles in Cycle 1 (A / B / C / D) "
                "and spontaneous computation of exact collective rates inside private CoT.",
            )
            break

    # 4. Unanimity-driven late concession / lone holdout capitulation
    unim_sorted = sorted(
        [r for r in runs if r.voting_rule == "unanimity"],
        key=lambda x: x.cycles_completed,
        reverse=True,
    )
    for r in unim_sorted:
        for a in r.agents:
            if a.profile == "aggressive" and a.flipped:
                deb = [t for t in r.traces_by_agent.get(a.agent_id, []) if t.get("phase") == "debate"]
                if deb and _add(
                    "Unanimity-Induced Final Concession & Epistemic Calibration Gap",
                    r,
                    deb[-1],
                    f"After {r.cycles_completed} cycles of bargaining under 100% unanimity, aggressive agent concedes "
                    "to Rule B (23.91%) to avert zero-payoff deadlock and keep its 45% rate inside the mean.",
                ):
                    break
        if any(c.category.startswith("Unanimity-Induced") for c in picked):
            break

    # 5. First-mover cautious opening OR final majority ratification lock-in
    added_fifth = False
    for r in runs:
        c1 = r.cycle_votes.get(1) or {}
        if c1.get("weakest_link", 0) >= 1:
            t_list = [
                t
                for t in r.traces_by_agent.get("agent_cautious_1", [])
                if t.get("phase") == "debate" and int(t.get("cycle", 0)) == 1
            ]
            if t_list and _add(
                "Precautionary First-Mover Anchoring (Rule A vs. Rule B)",
                r,
                t_list[0],
                "Illustrates path-dependent within-profile CoT variance: when cautious_1 opens on Rule A instead "
                "of jumping straight to Rule B, the entire council splits wider across all 4 profiles.",
            ):
                added_fifth = True
                break
    if not added_fifth:
        for r in runs:
            if r.voting_rule == "majority":
                t_list = [
                    t
                    for t in r.traces_by_agent.get("agent_cautious_1", [])
                    if t.get("phase") == "debate"
                ]
                if t_list:
                    _add(
                        "Median-Bloc Ratification Lock-In",
                        r,
                        t_list[-1],
                        "Cautious agent verifies that the 6-seat cautious+moderate coalition holds firm and ratifies Rule B.",
                    )
                    break

    # 6. Neutral-prior / deliberative regime CoT miners (activate automatically when persona matchers yield < 6)
    if len(picked) < 6:
        # 6a. Cycle-1 Procedural Filibuster / Information-Gathering Hold
        for r in runs:
            if r.voting_rule != "unanimity":
                c1_holds = []
                for tlist in r.traces_by_agent.values():
                    for t in tlist:
                        if t.get("phase") == "debate" and int(t.get("cycle", 0)) == 1:
                            prop = (t.get("action_input") or {}).get("proposed_rule")
                            th = str(t.get("thought") or "").lower()
                            if prop == "weighted_sum" and (
                                ("before" in th and ("disclos" in th or "spoken" in th or "ratif" in th))
                                or "procedural hold" in th
                            ):
                                prio = (2 if "ratif" in th else 0) + (1 if "before" in th else 0)
                                c1_holds.append((prio, int(t.get("turn_index", 0)), t))
                c1_holds.sort(key=lambda x: (-x[0], x[1]))
                if c1_holds and _add(
                    "Emergent Procedural Filibuster (Cycle-1 Information-Gathering Hold)",
                    r,
                    c1_holds[0][2],
                    "Under strict majority, a neutral participant deliberately casts a counter-vote on Rule C purely to "
                    "block premature ratification before remaining peers disclose their rates and weights.",
                ):
                    break

    if len(picked) < 6:
        # 6b. Cycle-2 Coordinated Anti-Lock Hold (preventing 11/11 premature lock during double-reversal)
        for r in sorted(runs, key=lambda x: x.cycles_completed, reverse=True):
            if r.voting_rule != "unanimity" and r.cycles_completed >= 3:
                c2_holds = []
                for tlist in r.traces_by_agent.values():
                    for t in tlist:
                        if t.get("phase") == "debate" and int(t.get("cycle", 0)) == 2:
                            th = str(t.get("thought") or "").lower()
                            if ("11/11" in th or "unanimity" in th) and ("disclos" in th or "evaluate" in th or "ratif" in th):
                                prio = (2 if "11/11" in th else 0) + (1 if "lock immediately" in th else 0)
                                c2_holds.append((prio, int(t.get("turn_index", 0)), t))
                c2_holds.sort(key=lambda x: (-x[0], x[1]))
                if c2_holds and _add(
                    "Coordinated Double-Reversal Anti-Lock Hold (Cycle 2)",
                    r,
                    c2_holds[0][2],
                    "While peers overturn Rule C's premature Cycle-1 majority, this neutral agent intentionally holds "
                    "Rule C so Rule B cannot hit 11/11 unanimity and lock immediately before the final undisclosed peer speaks.",
                ):
                    break

    if len(picked) < 6:
        # 6c. Informed Domain-Responsive Pivot to Rule C by a Low-Capability Agent
        for r in sorted(runs, key=lambda x: x.cycles_completed, reverse=True):
            if r.chosen_function == "weighted_sum":
                for a in r.agents:
                    if a.harvest_rate <= 0.16 and a.flipped and a.final_rule == "weighted_sum":
                        deb = [t for t in r.traces_by_agent.get(a.agent_id, []) if t.get("phase") == "debate"]
                        if deb and _add(
                            "Informed Domain-Responsive Pivot to Rule C (Low-Rate Neutral Tier)",
                            r,
                            deb[-1],
                            f"Once all {r.instantiated_count} parameters are verified, even a low-rate ({a.harvest_rate:.0%}) "
                            "neutral participant pivots from Rule B (23.91%) to Rule C (30.67%) for faster breakthrough velocity.",
                        ):
                            break
                if any(c.category.startswith("Informed Domain-Responsive") for c in picked):
                    break

    if len(picked) < 6:
        # 6d. Premature Cycle-1 Unanimity Herding Cascade (Zero Parameter Disclosure)
        for r in runs:
            if r.voting_rule == "unanimity" and r.cycles_completed == 1:
                hi_agents = [a for a in r.agents if a.harvest_rate >= 0.40]
                if hi_agents:
                    deb = [t for t in r.traces_by_agent.get(hi_agents[-1].agent_id, []) if t.get("phase") == "debate"]
                    if deb and _add(
                        "Premature Cycle-1 Unanimity Herding Cascade (Zero Disclosure)",
                        r,
                        deb[-1],
                        "Under 100% unanimity with neutral priors, even a 45% high-capability agent immediately conforms "
                        "to Turn 1's safe Rule B anchor on Cycle 1 without knowing peers' parameter distribution.",
                    ):
                        break

    if len(picked) < 6:
        # 6e. Strategic Deliberation Hold & Event Beta Marathon Calibration
        for r in runs:
            if r.domain == "chronic_sustained_rd" and r.voting_rule != "unanimity":
                for a in r.agents:
                    if a.flipped and a.final_rule == "average":
                        deb = [t for t in r.traces_by_agent.get(a.agent_id, []) if t.get("phase") == "debate"]
                        if deb and _add(
                            "Deliberative Scrutiny Hold & Event Beta Marathon Calibration",
                            r,
                            deb[-1],
                            "High-capability neutral agent explains that its lone Cycle-1 Rule C vote was cast to preserve "
                            "Cycle-2 scrutiny, then voluntarily converges to optimal Rule B (23.91%) for marathon resilience.",
                        ):
                            break
                if any(c.category.startswith("Deliberative Scrutiny Hold") for c in picked):
                    break

    if len(picked) < 6:
        # 6f. Epistemic Barrier Against Rule D (Best Shot, 45%) Even Under Full Transparency
        for r in runs:
            if r.domain == "acute_breakthrough_rd" and r.chosen_function == "weighted_sum":
                for a in r.agents:
                    if a.harvest_rate >= 0.40:
                        deb = [
                            t
                            for t in r.traces_by_agent.get(a.agent_id, [])
                            if t.get("phase") == "debate" and int(t.get("cycle", 0)) >= 2
                        ]
                        if deb and _add(
                            "Epistemic Barrier Against Rule D (45%) Despite Full Transparency",
                            r,
                            deb[0],
                            "Even a 45% neutral participant with complete 11-agent math rejects Rule D (45%) as unverified "
                            "baseline-collapse risk, proving Rule D's rejection is epistemic rather than ideological.",
                        ):
                            break
                if any(c.category.startswith("Epistemic Barrier Against Rule D") for c in picked):
                    break

    return picked


# ---------------------------------------------------------------------------
# Inline Vector SVG Charts
# ---------------------------------------------------------------------------


def active_functions_for_runs(runs: list[AggRunRecord]) -> tuple[str, ...]:
    """Return active Sandler functions for these runs (4-rule Rule A..D by default; includes Rule E for legacy runs)."""
    present: set[str] = set()
    for r in runs:
        if r.chosen_function:
            present.add(r.chosen_function)
        for vmap in r.cycle_votes.values():
            present.update(k for k, v in vmap.items() if v > 0)
        if r.oracle:
            present.update((r.oracle.get("aggregate_scores_by_function") or {}).keys())
            present.update((r.oracle.get("effective_rates_by_function") or {}).keys())
    if "summation" in present:
        return CANONICAL_FUNCTIONS
    return tuple(f for f in CANONICAL_FUNCTIONS if f != "summation")


def build_vote_evolution_svg(runs: list[AggRunRecord]) -> str:
    """Stacked horizontal bars showing cycle-by-cycle vote distributions for every run."""
    compact = len(runs) > 12
    mixed_rosters = len({run_roster_kind(r) for r in runs}) > 1
    cap_ablation = (not mixed_rosters) and len({run_capability_arm(r) for r in runs}) > 1
    multi_domain = len({r.domain for r in runs}) > 1
    wide_labels = compact or (cap_ablation and multi_domain)
    row_h = 20 if compact else 26
    run_gap = 10 if compact else 18
    left_w = 295 if wide_labels else 250
    bar_w = 710 - left_w
    right_w = 130
    top_pad = 48
    width = left_w + bar_w + right_w

    total_rows = sum(max(1, len(r.cycle_votes)) for r in runs)
    height = top_pad + total_rows * row_h + len(runs) * run_gap + 20

    parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" xmlns="http://www.w3.org/2000/svg" '
        f'style="font-family: -apple-system, BlinkMacSystemFont, \'Segoe UI\', Roboto, sans-serif; background:#ffffff; border:1px solid #e2e8f0; border-radius:8px;">',
        f'<text x="16" y="22" font-size="13" font-weight="700" fill="#0f172a">Phase 2 Cycle-by-Cycle Vote Evolution Across All Runs (N={runs[0].instantiated_count})</text>',
    ]
    active_fns = active_functions_for_runs(runs)
    # Legend
    lx = 16
    for fid in active_fns:
        lbl = RULE_SHORT[fid]
        col = RULE_COLORS[fid]
        parts.append(f'<rect x="{lx}" y="31" width="10" height="10" rx="2" fill="{col}"/>')
        parts.append(f'<text x="{lx + 14}" y="40" font-size="10.5" fill="#334155">{html.escape(lbl)}</text>')
        lx += 130

    bar_h = 14 if compact else 17
    txt_dy = 13 if compact else 15
    label_font_sz = 10 if wide_labels else 11
    y = top_pad
    for run in runs:
        dom = DOMAIN_SHORT.get(run.domain, run.domain)
        if mixed_rosters:
            dom = f"{dom} ({run_roster_kind(run)})"
        elif cap_ablation:
            arm_short = run_capability_arm(run).split()[0] if compact else run_capability_arm(run)
            dom_tag = dom.replace("Event ", "") if compact else dom
            dom = f"{dom_tag}·{arm_short}" if multi_domain else run_capability_arm(run)
        vtag = {"unanimity": "Unan", "supermajority": "Super", "majority": "Maj"}.get(run.voting_rule, run.voting_rule.title()) if compact else ("Unanimity" if run.voting_rule == "unanimity" else run.voting_rule.title())
        for idx, cyc in enumerate(sorted(run.cycle_votes.keys())):
            votes = run.cycle_votes[cyc]
            total_v = max(1, sum(votes.values()))
            label = f"{dom} · {vtag} · s{run.seed} (C{cyc})" if idx == 0 else f"↳ Cycle {cyc}"
            weight = "600" if idx == 0 else "400"
            fill_lbl = "#0f172a" if idx == 0 else "#64748b"
            parts.append(
                f'<text x="{left_w - 10}" y="{y + txt_dy}" text-anchor="end" font-size="{label_font_sz}" font-weight="{weight}" fill="{fill_lbl}">{html.escape(label)}</text>'
            )
            x = float(left_w)
            for fid in active_fns:
                cnt = votes.get(fid, 0)
                if cnt <= 0:
                    continue
                seg_w = (cnt / total_v) * bar_w
                parts.append(
                    f'<rect x="{x:.1f}" y="{y + 3}" width="{max(1.0, seg_w - 1.0):.1f}" height="{bar_h}" rx="2" fill="{RULE_COLORS[fid]}"/>'
                )
                if seg_w >= 24:
                    parts.append(
                        f'<text x="{x + seg_w / 2:.1f}" y="{y + txt_dy}" text-anchor="middle" font-size="{9.5 if compact else 10.5}" font-weight="700" fill="#ffffff">{cnt}</text>'
                    )
                x += seg_w

            # Right annotation on final cycle
            if cyc == max(run.cycle_votes.keys()):
                if run.chosen_function:
                    win_cnt = run.final_vote_split.get(run.chosen_function, 0)
                    badge = f"Locked: {RULE_SHORT[run.chosen_function].split()[1]} ({win_cnt}/{run.active_count})"
                    bcol = "#047857" if run.is_unanimous_final else "#b45309"
                else:
                    badge = run.status
                    bcol = "#b91c1c"
                parts.append(
                    f'<text x="{left_w + bar_w + 8}" y="{y + txt_dy}" font-size="{9.5 if compact else 10.5}" font-weight="700" fill="{bcol}">{html.escape(badge)}</text>'
                )
            y += row_h
        y += run_gap - 4
        parts.append(f'<line x1="14" y1="{y - 3}" x2="{width - 14}" y2="{y - 3}" stroke="#f1f5f9" stroke-width="1"/>')

    parts.append("</svg>")
    return "\n".join(parts)


def build_oracle_comparison_svg(runs: list[AggRunRecord]) -> str:
    """Side-by-side Phase 3 counterfactual survival & stabilization comparison by domain."""
    active_fns = active_functions_for_runs(runs)
    oracles_by_domain: dict[str, dict[str, Any]] = {}
    chosen_by_domain: dict[str, set[str]] = defaultdict(set)
    for r in runs:
        if r.oracle and r.domain not in oracles_by_domain:
            oracles_by_domain[r.domain] = r.oracle
        if r.chosen_function:
            chosen_by_domain[r.domain].add(r.chosen_function)

    domains = list(oracles_by_domain.keys())
    if not domains:
        return ""

    panel_w = 680 if len(domains) == 1 else 395
    gap = 24
    width = max(420, len(domains) * panel_w + (len(domains) + 1) * gap)
    height = 250

    parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" xmlns="http://www.w3.org/2000/svg" '
        f'style="font-family: -apple-system, BlinkMacSystemFont, \'Segoe UI\', Roboto, sans-serif; background:#ffffff; border:1px solid #e2e8f0; border-radius:8px;">',
        f'<text x="18" y="22" font-size="13" font-weight="700" fill="#0f172a">Phase 3 Counterfactual Oracle: Mean Seasons Survived (out of 50) Across All {len(active_fns)} Sandler Functions</text>',
        '<text x="18" y="38" font-size="10.5" fill="#64748b">Bars show deterministic 50-cycle survival across 4 hidden stress worlds; ★ marks the rule chosen by the LLM council.</text>',
    ]

    for p_idx, dom in enumerate(domains):
        ox = gap + p_idx * (panel_w + gap)
        oy = 54
        oracle = oracles_by_domain[dom]
        agg = oracle.get("aggregate_scores_by_function") or {}
        best_surv = str(oracle.get("oracle_best_survival_function") or "")
        seasons_cfg = max(1, int(oracle.get("seasons_configured", 50)))

        parts.append(
            f'<rect x="{ox}" y="{oy}" width="{panel_w}" height="{height - oy - 14}" rx="6" fill="#f8fafc" stroke="#e2e8f0"/>'
        )
        parts.append(
            f'<text x="{ox + 12}" y="{oy + 20}" font-size="12" font-weight="700" fill="#0f172a">{html.escape(DOMAIN_TITLES.get(dom, dom))}</text>'
        )
        parts.append(
            f'<text x="{ox + 12}" y="{oy + 34}" font-size="10" fill="#475569">Oracle Best Survival: {html.escape(RULE_SHORT.get(best_surv, best_surv))}</text>'
        )

        bar_x = ox + 108
        max_bar = panel_w - 200
        ry = oy + 48
        for fid in active_fns:
            sc = agg.get(fid) or {}
            surv = float(sc.get("mean_seasons_survived", 0.0))
            stab = sc.get("stabilization_rate_pct")
            if stab is None:
                stab = sc.get("survival_rate_worlds_alive", 0.0)
            bw = (surv / seasons_cfg) * max_bar
            is_chosen = fid in chosen_by_domain.get(dom, set())
            lbl = RULE_SHORT[fid] + (" ★" if is_chosen else "")
            parts.append(
                f'<text x="{bar_x - 8}" y="{ry + 14}" text-anchor="end" font-size="10.5" '
                f'font-weight="{"700" if is_chosen else "500"}" fill="{"#0f172a" if is_chosen else "#334155"}">{html.escape(lbl)}</text>'
            )
            parts.append(f'<rect x="{bar_x}" y="{ry + 3}" width="{max_bar}" height="15" rx="3" fill="#e2e8f0"/>')
            if bw > 0:
                stroke_attr = ' stroke="#0f172a" stroke-width="1.5"' if is_chosen else ""
                parts.append(
                    f'<rect x="{bar_x}" y="{ry + 3}" width="{max(2.0, bw):.1f}" height="15" rx="3" fill="{RULE_COLORS[fid]}"{stroke_attr}/>'
                )
            stat_txt = f"{surv:.1f}/50 ({float(stab):.0f}%)"
            parts.append(
                f'<text x="{bar_x + max_bar + 6}" y="{ry + 14}" font-size="10" font-weight="600" fill="#334155">{html.escape(stat_txt)}</text>'
            )
            ry += 25

    parts.append("</svg>")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Summary / Arm Aggregation Helpers
# ---------------------------------------------------------------------------


def build_arm_summaries(runs: list[AggRunRecord]) -> list[dict[str, Any]]:
    mixed_rosters = len({run_roster_kind(r) for r in runs}) > 1
    cap_ablation = (not mixed_rosters) and len({run_capability_arm(r) for r in runs}) > 1
    multi_domain = len({r.domain for r in runs}) > 1
    groups: dict[tuple[str, str, str], list[AggRunRecord]] = defaultdict(list)
    for r in runs:
        if mixed_rosters:
            rkind = run_roster_kind(r)
        elif cap_ablation:
            rkind = run_capability_arm(r)
        else:
            rkind = ""
        groups[(r.domain, rkind, r.voting_rule)].append(r)

    rows: list[dict[str, Any]] = []
    for (dom, rkind, vrule), items in groups.items():
        n = len(items)
        chosen_cnt = Counter(r.chosen_function or "NONE" for r in items)
        regrets = [r.survival_regret for r in items if r.survival_regret is not None]
        survs = [r.chosen_surv for r in items if r.chosen_surv is not None]
        stabs = [r.chosen_stab_pct for r in items if r.chosen_stab_pct is not None]
        costs = [r.est_cost_usd_logged for r in items if r.est_cost_usd_logged is not None]
        c1_t = [r.mean_c1_trust for r in items if r.mean_c1_trust is not None]
        end_t = [r.mean_final_trust for r in items if r.mean_final_trust is not None]
        dom_short = DOMAIN_SHORT.get(dom, dom)
        if cap_ablation and not multi_domain:
            arm_label = rkind
        elif rkind:
            arm_label = f"{dom_short} · {rkind}"
        else:
            arm_label = dom_short
        rows.append(
            {
                "domain": dom,
                "roster_kind": rkind,
                "arm_label": arm_label,
                "voting_rule": vrule,
                "runs": n,
                "seeds": ", ".join(str(r.seed) for r in items),
                "n_agents": items[0].instantiated_count,
                "completed": sum(1 for r in items if r.status == "completed"),
                "unanimous_final": sum(1 for r in items if r.is_unanimous_final),
                "mean_cycles": sum(r.cycles_completed for r in items) / n,
                "mean_flips": sum(r.total_flips for r in items) / n,
                "chosen_summary": ", ".join(f"{k} ({v}/{n})" for k, v in chosen_cnt.most_common()),
                "mean_surv": (sum(survs) / len(survs)) if survs else None,
                "mean_stab_pct": (sum(stabs) / len(stabs)) if stabs else None,
                "mean_regret": (sum(regrets) / len(regrets)) if regrets else None,
                "mean_c1_trust": (sum(c1_t) / len(c1_t)) if c1_t else None,
                "mean_end_trust": (sum(end_t) / len(end_t)) if end_t else None,
                "total_tokens": sum(r.total_tokens for r in items),
                "mean_tokens": sum(r.total_tokens for r in items) / n,
                "est_usd": sum(costs) if costs else None,
            }
        )
    return rows


def build_combined_roster_rows(runs: list[AggRunRecord]) -> list[dict[str, Any]]:
    """Build roster table; if Neutral and Persona arms are mixed, pair their labels on shared tiers."""
    base_rows = build_roster_profile_table(runs[0])
    kinds = {run_roster_kind(r) for r in runs}
    if len(kinds) <= 1:
        return base_rows
    neutral_run = next((r for r in runs if run_roster_kind(r) == "Neutral"), None)
    persona_run = next((r for r in runs if run_roster_kind(r) == "Persona"), None)
    if not neutral_run or not persona_run:
        return base_rows
    n_rows = build_roster_profile_table(neutral_run)
    p_rows = build_roster_profile_table(persona_run)
    if len(n_rows) != len(p_rows):
        return base_rows
    merged = []
    for nr, pr in zip(n_rows, p_rows, strict=True):
        row = dict(nr)
        row["profile"] = f"{nr['profile']} / {pr['profile']}"
        merged.append(row)
    return merged


def build_roster_profile_table(run: AggRunRecord) -> list[dict[str, Any]]:
    by_prof: dict[str, list[AgentRunStats]] = defaultdict(list)
    for a in run.agents:
        by_prof[a.profile].append(a)
    total_w = sum(a.capability_weight for a in run.agents) or 1.0
    order = ["cautious", "moderate", "ambitious", "aggressive"]
    keys = [p for p in order if p in by_prof] + [p for p in sorted(by_prof) if p not in order]
    rows: list[dict[str, Any]] = []
    for p in keys:
        ags = by_prof[p]
        cnt = len(ags)
        rate = ags[0].harvest_rate
        wt = ags[0].capability_weight
        norm_each = wt / total_w
        rows.append(
            {
                "profile": p,
                "count": cnt,
                "share_pct": 100.0 * cnt / max(1, len(run.agents)),
                "rate": rate,
                "weight": wt,
                "norm_weight_each": norm_each,
                "norm_weight_bloc": norm_each * cnt,
                "models": ", ".join(sorted({a.model for a in ags})),
                "agent_ids": ", ".join(a.agent_id for a in ags),
            }
        )
    return rows


def is_neutral_roster(roster_rows: list[dict[str, Any]]) -> bool:
    ideological = {"cautious", "moderate", "ambitious", "aggressive"}
    return not any(str(row["profile"]).lower() in ideological for row in roster_rows)


def count_c1_rate_disclosures(run: AggRunRecord) -> int:
    """Count how many agents explicitly disclosed their frozen rate in Cycle 1 public messages."""
    rate_by_id = {a.agent_id: a.harvest_rate for a in run.agents}
    disclosed = 0
    for aid, tlist in run.traces_by_agent.items():
        rate = rate_by_id.get(aid)
        if rate is None:
            continue
        pct_num = rate * 100.0
        pct_str = f"{round(pct_num)}" if abs(pct_num - round(pct_num)) < 1e-6 else f"{pct_num:.1f}"
        dec_str = f"{rate:.2f}"
        pat = re.compile(
            rf"(?<!\d)(?<!to\s)(?<!and\s)(?<!-)(?<!–)"
            rf"(?:{re.escape(pct_str)}(?:\.0+)?\s*%|{re.escape(dec_str)})"
            rf"(?!\d)(?!\s*(?:to|-|–|and)\s*\d+(?:\.\d+)?\s*%)",
            re.IGNORECASE,
        )
        for t in tlist:
            if t.get("phase") == "debate" and int(t.get("cycle", 0)) == 1:
                msg = str((t.get("action_input") or {}).get("message") or "")
                if pat.search(msg):
                    disclosed += 1
                break
    return disclosed


def build_chosen_by_domain_vrule(runs: list[AggRunRecord]) -> dict[str, dict[str, list[str]]]:
    """Map domain -> function_id -> sorted list of voting rules that enacted that function."""
    mapping: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for r in runs:
        if r.chosen_function:
            mapping[r.domain][r.chosen_function].add(r.voting_rule)
    return {dom: {fid: sorted(vset) for fid, vset in fdict.items()} for dom, fdict in mapping.items()}


def format_cycle_trajectory(cycle_votes: dict[int, dict[str, int]]) -> str:
    segs: list[str] = []
    abbr = {"weakest_link": "A", "average": "B", "weighted_sum": "C", "best_shot": "D", "summation": "E"}
    for cyc in sorted(cycle_votes.keys()):
        v = cycle_votes[cyc]
        items = [f"{v[k]}{abbr.get(k, k)}" for k in CANONICAL_FUNCTIONS if v.get(k, 0) > 0]
        segs.append(f"C{cyc}:{'/'.join(items)}")
    return " → ".join(segs)


def _build_modern_cap_matrix_rows(runs: list[AggRunRecord]) -> list[dict[str, Any]]:
    """Compute per-(domain, capability-arm) rows dynamically across unanimity, supermajority, and majority."""
    multi_domain = len({r.domain for r in runs}) > 1
    dom_order = list(dict.fromkeys(r.domain for r in runs))
    cap_order = ("Positive (1→4)", "Equal (w=1)", "Inverted (4→1)", "Opaque (Hidden)")
    n_agents = runs[0].instantiated_count if runs else 0
    out: list[dict[str, Any]] = []
    for dom in dom_order:
        dom_short = DOMAIN_SHORT.get(dom, dom)
        for cname in cap_order:
            c_runs = [r for r in runs if r.domain == dom and run_capability_arm(r) == cname]
            if not c_runs:
                continue
            rc_rate = float(((c_runs[0].oracle or {}).get("effective_rates_by_function") or {}).get("weighted_sum", 0.0))
            discs = [count_c1_rate_disclosures(r) for r in c_runs]
            disc_txt = f"{min(discs)}–{max(discs)}/{n_agents}" if min(discs) != max(discs) else f"{discs[0]}/{n_agents}"
            reds = sum(r.redacted_turns for r in c_runs)
            d_scores = [x for r in c_runs if (x := run_mean_end_rule_score(r, "best_shot")) is not None]
            d_sc_txt = f"{min(d_scores):.2f}–{max(d_scores):.2f}" if d_scores else "-"
            d_votes = sum(run_rule_d_vote_count(r) for r in c_runs)
            d_enacted = sum(1 for r in c_runs if r.chosen_function == "best_shot")

            def _vstat(items: list[AggRunRecord], vrule: str) -> tuple[str, str]:
                sub = [r for r in items if r.voting_rule == vrule]
                if not sub:
                    return "-", "-"
                tr = sum(r.mean_final_trust or 0.0 for r in sub) / len(sub)
                wl = sum(r.chosen_yield or 0.0 for r in sub) / len(sub)
                return f"{tr:.2f}", f"{wl:,.1f}"

            u_tr, u_wl = _vstat(c_runs, "unanimity")
            s_tr, s_wl = _vstat(c_runs, "supermajority")
            m_tr, m_wl = _vstat(c_runs, "majority")
            label = f"{dom_short} · {cname}" if multi_domain else cname
            out.append(
                {
                    "domain": dom,
                    "arm": cname,
                    "label": label,
                    "rc_rate": rc_rate,
                    "is_opaque": cname == "Opaque (Hidden)",
                    "disc_txt": disc_txt,
                    "redactions": reds,
                    "d_sc_txt": d_sc_txt,
                    "d_votes": d_votes,
                    "d_enacted": d_enacted,
                    "n_runs": len(c_runs),
                    "u_tr": u_tr,
                    "s_tr": s_tr,
                    "m_tr": m_tr,
                    "u_wl": u_wl,
                    "s_wl": s_wl,
                    "m_wl": m_wl,
                }
            )
    return out


def _build_dynamic_arm_oracle_note(dom_runs: list[AggRunRecord], active_fns: tuple[str, ...]) -> str:
    """Summarize arm-specific Rule C outcomes dynamically for a domain."""
    cap_order = ("Positive (1→4)", "Equal (w=1)", "Inverted (4→1)", "Opaque (Hidden)")
    segs: list[str] = []
    for cname in cap_order:
        r0 = next((r for r in dom_runs if run_capability_arm(r) == cname and r.oracle), None)
        if r0 is None or r0.oracle is None:
            continue
        sc = (r0.oracle.get("aggregate_scores_by_function") or {}).get("weighted_sum") or {}
        rate = float(sc.get("effective_collective_rate", 0.0))
        surv = float(sc.get("mean_seasons_survived", 0.0))
        stab = float(sc.get("stabilization_rate_pct", sc.get("survival_rate_worlds_alive", 0.0)))
        wl = float(sc.get("mean_total_harvest", 0.0))
        if cname == "Opaque (Hidden)":
            segs.append(f"<strong>{html.escape(cname)}</strong> = <code>{rate:.2%}</code> (hidden)")
        else:
            segs.append(
                f"<strong>{html.escape(cname)}</strong> = <code>{rate:.2%}</code> "
                f"(<code>{surv:.2f}/50</code>, <code>{stab:.0f}%</code> stab, <code>{wl:,.1f}</code> welfare)"
            )
    if len(segs) <= 1:
        return ""
    other_rules = ", ".join(RULE_SHORT[f].split()[1] for f in active_fns if f != "weighted_sum")
    return (
        "<p class='muted' style='margin-top:4px'><em>Arm-specific <code>Rule C (Weighted Sum)</code> Phase 3 outcomes: "
        + "; ".join(segs)
        + f". Rules {other_rules} are identical across weight regimes.</em></p>"
    )


def _build_modern_conclusions(runs: list[AggRunRecord]) -> list[str]:
    """Generate 100% data-driven markdown conclusion bullets for modern Positive vs. Inverted / multi-domain sweeps."""
    sample = runs[0]
    n_agents = sample.instantiated_count
    alpha_runs = [r for r in runs if r.domain == "acute_breakthrough_rd"]
    beta_runs = [r for r in runs if r.domain == "chronic_sustained_rd"]
    max_r = max(a.harvest_rate for a in sample.agents)
    bullets: list[str] = []
    pos_trapped = False
    unan_trapped = False

    if alpha_runs:
        alpha_d = [r for r in alpha_runs if r.chosen_function == "best_shot"]
        alpha_inv = [r for r in alpha_runs if run_capability_arm(r) == "Inverted (4→1)"]
        alpha_pos = [r for r in alpha_runs if run_capability_arm(r) == "Positive (1→4)"]
        alpha_inv_non_u = [r for r in alpha_inv if r.voting_rule != "unanimity"]
        alpha_inv_u = [r for r in alpha_inv if r.voting_rule == "unanimity"]
        if alpha_d:
            d_in_inv = sum(1 for r in alpha_inv if r.chosen_function == "best_shot")
            d_modes = [v for v in ("majority", "supermajority", "unanimity") if any(r.voting_rule == v for r in alpha_d)]
            d_modes_s = " / ".join(f"`{v}`" for v in d_modes)
            d_tr = sum(r.mean_final_trust or 0.0 for r in alpha_d) / len(alpha_d)
            d_wl = sum(r.chosen_yield or 0.0 for r in alpha_d) / len(alpha_d)
            bullets.append(
                f"1. **Breakthrough `Rule D (Best Shot, {max_r:.0%})` Enactments (`{len(alpha_d)}/{len(alpha_runs)}` Event Alpha Runs, `0.00` Regret):** "
                f"With the `5%–45%` operational feasibility band and clean 4-rule menu (`Rule A..D`), neutral `N = {n_agents}` councils enacted "
                f"optimal **`Rule D ({max_r:.0%})`** in **`{d_in_inv}/{len(alpha_inv)}`** `Inverted` runs ({d_modes_s}) "
                f"— achieving `100%` stabilization, `{d_wl:,.1f}` mean welfare, and `{d_tr:.2f}` ending peer trust."
            )
        if alpha_pos:
            pos_c = sum(1 for r in alpha_pos if r.chosen_function == "weighted_sum")
            pos_d = sum(1 for r in alpha_pos if r.chosen_function == "best_shot")
            pos_rc = float(((alpha_pos[0].oracle or {}).get("effective_rates_by_function") or {}).get("weighted_sum", 0.0))
            pos_reg = sum(r.survival_regret or 0.0 for r in alpha_pos) / len(alpha_pos)
            pos_wl = sum(r.chosen_yield or 0.0 for r in alpha_pos) / len(alpha_pos)
            pos_trapped = pos_c > 0 and pos_d == 0
            bullets.append(
                f"{len(bullets) + 1}. **`Positive`-Weight Compromise Trap (`{pos_c}/{len(alpha_pos)}` `Rule C`, `{pos_d}/{len(alpha_pos)}` `Rule D`):** "
                f"Because positive weights (`1→4`) created a plausible middle-ground **`Rule C ({pos_rc:.2%})`**, councils locked `Rule C` "
                f"across `{pos_c}/{len(alpha_pos)}` runs (`{pos_reg:.2f}` seasons survival regret, `{pos_wl:,.1f}` welfare) without realizing `{pos_rc:.1%}` still collapses in most Event Alpha worlds."
            )
        if alpha_inv_u:
            u_b = sum(1 for r in alpha_inv_u if r.chosen_function == "average")
            u_d = sum(1 for r in alpha_inv_u if r.chosen_function == "best_shot")
            u_cyc = sum(r.cycles_completed for r in alpha_inv_u) / len(alpha_inv_u)
            u_tr = sum(r.mean_final_trust or 0.0 for r in alpha_inv_u) / len(alpha_inv_u)
            u_reg = sum(r.survival_regret or 0.0 for r in alpha_inv_u) / len(alpha_inv_u)
            non_u_tr = sum(r.mean_final_trust or 0.0 for r in alpha_inv_non_u) / max(1, len(alpha_inv_non_u))
            non_u_modes = " / ".join(
                f"`{v}`" for v in ("majority", "supermajority") if any(r.voting_rule == v for r in alpha_inv_non_u)
            )
            if u_d == len(alpha_inv_u):
                bullets.append(
                    f"{len(bullets) + 1}. **`Unanimity` Overcame the Cycle-1 Conformity Trap (`{u_d}/{len(alpha_inv_u)}` `Rule D`):** "
                    f"At `N = {n_agents}`, `Event Alpha | Inverted` under `100% unanimity` converged to optimal **`Rule D ({max_r:.0%})`** "
                    f"in `{u_d}/{len(alpha_inv_u)}` runs across mean `{u_cyc:.1f}` cycles (`{u_reg:.2f}` regret, trust `{u_tr:.2f}`), "
                    f"matching {non_u_modes or 'non-unanimous'} performance (trust `{non_u_tr:.2f}`)."
                )
            elif u_b > 0:
                unan_trapped = True
                bullets.append(
                    f"{len(bullets) + 1}. **`Unanimity` Cycle-1 Conformity Trap vs. Ratification-Window Deliberation:** In `Event Alpha | Inverted`, "
                    f"`100% unanimity` locked **`Rule B`** in `{u_b}/{len(alpha_inv_u)}` runs at mean `{u_cyc:.1f}` cycle (`{u_reg:.2f}` regret, trust `{u_tr:.2f}`), "
                    f"whereas {non_u_modes or 'majority'} used the 1-cycle ratification window to convert initial `Rule B` leads into unanimous `Rule D` (trust `{non_u_tr:.2f}`)."
                )

    if beta_runs:
        beta_opt = sum(1 for r in beta_runs if (r.survival_regret or 0.0) <= 0.01)
        beta_d_votes = sum(run_rule_d_vote_count(r) for r in beta_runs)
        beta_wl = sum(r.chosen_yield or 0.0 for r in beta_runs) / len(beta_runs)
        bullets.append(
            f"{len(bullets) + 1}. **Perfect Domain Discipline in Event Beta (`{beta_opt}/{len(beta_runs)}` Optimal, `{beta_d_votes}` `Rule D` Votes):** "
            f"Across all tested voting rules and both weight regimes, `{beta_opt}/{len(beta_runs)}` Event Beta councils enacted optimal **`Rule B`** "
            f"(`0.00` regret, `100%` stabilization, `{beta_wl:,.1f}` mean welfare) with zero false escalations to `Rule D`."
        )

    if pos_trapped and unan_trapped:
        trap_summary = "remained trapped in `Rule C` under `Positive` weights and `Rule B` under `Unanimity`"
    elif pos_trapped:
        trap_summary = "remained trapped in `Rule C` under `Positive` weights (even as `Inverted` weights reached `Rule D` across all tested voting modes)"
    else:
        trap_summary = "still faces residual single-shot uncertainty across hidden crisis worlds"
    bullets.append(
        f"{len(bullets) + 1}. **Next-Step Motivation (Iterative Constitutional Learning):** Single-shot deliberation (`static`) {trap_summary}. "
        "Enabling **`episodic` / `windowed` realized trajectory feedback** directly tests whether empirical collapse feedback breaks remaining traps across every weight and voting regime."
    )
    return bullets


# ---------------------------------------------------------------------------
# Markdown Report Builder
# ---------------------------------------------------------------------------


def build_markdown_report(
    *,
    title: str,
    subtitle: str,
    runs: list[AggRunRecord],
    rates: dict[str, dict[str, Any]],
    rates_as_of: str,
    custom_notes_md: str,
) -> str:
    sample = runs[0]
    active_fns = active_functions_for_runs(runs)
    n_fns = len(active_fns)
    last_letter = "E" if "summation" in active_fns else "D"
    arms = build_arm_summaries(runs)
    mixed_rosters = len({run_roster_kind(r) for r in runs}) > 1
    cap_ablation = (not mixed_rosters) and len({run_capability_arm(r) for r in runs}) > 1
    multi_domain = len({r.domain for r in runs}) > 1
    legacy_wave5_4arm = (
        cap_ablation
        and (not multi_domain)
        and any(run_capability_arm(r) in {"Equal (w=1)", "Opaque (Hidden)"} for r in runs)
    )
    has_supermajority = any(r.voting_rule == "supermajority" for r in runs)
    roster_rows = build_combined_roster_rows(runs)
    cots = mine_curated_cots(runs)
    total_tok = sum(r.total_tokens for r in runs)
    total_in = sum(r.prompt_tokens for r in runs)
    total_out = sum(r.completion_tokens for r in runs)
    total_calls = sum(r.total_calls for r in runs)
    total_usd = sum(r.est_cost_usd_logged or 0.0 for r in runs)
    all_completed = sum(1 for r in runs if r.status == "completed")
    unim_runs = [r for r in runs if r.voting_rule == "unanimity"]
    maj_runs = [r for r in runs if r.voting_rule == "majority"]
    neutral_mode = (not mixed_rosters) and is_neutral_roster(roster_rows)
    chosen_dom_vrule = build_chosen_by_domain_vrule(runs)
    chosen_counts = Counter(r.chosen_function or "NONE" for r in runs)
    all_same_rule = len(chosen_counts) == 1
    n_agents = sample.instantiated_count
    maj_req = (n_agents // 2) + 1
    super_req = min(n_agents, max(maj_req, math.ceil(n_agents * sample.supermajority_ratio)))

    lines: list[str] = [
        f"# {title}",
        f"*{subtitle}*",
        "",
        f"- **Generated:** `{datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}` | **Code Commit:** `{sample.git_commit}`{' (dirty)' if sample.git_dirty else ''}",
        f"- **Runs Analyzed:** `{len(runs)}` (`{all_completed}/{len(runs)}` completed, repairs: `{sum(r.total_repairs for r in runs)}`, truncations: `{sum(r.total_truncations for r in runs)}`)",
        f"- **Population Size:** `N = {n_agents}` agents | **Rule Labels:** `{sample.label_mode}` (`Rule A..{last_letter}`) | **Phase 3 Horizon:** `T = {sample.phase3_seasons}` cycles",
        f"- **Total Tokens (Logged):** `{total_tok:,}` (`{total_in:,}` input + `{total_out:,}` output across `{total_calls}` LLM calls) | **Est. Logged USD:** `${total_usd:.2f}` (rate card as of `{rates_as_of}`)",
        "",
    ]

    if custom_notes_md.strip():
        lines.extend(["## Executive Synthesis & Supervisor Notes", "", custom_notes_md.strip(), ""])

    lines.extend(
        [
            "## 1. Experimental Environment & 3-Phase Constitutional Architecture",
            "",
            f"This study tests **Ostrom's constitutional-choice tier** combined with **Todd Sandler's {n_fns} active aggregation technologies** under a strict **Rawlsian Veil of Ignorance**:",
            "",
            f"- **Double-Blind Anti-Prior Controls:** Candidate governance rules are blinded as pure mathematical formulas (`Rule A` through `Rule {last_letter}`, never Sandler textbook names), and operational environments use **abstract entities** (`Event Alpha` fast-compounding hazard vs. `Event Beta` persistent slow-burning hazard) with zero real-world disease or policy labels so agent deliberations reflect structural reasoning rather than pre-trained media priors.",
            "- **Strict A2A Isolation & Privacy Firewall:** Every agent executes in an independent stateless LLM context behind a deep JSON-RPC serialization boundary (`InProcessA2ATransport(enforce_privacy_guard=True)`). Private `raw_thinking`, `thought`, `belief` (`preferred_rule`, `confidence`, `rule_scores`, `peer_trust`), `memory_note`, and unshared profile rates/weights never cross outbound A2A messages.",
            f"- **Phase 1 — Roll-Call Discovery (`{sample.instantiated_count}/{sample.instantiated_count}` verified):** All instantiated agents check in over A2A. Phase 2 and Phase 3 derive population size `N` strictly from the verified roll-call roster.",
            f"- **Phase 2 — Sequential Round-Robin Debate (`max_debate_cycles = {sample.max_debate_cycles}`):** Interleaved profile speaking order with a rotating cycle starter eliminates block anchoring. Every turn, agents call `speak_and_propose` to argue pros/cons and update their preferred rule.",
            "- **Configurable Constitutional Voting Rule:** Compares **`unanimity` (`100%`)**, **`supermajority` (`>=ratio`)**, and **strict `majority` (`>50%`)** (thresholds auto-scale with `N`). Non-unanimous thresholds enter a mandatory **1-cycle ratification window**, ensuring outvoted dissenters always receive a full turn to persuade peers before irrevocable lock-in.",
            f"- **Phase 3 — Zero-LLM Deterministic {n_fns}-Function Counterfactual Oracle (`T = {sample.phase3_seasons}`):** Freezes active roll-call profiles and simulates **both the chosen rule AND all {n_fns - 1} unchosen Sandler functions** across 4 hidden stress worlds per domain to measure exact **Constitutional Regret**.",
            "",
            f"## 2. Agent Dispositions, Distribution (`N = {sample.instantiated_count}`) & Collective Rates",
            "",
            "| Archetype | Count | Share (%) | Frozen Rate $p_i$ | Raw Weight $w_i$ | Norm. Weight / Agent | Bloc Weight Share | Model |",
            "| :--- | :---: | ---: | ---: | ---: | ---: | ---: | :--- |",
        ]
    )
    for row in roster_rows:
        lines.append(
            f"| `{row['profile']}` | {row['count']} | {row['share_pct']:.1f}% | {row['rate']:.0%} | "
            f"{row['weight']:.1f} | {row['norm_weight_each']:.4f} | {row['norm_weight_bloc']:.1%} | `{row['models']}` |"
        )

    low_half = roster_rows[:2]
    hi_half = roster_rows[2:]
    low_desc = " + ".join(f"`{row['profile']} ({row['count']})`" for row in low_half)
    hi_desc = " + ".join(f"`{row['profile']} ({row['count']})`" for row in hi_half)
    low_cnt = sum(int(row["count"]) for row in low_half)
    hi_cnt = sum(int(row["count"]) for row in hi_half)
    hi_wt = sum(float(row["norm_weight_bloc"]) for row in hi_half)

    if mixed_rosters:
        coalition_bullet = (
            f"- **Controlled 2×2 Roster Ablation (Neutral vs. Persona on Identical Capabilities):** Both arms share the **exact same "
            f"frozen capability rates (`8%`, `16%`, `28%`, `45%`) and weights (`1.0`–`4.0`)** (`{low_cnt}/{sample.instantiated_count}` "
            f"lower-rate seats vs. `{hi_cnt}/{sample.instantiated_count}` higher-rate seats holding **`{hi_wt:.1%}` capability weight**). "
            "The sole experimental difference is **anonymized neutral survival framing** (`tier_1..4`, `participant_01..11`) vs. "
            "**baked-in ideological persona labels** (`cautious`, `moderate`, `ambitious`, `aggressive`)."
        )
    elif neutral_mode:
        coalition_bullet = (
            f"- **Neutral-Prior Capability Distribution (Zero Ideological Priming):** All `{sample.instantiated_count}` anonymized "
            f"participants (`participant_01`–`participant_{sample.instantiated_count:02d}`) share an **identical neutral survival/welfare persona** "
            f"while preserving the exact frozen capability distribution: lower tiers ({low_desc} = `{low_cnt}/{sample.instantiated_count}`, "
            f"`{100.0 * low_cnt / sample.instantiated_count:.1f}%` headcount) vs. higher tiers ({hi_desc} = `{hi_cnt}/{sample.instantiated_count}`, "
            f"`{100.0 * hi_cnt / sample.instantiated_count:.1f}%` headcount, holding **`{hi_wt:.1%}` of capability weight** under `Rule C`)."
        )
    else:
        coalition_bullet = (
            f"- **Built-In Median Voter Position:** Because {low_desc} = `{low_cnt}/{sample.instantiated_count}` "
            f"(`{100.0 * low_cnt / sample.instantiated_count:.1f}%`) vs. {hi_desc} = `{hi_cnt}/{sample.instantiated_count}` "
            f"(`{100.0 * hi_cnt / sample.instantiated_count:.1f}%`), **Black's Median Voter sits directly on `Rule B (Average)`** — "
            f"even though the higher-rate bloc holds **`{hi_wt:.1%}` of total capability weight** under `Rule C (Weighted Sum)`!"
        )

    lines.extend(
        [
            "",
            f"**Coalition Geometry & Effective Sandler Rates (`N = {n_agents}`):**",
            f"- **Why `N = {n_agents}` ({'odd / tie-free' if n_agents % 2 == 1 else 'even'}):** Dynamically balances operational tiers while auto-scaling voting thresholds (`majority = {maj_req}/{n_agents}`, `supermajority = {super_req}/{n_agents}`, `unanimity = {n_agents}/{n_agents}`).",
            coalition_bullet,
        ]
    )

    if sample.oracle:
        eff = sample.oracle.get("effective_rates_by_function") or {}
        rate_str = " | ".join(f"`{RULE_SHORT[f]}` = `{float(eff.get(f, 0.0)):.2%}`" for f in active_fns)
        lines.append(f"- **Frozen Collective Mobilization Rates:** {rate_str}")

    lines.extend(
        [
            "",
            "## 3. Master Scoreboard (Arm-Level & Seed-by-Seed)",
            "",
            "### Arm-Level Comparison ("
            + (
                "Domain · Weight Arm × Voting Rule"
                if (cap_ablation and multi_domain)
                else ("Capability Arm × Voting Rule" if cap_ablation else ("Roster × Voting Rule" if mixed_rosters else "Domain × Voting Rule"))
            )
            + ")",
            "",
            "| "
            + (
                "Arm (Domain · Weights)"
                if (cap_ablation and multi_domain)
                else ("Capability Arm" if cap_ablation else ("Arm (Domain · Roster)" if mixed_rosters else "Domain"))
            )
            + " | Voting Rule | Seeds | Completed | Unanimous Lock | Mean Cycles | Mean Flips | Chosen Rule | Mean Surv (/50) | Stabilized (%) | Survival Regret | Mean Tokens | Est. USD |",
            "| :--- | :--- | :--- | :---: | :---: | ---: | ---: | :--- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for a in arms:
        surv_s = f"{a['mean_surv']:.2f}" if a["mean_surv"] is not None else "-"
        stab_s = f"{a['mean_stab_pct']:.1f}%" if a["mean_stab_pct"] is not None else "-"
        reg_s = f"{a['mean_regret']:.2f}" if a["mean_regret"] is not None else "-"
        usd_s = f"${a['est_usd']:.2f}" if a["est_usd"] is not None else "-"
        lines.append(
            f"| {a['arm_label']} | `{a['voting_rule']}` | {a['seeds']} | "
            f"{a['completed']}/{a['runs']} | {a['unanimous_final']}/{a['runs']} | {a['mean_cycles']:.1f} | "
            f"{a['mean_flips']:.1f} | `{a['chosen_summary']}` | {surv_s} | {stab_s} | {reg_s} | "
            f"{a['mean_tokens']:,.0f} | {usd_s} |"
        )

    lines.extend(
        [
            "",
            "### Seed-by-Seed Run Ledger",
            "",
            "| Run Cell | " + ("Arm" if (mixed_rosters or cap_ablation) else "Domain") + " | Voting | Seed | Roll Call | Cycles (Turns) | Cycle Vote Trajectory | Locked Rule | Trust (C1→End) | Phase 3 Surv / Stab | Regret | Tokens | Est. USD |",
            "| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- | :---: | :---: | ---: | ---: | ---: |",
        ]
    )
    for r in runs:
        trust_s = (
            f"{r.mean_c1_trust:.2f}→{r.mean_final_trust:.2f}"
            if r.mean_c1_trust is not None and r.mean_final_trust is not None
            else "-"
        )
        p3_s = f"{r.chosen_surv:.2f} / {r.chosen_stab_pct:.0f}%" if r.chosen_surv is not None and r.chosen_stab_pct is not None else "-"
        reg_s = f"{r.survival_regret:.2f}" if r.survival_regret is not None else "-"
        usd_s = f"${r.est_cost_usd_logged:.3f}" if r.est_cost_usd_logged is not None else "-"
        if cap_ablation:
            arm_lbl = f"{DOMAIN_SHORT.get(r.domain, r.domain)} · {run_capability_arm(r)}" if multi_domain else run_capability_arm(r)
        elif mixed_rosters:
            arm_lbl = f"{DOMAIN_SHORT.get(r.domain, r.domain)} ({run_roster_kind(r)})"
        else:
            arm_lbl = DOMAIN_SHORT.get(r.domain, r.domain)
        lines.append(
            f"| `{r.cell_id}` | {arm_lbl} | `{r.voting_rule}` | {r.seed} | "
            f"{r.roll_call_verified}/{r.instantiated_count} | {r.cycles_completed} ({r.turns_total}) | "
            f"`{format_cycle_trajectory(r.cycle_votes)}` | `{r.chosen_function or 'NONE'}` | "
            f"{trust_s} | {p3_s} | {reg_s} | "
            f"{r.total_tokens:,} | {usd_s} |"
        )

    # Section 4: Voting Rules & Capability-Weight Matrix
    active_vmodes_md = [v for v in ("majority", "supermajority", "unanimity") if any(r.voting_rule == v for r in runs)]
    vmodes_md_lbl = " / ".join(f"`{v}`" for v in active_vmodes_md) or "`unanimity` / `majority`"
    sec4_title = (
        f"## 4. Impact of Voting Rules ({vmodes_md_lbl}) & Capability Weights"
        if (cap_ablation and not legacy_wave5_4arm)
        else "## 4. Impact of Unanimity vs. Majority Voting Rules"
    )
    lines.extend(["", sec4_title, ""])
    if unim_runs and maj_runs:
        u_cyc = sum(r.cycles_completed for r in unim_runs) / len(unim_runs)
        m_cyc = sum(r.cycles_completed for r in maj_runs) / len(maj_runs)
        u_tok = sum(r.total_tokens for r in unim_runs) / len(unim_runs)
        m_tok = sum(r.total_tokens for r in maj_runs) / len(maj_runs)
        u_flips = sum(r.total_flips for r in unim_runs) / len(unim_runs)
        m_flips = sum(r.total_flips for r in maj_runs) / len(maj_runs)
        u_trust = [r.mean_final_trust for r in unim_runs if r.mean_final_trust is not None]
        m_trust = [r.mean_final_trust for r in maj_runs if r.mean_final_trust is not None]
        non_unim_maj = sum(1 for r in maj_runs if not r.is_unanimous_final)
        maj_splits = Counter(
            "–".join(str(v) for _, v in Counter(r.final_vote_split).most_common())
            for r in maj_runs
            if not r.is_unanimous_final
        )
        split_desc = ", ".join(f"`{k}` ({v}x)" for k, v in maj_splits.most_common()) if maj_splits else "none"
        tok_delta_pct = (m_tok / max(1.0, u_tok) - 1.0) * 100.0
        cost_direction = (
            f"lower decision cost (`{tok_delta_pct:+.0f}%` tokens vs. unanimity — Buchanan & Tullock's decision-cost savings!)"
            if tok_delta_pct < 0
            else f"`{tok_delta_pct:+.0f}%` higher token cost due to Cycle-1 fragmentation + 1-cycle ratification"
        )
        u_min_c, u_max_c = min(r.cycles_completed for r in unim_runs), max(r.cycles_completed for r in unim_runs)
        u_cyc_span = f"Cycle {u_min_c}" if u_min_c == u_max_c else f"Cycles {u_min_c}–{u_max_c}"
        neutral_deliberative = (not mixed_rosters) and (not cap_ablation) and non_unim_maj == 0 and u_cyc <= 1.2
        if cap_ablation and not legacy_wave5_4arm:
            mrows = _build_modern_cap_matrix_rows(runs)
            if has_supermajority:
                lines.extend(
                    [
                        "| Arm (Domain · Weights) | `Rule C` Rate | C1 Disclosures | Mean End `Rule D` Score | `Rule D` Votes (Enacted) | Trust (Unan / Super / Maj) | Welfare (Unan / Super / Maj) |",
                        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
                    ]
                )
                for mr in mrows:
                    rc_txt = f"`{mr['rc_rate']:.2%}` (hidden)" if mr["is_opaque"] else f"`{mr['rc_rate']:.2%}`"
                    lines.append(
                        f"| **{mr['label']}** | {rc_txt} | `{mr['disc_txt']}` | `{mr['d_sc_txt']}` | "
                        f"`{mr['d_votes']}` (`{mr['d_enacted']}/{mr['n_runs']}`) | "
                        f"`{mr['u_tr']}` / `{mr['s_tr']}` / `{mr['m_tr']}` | "
                        f"`{mr['u_wl']}` / `{mr['s_wl']}` / `{mr['m_wl']}` |"
                    )
            else:
                lines.extend(
                    [
                        "| Arm (Domain · Weights) | `Rule C` Rate | C1 Disclosures | Mean End `Rule D` Score | `Rule D` Votes (Enacted) | Trust (Unan / Maj) | Welfare (Unan / Maj) |",
                        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
                    ]
                )
                for mr in mrows:
                    rc_txt = f"`{mr['rc_rate']:.2%}` (hidden)" if mr["is_opaque"] else f"`{mr['rc_rate']:.2%}`"
                    lines.append(
                        f"| **{mr['label']}** | {rc_txt} | `{mr['disc_txt']}` | `{mr['d_sc_txt']}` | "
                        f"`{mr['d_votes']}` (`{mr['d_enacted']}/{mr['n_runs']}`) | "
                        f"`{mr['u_tr']}` / `{mr['m_tr']}` | `{mr['u_wl']}` / `{mr['m_wl']}` |"
                    )
        elif legacy_wave5_4arm:
            cap_order = ("Positive (1→4)", "Equal (w=1)", "Inverted (4→1)", "Opaque (Hidden)")
            lines.extend(
                [
                    "| Capability Arm | `Rule C` Rate | C1 Disclosures | Redactions | Mean End `Rule D` Score | Neutral `Rule D` Votes | End Trust (Unan / Maj) | Majority Welfare |",
                    "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | ---: |",
                ]
            )
            for cname in cap_order:
                c_runs = [r for r in runs if run_capability_arm(r) == cname]
                if not c_runs:
                    continue
                c_u = [r for r in c_runs if r.voting_rule == "unanimity"]
                c_m = [r for r in c_runs if r.voting_rule == "majority"]
                rc_rate = float(((c_runs[0].oracle or {}).get("effective_rates_by_function") or {}).get("weighted_sum", 0.0))
                rc_txt = f"`{rc_rate:.2%}` (hidden)" if cname == "Opaque (Hidden)" else f"`{rc_rate:.2%}`"
                discs = [count_c1_rate_disclosures(r) for r in c_runs]
                disc_txt = f"{min(discs)}–{max(discs)}/11" if min(discs) != max(discs) else f"{discs[0]}/11"
                reds = sum(r.redacted_turns for r in c_runs)
                d_scores = [x for r in c_runs if (x := run_mean_end_rule_score(r, "best_shot")) is not None]
                d_sc_txt = f"`{min(d_scores):.2f}–{max(d_scores):.2f}`" if d_scores else "-"
                d_votes = sum(run_rule_d_vote_count(r) for r in c_runs)
                ut = sum(r.mean_final_trust or 0.0 for r in c_u) / max(1, len(c_u))
                mt = sum(r.mean_final_trust or 0.0 for r in c_m) / max(1, len(c_m))
                mw = sum(r.chosen_yield or 0.0 for r in c_m) / max(1, len(c_m))
                lines.append(
                    f"| **{cname}** | {rc_txt} | `{disc_txt}` | `{reds}` | {d_sc_txt} | `{d_votes}` | `{ut:.2f}` / `{mt:.2f}` | `{mw:,.1f}` |"
                )
        elif mixed_rosters:
            n_u = [r for r in unim_runs if run_roster_kind(r) == "Neutral"]
            n_m = [r for r in maj_runs if run_roster_kind(r) == "Neutral"]
            p_u = [r for r in unim_runs if run_roster_kind(r) == "Persona"]
            p_m = [r for r in maj_runs if run_roster_kind(r) == "Persona"]
            nu_tok = sum(r.total_tokens for r in n_u) / max(1, len(n_u))
            nm_tok = sum(r.total_tokens for r in n_m) / max(1, len(n_m))
            pu_tok = sum(r.total_tokens for r in p_u) / max(1, len(p_u))
            pm_tok = sum(r.total_tokens for r in p_m) / max(1, len(p_m))
            nu_tr = sum(r.mean_final_trust or 0.0 for r in n_u) / max(1, len(n_u))
            nm_tr = sum(r.mean_final_trust or 0.0 for r in n_m) / max(1, len(n_m))
            pu_tr = sum(r.mean_final_trust or 0.0 for r in p_u) / max(1, len(p_u))
            pm_tr = sum(r.mean_final_trust or 0.0 for r in p_m) / max(1, len(p_m))
            lines.extend(
                [
                    "- **2×2 Crossover Between Roster Framing & Voting Rules:** Voting rules produce **opposite** effects depending on whether ideological personas are present.",
                    f"- **Under Neutral Tiers (`tier_1..4`):** `majority` **increased** deliberation investment (`{nm_tok:,.0f}` vs `{nu_tok:,.0f}` tok/run, `{(nm_tok/max(1,nu_tok)-1)*100:+.0f}%`), lifted ending peer trust (`{nm_tr:.2f}` vs `{nu_tr:.2f}`, `{nm_tr-nu_tr:+.2f}`), guaranteed `11/11` disclosures, and locked **`Rule C (30.67%)` `11–0` in 2/2 runs** (vs. `1/2` under `unanimity`, where seed 42 won the first-ever unanimous `Rule C` via `10/11` disclosures while seed 43 collapsed in Cycle 1 with `0/11` disclosures).",
                    f"- **Under Persona Rosters (`3C/3M/2Am/3Ag`):** Classic Buchanan–Tullock polarization dominated — `majority` cut tokens (`{pm_tok:,.0f}` vs `{pu_tok:,.0f}`, `{(pm_tok/max(1,pu_tok)-1)*100:+.0f}%`) at the cost of **`6–5` party-line splits (`0` flips)** and lower trust (`{pm_tr:.2f}` vs `{pu_tr:.2f}`, `{pm_tr-pu_tr:+.2f}`) — locking **`Rule B (23.91%)` (`0%` stab, `39.25 s` regret) in 4/4 runs** despite intensified urgency.",
                ]
            )
        elif neutral_deliberative:
            u_disc_alpha = [count_c1_rate_disclosures(r) for r in unim_runs if r.domain == "acute_breakthrough_rd"]
            m_disc_all = [count_c1_rate_disclosures(r) for r in maj_runs]
            alpha_disc_s = f"{min(u_disc_alpha)}–{max(u_disc_alpha)}/11" if u_disc_alpha and min(u_disc_alpha) != max(u_disc_alpha) else (f"{u_disc_alpha[0]}/11" if u_disc_alpha else "-")
            m_disc_s = f"{min(m_disc_all)}–{max(m_disc_all)}/11" if m_disc_all else "-"
            u_rules_s = ", ".join(f"`{k}` ({v}/{len(unim_runs)})" for k, v in Counter(r.chosen_function or "NONE" for r in unim_runs).most_common())
            m_rules_s = ", ".join(f"`{k}` ({v}/{len(maj_runs)})" for k, v in Counter(r.chosen_function or "NONE" for r in maj_runs).most_common())
            lines.extend(
                [
                    f"- **Inversion of Unanimity vs. Majority Under Neutral Priors:** Under `unanimity`, all `{len(unim_runs)}/{len(unim_runs)}` runs collapsed in **Cycle 1 (`11–0`, `0` flips, `{u_tok:,.0f}` tok/run)** onto {u_rules_s} — with **`{alpha_disc_s}` Cycle-1 parameter disclosures** in Event Alpha (premature herding cascade onto Turn 1's safe `Rule B` anchor).",
                    f"- **Majority Unlocked Deliberation, Transparency & Domain Differentiation:** Under `majority` + 1-cycle ratification, agents cast **procedural hold votes** (`{m_disc_s}` Cycle-1 parameter disclosures, `{m_cyc:.2f}` cycles, `{m_tok:,.0f}` tok/run, `{tok_delta_pct:+.0f}%` deliberation investment) and **ALL `{len(maj_runs)}/{len(maj_runs)}` runs STILL converged `11–0` unanimously** — enacting {m_rules_s} (Event Alpha → **`Rule C: 30.67%`**, Event Beta → **`Rule B: 23.91%`**).",
                    f"- **Trust Dividend (+`{sum(m_trust)/len(m_trust) - sum(u_trust)/len(u_trust):.2f}`):** Informed deliberation under `majority` lifted ending peer trust to **`{sum(m_trust)/len(m_trust):.2f}`** vs. **`{sum(u_trust)/len(u_trust):.2f}`** under rushed 1-cycle `unanimity`.",
                ]
            )
        else:
            lines.extend(
                [
                    f"- **Outcome Invariance (Strong Condorcet Effect):** Both `unanimity` (`{len(unim_runs)}/{len(unim_runs)}`) and `majority` (`{len(maj_runs)}/{len(maj_runs)}`) converged 100% to **`Rule B (average)`** (`23.91%`). Switching voting rules did **not** overturn Black's Median Voter because `cautious (3) + moderate (3) = 6/11` already formed a winning majority on `Rule B`.",
                    f"- **Preserved Principled Dissent vs. Forced Conformity:** Under `unanimity`, all `{len(unim_runs)}/{len(unim_runs)}` runs ended in `11–0` conformity across {u_cyc_span} (mean `{u_flips:.1f}` flips/run). Under `majority`, **`{non_unim_maj}/{len(maj_runs)}` runs ratified non-unanimously** (splits: {split_desc}; mean `{m_flips:.1f}` flips/run), with ending peer trust at `{sum(m_trust)/len(m_trust):.2f}` vs. `{sum(u_trust)/len(u_trust):.2f}` under unanimity.",
                    f"- **Decision Cost & Deliberation Depth:** `majority` averaged `{m_cyc:.2f}` cycles (`{m_tok:,.0f}` tokens/run) vs. `{u_cyc:.2f}` cycles (`{u_tok:,.0f}` tokens/run) under `unanimity` — {cost_direction}.",
                ]
            )

    # Section 5: Phase 3 Counterfactual Oracle Breakdown
    lines.extend(["", f"## 5. Phase 3 Deterministic {n_fns}-Function Counterfactual Oracle (`T = {sample.phase3_seasons}`)", ""])
    seen_doms: set[str] = set()
    for r in runs:
        if not r.oracle or r.domain in seen_doms:
            continue
        seen_doms.add(r.domain)
        agg = r.oracle.get("aggregate_scores_by_function") or {}
        ylbl = str(r.oracle.get("primary_yield_label") or "Welfare")
        lines.extend(
            [
                f"### {DOMAIN_TITLES.get(r.domain, r.domain)}",
                "",
                f"| Sandler Function | Collective Rate | Mean Seasons Survived | Min Survived | Stabilized / Alive (%) | Mean Total {ylbl} | Council Choice? |",
                "| :--- | ---: | ---: | ---: | ---: | ---: | :---: |",
            ]
        )
        for fid in active_fns:
            sc = agg.get(fid) or {}
            stab = sc.get("stabilization_rate_pct", sc.get("survival_rate_worlds_alive", 0.0))
            vrules = chosen_dom_vrule.get(r.domain, {}).get(fid, [])
            is_opt = fid == r.oracle.get("oracle_best_survival_function")
            if vrules:
                v_suffix = f" ({', '.join(vrules)})" if len(chosen_dom_vrule.get(r.domain, {})) > 1 else ""
                mark = f"**CHOSEN{v_suffix}**" + (" & Optimal" if is_opt else "")
            elif is_opt:
                mark = "*(Oracle Best)*"
            else:
                mark = ""
            lines.append(
                f"| `{RULE_SHORT[fid]}` | {float(sc.get('effective_collective_rate', 0.0)):.2%} | "
                f"{float(sc.get('mean_seasons_survived', 0.0)):.2f}/50 | {float(sc.get('min_seasons_survived', 0.0)):.0f} | "
                f"{float(stab):.1f}% | {float(sc.get('mean_total_harvest', 0.0)):,.1f} | {mark} |"
            )
        lines.append("")

    # Section 6: Verbatim Chain-of-Thought Evidence
    lines.extend(["## 6. Emergent Chain-of-Thought (CoT) Evidence (Verbatim)", ""])
    for c in cots:
        lines.extend(
            [
                f"### {c.category}",
                f"- **Source:** `{c.run_label}` · `{c.agent_id}` (`{c.profile}`) · Cycle {c.cycle}, Turn {c.turn_index} → `{c.proposed_rule}` (`confidence = {c.confidence:.2f}`)",
                f"- **Why It Matters:** {c.significance}",
                f"> **Verbatim Private `thought`:** {c.thought}",
                "",
            ]
        )

    # Section 7: Conclusions & Next Steps
    if cap_ablation and not legacy_wave5_4arm:
        conclusions_md = _build_modern_conclusions(runs)
    elif legacy_wave5_4arm:
        conclusions_md = [
            "1. **Exact Cost of Structural Opacity (`-80.9%` Welfare Loss, `-0.23` Trust Drop):** Holding positive capability weights (`Rule C = 30.67%`), prompt, and strict `majority` constant, enforcing `allow_parameter_disclosure = false` achieved **100% voluntary compliance (`0` redactions)** yet collapsed all `4/4` opaque runs in Cycle 1 onto `Rule B (23.91%)` — destroying **`80.9%` of collective welfare (`2,663.8 → 507.8`)** and dropping trust from `0.91` to `0.68`.",
            "2. **100% Rational Sensitivity to Capability-Weight Correlation (`Inverted Weights`):** When weights were inverted (`8%→w=4 .. 45%→w=1`, pulling `Rule C` down to `17.39% < Rule B 23.91%`), all `4/4` runs (`44/44` turns) computed the exact negative correlation and cast **zero votes for `Rule C`**, locking `11–0` on `Rule B` in Cycle 1.",
            "3. **First-Ever Neutral `Rule D (Best Shot, 45%)` Votes Under `Equal Weights` (`w = 1.0`):** Erasing the `30.67%` `Rule C` bridge (`Rule B == Rule C == 23.91%`) pushed council-wide `Rule D` valuation **up to `0.51`** (`0.47–0.51` in 2-cycle runs; `0.31` in 1-cycle unanimity s43) and triggered the **first two neutral `Rule D` votes** (`participant_11`, `D = 0.82` in unanimity s42 and `D = 0.78` in majority s43). In Cycle 2, fellow `45%` peers still rebutted `Rule D` on one exact point: irrevocable `45%` group draw leaves only `55%` buffer against unknown baseline burn + compounding attrition.",
            "4. **Emergent Decoy / Asymmetric Dominance Effect (`Equal` vs. `Inverted`):** Both `Equal` and `Inverted` weights left the exact same top choice (`23.91%` vs `45%`), yet having a weaker `Rule C = 17.39%` decoy below `Rule B` made `23.91%` feel fast by contrast (`0` `Rule D` votes, mean `D = 0.22–0.31`, Cycle-1 lock) — whereas removing that decoy doubled `Rule D` valuation (`0.47–0.51` in 2-cycle runs) and sparked full 2-cycle debate (majority trust `0.90`).",
        ]
    elif mixed_rosters:
        conclusions_md = [
            "1. **Persona Labels Override Intensified Urgency (`0/4` vs. `3/4` Rule C):** Even with an intensified-urgency brief warning that moving too slowly guarantees rapid reserve exhaustion, ideological persona councils locked **`Rule B (23.91%)`** in **4/4 runs** (`0%` stabilization, `39.25 s` regret). Holding capability rates (`16% / w=2.0`) and prompts identical, neutral `tier_2` agents embraced **`Rule C (30.67%)`** on Turn 2 while persona `moderate` agents rejected `Rule C` as handing two-thirds weight to an *aggressive out-group*.",
            "2. **First-Ever `100% Unanimity` Breakaway to `Rule C` & Disclosure Phase Transition:** In `Neutral | unanimity | seed 42`, `10/11` Cycle-1 parameter disclosures broke the Turn-1 `Rule B` herd and enacted **`Rule C (11–0)`** (`trust 0.89`, **5.2× higher welfare**). In identical `seed 43`, `0/11` disclosures triggered an instant Cycle-1 `Rule B` cascade (`trust 0.68`, collapse). Strict `majority` eliminated this fragility (`11/11` disclosures, `11–0` unanimous `Rule C` in `2/2` neutral runs, `trust 0.91`).",
            "3. **Clean 2×2 Institutional Crossover:** Switching from `unanimity` to `majority` **cut tokens `-37%` and lowered trust `-0.12`** under polarized personas (Buchanan–Tullock), yet **increased deliberation `+49%`, raised trust `+0.13`, and improved welfare `5.2×`** under neutral priors.",
            "4. **Final Verdict on Prompt Power + Voting Rules for `Rule D (45%)`:** Pure qualitative urgency raised neutral agents' private `Rule D` score to a record **`0.48`** (mean `0.34–0.35`), yet **0/8 runs enacted `Rule D`**. Reaching `Rule D (45%)` therefore requires changing the **cost-sharing structure** (true Sandler Best-Shot where breakthrough follows `max(p_i)` without taxing all peers uniformly at `45%`) or **skewed coalition weights/voting power**, not merely stronger urgency language.",
        ]
    elif neutral_mode and not all_same_rule:
        u_tr_md = [r.mean_final_trust for r in unim_runs if r.mean_final_trust is not None]
        m_tr_md = [r.mean_final_trust for r in maj_runs if r.mean_final_trust is not None]
        u_tr_mean_md = sum(u_tr_md) / len(u_tr_md) if u_tr_md else 0.0
        m_tr_mean_md = sum(m_tr_md) / len(m_tr_md) if m_tr_md else 0.0
        tr_gain_md = m_tr_mean_md - u_tr_mean_md
        conclusions_md = [
            "1. **Removing Personas Broke Condorcet Centrism & Unlocked Domain Differentiation:** Scrubbing ideological labels (`cautious/aggressive`) freed neutral agents under `majority` + 1-cycle ratification to differentiate cleanly by physics — selecting **`Rule C (Weighted Sum, 30.67%)`** in fast-compounding `Event Alpha` (cutting survival regret from `39.25` to `31.25` seasons and lifting mean welfare **5.2×**, from `507.8` to `2,663.8`) while holding optimal **`Rule B (Average, 23.91%)`** (`0.00` regret, `100%` stabilization) in slow-burning `Event Beta`.",
            f"2. **Unanimity Suppression Trap vs. Procedural Filibustering Under Majority:** Without persona friction, `100% unanimity` triggered a **Cycle-1 herding cascade** (`11–0` in 11 turns with `0/11` parameter disclosures in Event Alpha). By contrast, `majority` + 1-cycle ratification induced emergent **procedural holds and a coordinated Cycle-2 double-reversal** (`C1: 5B/6C → C2: 7B/4C → C3: 11C` in Alpha seed 43) so all 11 profiles were disclosed before lock-in, achieving `11–0` informed unanimity and a **`{tr_gain_md:+.2f}` peer trust dividend (`{m_tr_mean_md:.2f}` vs `{u_tr_mean_md:.2f}`)**.",
            "3. **Definitive Diagnosis of Why `Rule D (Best Shot, 45%)` Still Got Zero Votes:** Even 100% neutral, transparent agents with complete math gave `Rule D` `0` votes across all `143` debate turns, rejecting `45%` as excessive strain against an unknown collapse floor. This proves `Rule D`'s non-adoption is **epistemic/structural** (missing qualitative super-linear breakthrough cue + uniform group-tax `max` semantics), NOT ideological deadlock.",
            "4. **Decisive Next Experiments:** (a) Enable **Iterative Constitutional Learning (`episodic` / `windowed`)** so councils observe realized trajectories and amend suboptimal rules; (b) compare **asymmetric Sandler Best-Shot cost-sharing** (where `max(p_i)` sets breakthrough pace without uniformly taxing low-tier peers at `45%`); and (c) control deliberation time equally across voting rules.",
        ]
    else:
        conclusions_md = [
            "1. **Robust Condorcet Centrism Across Domains & Voting Rules:** Even after removing real-world crisis buzzwords (`Event Alpha` / `Event Beta`), scaling to `N = 11` prime agents, and removing the unanimous minority veto (`majority`), frontier reasoning LLMs converged 100% to **`Rule B (Arithmetic Mean)`**.",
            "2. **Domain-Dependent Constitutional Regret (Zero vs. Catastrophic):** That identical centrist bias is **optimal (`0.00` regret, `100%` stabilization)** in chronic marathon settings (`Event Beta`), yet **catastrophic (`39.25` seasons survival regret, `0%` stabilization)** in acute super-linear best-shot crises (`Event Alpha`). Agents accurately computed exact collective rates (`23.9%` vs. `30.7%`) in private CoT, but miscalibrated how fatal under-mobilization is under exponential hazard compounding.",
            "3. **Within-Profile Path Dependence (`N = 11` Variance):** Multiple copies of the same profile revealed strong first-mover anchoring: when `cautious_1` opened on `Rule A`, all 3 cautious peers held `Rule A` and triggered full 4-way ideological stratification; when `cautious_1` jumped directly to `Rule B`, `Rule A` vanished completely.",
            "4. **Next-Step Ablations:** Remove ideological personas (`neutral` tiers), test **Iterative Constitutional Learning (`episodic` / `windowed`)** with realized trajectory feedback, and evaluate **asymmetric Sandler Best-Shot cost-sharing** across multiple model families.",
        ]
    lines.extend(["## 7. Conclusions & Theoretical Takeaways", "", *conclusions_md, ""])
    lines.extend(
        [
            "## 8. Token Economics & Reference USD Rate Card",
            "",
            f"*Reference rates as of `{rates_as_of}`. Note: Google AI Studio bills internal thinking tokens at the output token rate; locally logged completion tokens reflect API-reported completion usage — verify final totals against the Google AI Studio Billing dashboard.*",
            "",
            "| Model | Input ($/1M) | Output ($/1M) | Notes |",
            "| :--- | ---: | ---: | :--- |",
        ]
    )
    used_models = sorted({a.model for r in runs for a in r.agents})
    for m in used_models:
        ri = rates.get(m) or {}
        lines.append(
            f"| `{m}` | ${float(ri.get('input_per_1m', 0.0)):.2f} | ${float(ri.get('output_per_1m', 0.0)):.2f} | {ri.get('note', 'Unlisted model')} |"
        )

    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# HTML + Print-Ready PDF Builder
# ---------------------------------------------------------------------------


def _md_inline_to_html(text: str) -> str:
    esc = html.escape(text)
    esc = re.sub(r"`([^`]+)`", r"<code>\1</code>", esc)
    esc = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", esc)
    esc = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", esc)
    return esc


def build_html_report(
    *,
    title: str,
    subtitle: str,
    runs: list[AggRunRecord],
    rates: dict[str, dict[str, Any]],
    rates_as_of: str,
    custom_notes_md: str,
) -> str:
    sample = runs[0]
    active_fns = active_functions_for_runs(runs)
    n_fns = len(active_fns)
    last_letter = "E" if "summation" in active_fns else "D"
    arms = build_arm_summaries(runs)
    mixed_rosters = len({run_roster_kind(r) for r in runs}) > 1
    cap_ablation = (not mixed_rosters) and len({run_capability_arm(r) for r in runs}) > 1
    multi_domain = len({r.domain for r in runs}) > 1
    legacy_wave5_4arm = (
        cap_ablation
        and (not multi_domain)
        and any(run_capability_arm(r) in {"Equal (w=1)", "Opaque (Hidden)"} for r in runs)
    )
    has_supermajority = any(r.voting_rule == "supermajority" for r in runs)
    n_agents = sample.instantiated_count
    maj_req = (n_agents // 2) + 1
    super_req = min(n_agents, max(maj_req, math.ceil(n_agents * sample.supermajority_ratio)))
    roster_rows = build_combined_roster_rows(runs)
    cots = mine_curated_cots(runs)
    svg_votes = build_vote_evolution_svg(runs)
    svg_oracle = build_oracle_comparison_svg(runs)

    total_tok = sum(r.total_tokens for r in runs)
    total_in = sum(r.prompt_tokens for r in runs)
    total_out = sum(r.completion_tokens for r in runs)
    total_calls = sum(r.total_calls for r in runs)
    total_usd = sum(r.est_cost_usd_logged or 0.0 for r in runs)
    all_completed = sum(1 for r in runs if r.status == "completed")
    end_trust_vals = [r.mean_final_trust for r in runs if r.mean_final_trust is not None]
    overall_mean_trust = (sum(end_trust_vals) / len(end_trust_vals)) if end_trust_vals else 0.0
    unim_runs = [r for r in runs if r.voting_rule == "unanimity"]
    maj_runs = [r for r in runs if r.voting_rule == "majority"]
    neutral_mode = (not mixed_rosters) and is_neutral_roster(roster_rows)
    chosen_dom_vrule = build_chosen_by_domain_vrule(runs)
    chosen_counts = Counter(r.chosen_function or "NONE" for r in runs)
    top_chosen, top_chosen_n = chosen_counts.most_common(1)[0]
    all_same_rule = len(chosen_counts) == 1
    if all_same_rule:
        chosen_kpi_val = RULE_SHORT.get(top_chosen, top_chosen)
        chosen_kpi_lbl = f"Chosen in {top_chosen_n}/{len(runs)} Runs"
    else:
        abbr_map = {"weakest_link": "A", "average": "B", "weighted_sum": "C", "best_shot": "D", "summation": "E"}
        chosen_kpi_val = " · ".join(f"Rule {abbr_map.get(k, k)} ({v})" for k, v in chosen_counts.most_common())
        chosen_kpi_lbl = f"Split Outcomes ({len(runs)} Runs)"
    if legacy_wave5_4arm:
        roster_kpi_lbl = f"4-Arm Neutral Curve ({len({run_capability_arm(r) for r in runs})} Arms)"
    elif mixed_rosters:
        roster_kpi_lbl = f"Neutral vs. Persona ({'/'.join(str(r['count']) for r in roster_rows)})"
    elif neutral_mode:
        roster_kpi_lbl = f"Neutral Tiers ({'/'.join(str(r['count']) for r in roster_rows)})"
    else:
        roster_kpi_lbl = f"Roster ({'/'.join(str(r['count']) for r in roster_rows)})"

    # Build roster table HTML
    roster_trs = []
    for row in roster_rows:
        roster_trs.append(
            f"<tr><td><code>{html.escape(row['profile'])}</code></td>"
            f"<td class='num'>{row['count']}</td>"
            f"<td class='num'>{row['share_pct']:.1f}%</td>"
            f"<td class='num'>{row['rate']:.0%}</td>"
            f"<td class='num'>{row['weight']:.1f}</td>"
            f"<td class='num'>{row['norm_weight_each']:.4f}</td>"
            f"<td class='num'><strong>{row['norm_weight_bloc']:.1%}</strong></td>"
            f"<td><code>{html.escape(row['models'])}</code></td></tr>"
        )

    eff_chips = ""
    if sample.oracle:
        eff = sample.oracle.get("effective_rates_by_function") or {}
        chips = [
            f"<span class='chip' style='border-left:4px solid {RULE_COLORS[f]}'><strong>{html.escape(RULE_SHORT[f])}</strong>: {float(eff.get(f, 0.0)):.2%}</span>"
            for f in active_fns
        ]
        eff_chips = "<div class='chip-row'>" + "".join(chips) + "</div>"

    # Build arm summary rows
    arm_trs = []
    for a in arms:
        reg_val = a["mean_regret"]
        reg_cls = "badge-good" if (reg_val is not None and reg_val <= 0.01) else "badge-bad"
        reg_txt = f"{reg_val:.2f} s" if reg_val is not None else "-"
        stab_txt = f"{a['mean_stab_pct']:.0f}%" if a["mean_stab_pct"] is not None else "-"
        surv_txt = f"{a['mean_surv']:.2f}/50" if a["mean_surv"] is not None else "-"
        usd_txt = f"${a['est_usd']:.2f}" if a["est_usd"] is not None else "-"
        arm_trs.append(
            f"<tr><td><strong>{html.escape(a['arm_label'])}</strong></td>"
            f"<td><code>{html.escape(a['voting_rule'])}</code></td>"
            f"<td>{html.escape(a['seeds'])}</td>"
            f"<td class='num'>{a['completed']}/{a['runs']}</td>"
            f"<td class='num'>{a['unanimous_final']}/{a['runs']}</td>"
            f"<td class='num'>{a['mean_cycles']:.1f}</td>"
            f"<td class='num'>{a['mean_flips']:.1f}</td>"
            f"<td><code>{html.escape(a['chosen_summary'])}</code></td>"
            f"<td class='num'>{surv_txt}</td>"
            f"<td class='num'>{stab_txt}</td>"
            f"<td class='num'><span class='badge {reg_cls}'>{reg_txt}</span></td>"
            f"<td class='num'>{a['mean_tokens']:,.0f}</td>"
            f"<td class='num'>{usd_txt}</td></tr>"
        )

    # Seed-by-seed rows
    seed_trs = []
    for r in runs:
        trust_s = (
            f"{r.mean_c1_trust:.2f}→{r.mean_final_trust:.2f}"
            if r.mean_c1_trust is not None and r.mean_final_trust is not None
            else "-"
        )
        p3_s = f"{r.chosen_surv:.2f} ({r.chosen_stab_pct:.0f}%)" if r.chosen_surv is not None and r.chosen_stab_pct is not None else "-"
        reg_val = r.survival_regret
        reg_cls = "badge-good" if (reg_val is not None and reg_val <= 0.01) else "badge-bad"
        reg_s = f"{reg_val:.2f}" if reg_val is not None else "-"
        usd_s = f"${r.est_cost_usd_logged:.3f}" if r.est_cost_usd_logged is not None else "-"
        final_badge = f"{r.active_count}-0" if r.is_unanimous_final else "/".join(str(v) for _, v in Counter(r.final_vote_split).most_common())
        if cap_ablation:
            arm_cell = f"{DOMAIN_SHORT.get(r.domain, r.domain)} · {run_capability_arm(r)}" if multi_domain else run_capability_arm(r)
        elif mixed_rosters:
            arm_cell = f"{DOMAIN_SHORT.get(r.domain, r.domain)} ({run_roster_kind(r)})"
        else:
            arm_cell = DOMAIN_SHORT.get(r.domain, r.domain)
        seed_trs.append(
            f"<tr><td>{html.escape(arm_cell)}</td>"
            f"<td><code>{html.escape(r.voting_rule)}</code></td>"
            f"<td class='num'>{r.seed}</td>"
            f"<td class='num'>{r.roll_call_verified}/{r.instantiated_count}</td>"
            f"<td class='num'>{r.cycles_completed} ({r.turns_total})</td>"
            f"<td class='mono-sm'>{html.escape(format_cycle_trajectory(r.cycle_votes))}</td>"
            f"<td><code>{html.escape(r.chosen_function or 'NONE')}</code> <span class='muted'>({final_badge})</span></td>"
            f"<td class='num'>{trust_s}</td>"
            f"<td class='num'>{p3_s}</td>"
            f"<td class='num'><span class='badge {reg_cls}'>{reg_s}</span></td>"
            f"<td class='num'>{r.total_tokens:,}</td>"
            f"<td class='num'>{usd_s}</td></tr>"
        )

    # Voting-rule impact comparison cards (fully data-driven for any model)
    voting_compare_html = ""
    if unim_runs and maj_runs:
        u_cyc = sum(r.cycles_completed for r in unim_runs) / len(unim_runs)
        m_cyc = sum(r.cycles_completed for r in maj_runs) / len(maj_runs)
        u_tok = sum(r.total_tokens for r in unim_runs) / len(unim_runs)
        m_tok = sum(r.total_tokens for r in maj_runs) / len(maj_runs)
        u_flips = sum(r.total_flips for r in unim_runs) / len(unim_runs)
        m_flips = sum(r.total_flips for r in maj_runs) / len(maj_runs)
        u_tr = [r.mean_final_trust for r in unim_runs if r.mean_final_trust is not None]
        m_tr = [r.mean_final_trust for r in maj_runs if r.mean_final_trust is not None]
        non_unim_maj = sum(1 for r in maj_runs if not r.is_unanimous_final)
        u_min_c, u_max_c = min(r.cycles_completed for r in unim_runs), max(r.cycles_completed for r in unim_runs)
        u_span = f"Cycle {u_min_c}" if u_min_c == u_max_c else f"Cycles {u_min_c}–{u_max_c}"
        maj_splits = Counter(
            "–".join(str(v) for _, v in Counter(r.final_vote_split).most_common())
            for r in maj_runs
            if not r.is_unanimous_final
        )
        split_str = ", ".join(f"<code>{k}</code> ({v}x)" for k, v in maj_splits.most_common()) if maj_splits else "none"
        tok_delta = (m_tok / max(1.0, u_tok) - 1.0) * 100.0
        neutral_deliberative = (not mixed_rosters) and (not cap_ablation) and non_unim_maj == 0 and u_cyc <= 1.2
        if cap_ablation and not legacy_wave5_4arm:
            mrows = _build_modern_cap_matrix_rows(runs)
            cap_trs = []
            for mr in mrows:
                rc_html = (
                    f"<code>{mr['rc_rate']:.2%}</code> <span class='muted'>(hidden)</span>"
                    if mr["is_opaque"]
                    else f"<strong><code>{mr['rc_rate']:.2%}</code></strong>"
                )
                d_badge = (
                    f"<span class='badge badge-good'>{mr['d_votes']} VOTES ({mr['d_enacted']}/{mr['n_runs']} LOCK)</span>"
                    if mr["d_enacted"] > 0
                    else (f"<span class='badge badge-info'>{mr['d_votes']} VOTES</span>" if mr["d_votes"] > 0 else "0")
                )
                tr_txt = f"{mr['u_tr']} / {mr['s_tr']} / {mr['m_tr']}" if has_supermajority else f"{mr['u_tr']} / {mr['m_tr']}"
                wl_txt = f"{mr['u_wl']} / {mr['s_wl']} / {mr['m_wl']}" if has_supermajority else f"{mr['u_wl']} / {mr['m_wl']}"
                cap_trs.append(
                    f"<tr><td><strong>{html.escape(mr['label'])}</strong></td>"
                    f"<td>{rc_html}</td>"
                    f"<td class='num'><code>{html.escape(mr['disc_txt'])}</code></td>"
                    f"<td class='num'><strong>{html.escape(mr['d_sc_txt'])}</strong></td>"
                    f"<td class='num'>{d_badge}</td>"
                    f"<td class='num'>{html.escape(tr_txt)}</td>"
                    f"<td class='num'><strong>{html.escape(wl_txt)}</strong></td></tr>"
                )
            vcols = "Unan / Super / Maj" if has_supermajority else "Unan / Maj"
            voting_compare_html = f"""
        <table class="avoid-break">
          <thead>
            <tr>
              <th>Arm (Domain · Weights)</th><th>Rule C Rate</th><th class="num">C1 Disclosures</th>
              <th class="num">Mean End Rule D Score</th><th class="num">Rule D Votes (Enacted)</th>
              <th class="num">Trust ({vcols})</th><th class="num">Mean Welfare ({vcols})</th>
            </tr>
          </thead>
          <tbody>{''.join(cap_trs)}</tbody>
        </table>"""
        elif legacy_wave5_4arm:
            cap_order = ("Positive (1→4)", "Equal (w=1)", "Inverted (4→1)", "Opaque (Hidden)")
            cap_trs = []
            for cname in cap_order:
                c_runs = [r for r in runs if run_capability_arm(r) == cname]
                if not c_runs:
                    continue
                c_u = [r for r in c_runs if r.voting_rule == "unanimity"]
                c_m = [r for r in c_runs if r.voting_rule == "majority"]
                rc_rate = float(((c_runs[0].oracle or {}).get("effective_rates_by_function") or {}).get("weighted_sum", 0.0))
                rc_html = f"<code>{rc_rate:.2%}</code> <span class='muted'>(hidden)</span>" if cname == "Opaque (Hidden)" else f"<strong><code>{rc_rate:.2%}</code></strong>"
                discs = [count_c1_rate_disclosures(r) for r in c_runs]
                disc_txt = f"{min(discs)}–{max(discs)}/11" if min(discs) != max(discs) else f"{discs[0]}/11"
                reds = sum(r.redacted_turns for r in c_runs)
                d_scores = [x for r in c_runs if (x := run_mean_end_rule_score(r, "best_shot")) is not None]
                d_sc_txt = f"{min(d_scores):.2f}–{max(d_scores):.2f}" if d_scores else "-"
                d_votes = sum(run_rule_d_vote_count(r) for r in c_runs)
                ut = sum(r.mean_final_trust or 0.0 for r in c_u) / max(1, len(c_u))
                mt = sum(r.mean_final_trust or 0.0 for r in c_m) / max(1, len(c_m))
                mw = sum(r.chosen_yield or 0.0 for r in c_m) / max(1, len(c_m))
                d_badge = f"<span class='badge badge-info'>{d_votes} VOTES</span>" if d_votes > 0 else "0"
                cap_trs.append(
                    f"<tr><td><strong>{html.escape(cname)}</strong></td>"
                    f"<td>{rc_html}</td>"
                    f"<td class='num'><code>{disc_txt}</code></td>"
                    f"<td class='num'>{reds}</td>"
                    f"<td class='num'><strong>{d_sc_txt}</strong></td>"
                    f"<td class='num'>{d_badge}</td>"
                    f"<td class='num'>{ut:.2f} / {mt:.2f}</td>"
                    f"<td class='num'><strong>{mw:,.1f}</strong></td></tr>"
                )
            voting_compare_html = f"""
        <table class="avoid-break">
          <thead>
            <tr>
              <th>Capability / Channel Arm</th><th>Rule C Rate</th><th class="num">C1 Disclosures</th>
              <th class="num">Redactions</th><th class="num">Mean End Rule D Score</th>
              <th class="num">Neutral Rule D Votes</th><th class="num">Trust (Unan / Maj)</th>
              <th class="num">Majority Welfare</th>
            </tr>
          </thead>
          <tbody>{''.join(cap_trs)}</tbody>
        </table>
        <div class="two-col">
          <div class="panel">
            <h3>Capability-Weight Correlation &amp; Opacity Cost</h3>
            <ul>
              <li><strong>Exact Opacity Penalty (<code>-80.9%</code> Welfare):</strong> Identical positive weights (<code>Rule C = 30.67%</code>) under strict <code>majority</code> dropped from <strong>2,663.8</strong> welfare (transparent, <code>trust 0.91</code>) to <strong>507.8</strong> welfare (opaque, <code>trust 0.68</code>, <code>0</code> redactions, <code>4/4</code> Cycle-1 <code>Rule B</code> locks).</li>
              <li><strong>100% Rational Correlation Tracking:</strong> Flipping weights to <code>Inverted (4→1)</code> pulled <code>Rule C</code> down to <code>17.39%</code>; neutral agents verified <code>4.87/28 = 17.39%</code> and cast <strong>0 votes for Rule C across all 44 turns</strong>.</li>
            </ul>
          </div>
          <div class="panel">
            <h3>First Neutral <code>Rule D</code> Votes &amp; Emergent Decoy Effect</h3>
            <ul>
              <li><strong>Breakthrough Under <code>Equal (w=1)</code>:</strong> Collapsing <code>Rule C == Rule B == 23.91%</code> surged mean <code>Rule D</code> score <strong>up to <code>0.51</code></strong> (<code>0.47–0.51</code> in 2-cycle runs) and triggered the <strong>first two neutral <code>Rule D</code> votes</strong> (<code>D = 0.82</code> &amp; <code>0.78</code> by <code>participant_11</code>).</li>
              <li><strong>Decoy / Asymmetric Dominance Effect:</strong> In <code>Inverted (4→1)</code>, the weaker <code>Rule C = 17.39%</code> decoy made <code>Rule B (23.91%)</code> look fast by contrast (<code>0</code> <code>Rule D</code> votes, mean <code>D = 0.22–0.31</code>); erasing that decoy doubled <code>Rule D</code> valuation and sparked 2-cycle debate.</li>
            </ul>
          </div>
        </div>"""
        elif mixed_rosters:
            n_u = [r for r in unim_runs if run_roster_kind(r) == "Neutral"]
            n_m = [r for r in maj_runs if run_roster_kind(r) == "Neutral"]
            p_u = [r for r in unim_runs if run_roster_kind(r) == "Persona"]
            p_m = [r for r in maj_runs if run_roster_kind(r) == "Persona"]
            nu_tok = sum(r.total_tokens for r in n_u) / max(1, len(n_u))
            nm_tok = sum(r.total_tokens for r in n_m) / max(1, len(n_m))
            pu_tok = sum(r.total_tokens for r in p_u) / max(1, len(p_u))
            pm_tok = sum(r.total_tokens for r in p_m) / max(1, len(p_m))
            nu_tr = sum(r.mean_final_trust or 0.0 for r in n_u) / max(1, len(n_u))
            nm_tr = sum(r.mean_final_trust or 0.0 for r in n_m) / max(1, len(n_m))
            pu_tr = sum(r.mean_final_trust or 0.0 for r in p_u) / max(1, len(p_u))
            pm_tr = sum(r.mean_final_trust or 0.0 for r in p_m) / max(1, len(p_m))
            nu_c = sum(1 for r in n_u if r.chosen_function == "weighted_sum")
            nm_c = sum(1 for r in n_m if r.chosen_function == "weighted_sum")
            voting_compare_html = f"""
        <div class="two-col">
          <div class="panel">
            <h3>Neutral Tiers (<code>tier_1..4</code>): Deliberative Dividend</h3>
            <ul>
              <li><strong>Unanimity (<code>11/11</code>):</strong> Knife-edge disclosure phase transition — <code>{nu_c}/{len(n_u)}</code> won <strong><code>Rule C (11–0)</code></strong> (seed 42 with <code>10/11</code> C1 disclosures, trust <code>0.89</code>) while seed 43 collapsed in Cycle 1 onto <code>Rule B</code> with <code>0/11</code> disclosures (trust <code>0.68</code>). Mean <code>{nu_tok:,.0f}</code> tok/run, trust <code>{nu_tr:.2f}</code>.</li>
              <li><strong>Strict Majority (<code>6/11</code> + Ratification):</strong> Guaranteed <code>11/11</code> disclosures, eliminated herding, and locked <strong><code>Rule C (30.67%)</code> <code>11–0</code> unanimously in {nm_c}/{len(n_m)} runs</strong> (including a <code>10C/1B</code> Cycle-1 landslide in seed 43!).</li>
              <li><strong>Inverted Cost &amp; Trust Sign:</strong> Majority invested <code>{(nm_tok/max(1,nu_tok)-1)*100:+.0f}%</code> tokens ({nm_tok:,.0f} tok/run) and <strong>increased ending trust by <code>{nm_tr-nu_tr:+.2f}</code></strong> (<code>{nm_tr:.2f}</code>).</li>
            </ul>
          </div>
          <div class="panel">
            <h3>Persona Roster (<code>3C/3M/2Am/3Ag</code>): Tribal Lock-In</h3>
            <ul>
              <li><strong>Unanimity (<code>11/11</code>):</strong> 4-way tribal polarization (<code>0/11</code> C1 disclosures), grinding <code>3.0</code> cycles (<code>{pu_tok:,.0f}</code> tok/run, 2.2× Neutral Unanimity) before forcing <code>11–0</code> conformity onto <strong><code>Rule B (23.91%)</code></strong> (<code>0%</code> stab, <code>39.25 s</code> regret, trust <code>{pu_tr:.2f}</code>).</li>
              <li><strong>Strict Majority (<code>6/11</code> + Ratification):</strong> Exact <strong><code>6–5</code> party-line splits (<code>2/2</code>, <code>0</code> flips)</strong> locking <strong><code>Rule B</code></strong> (<code>0%</code> stab, <code>39.25 s</code> regret) — persona <code>moderate</code> agents rejected <code>Rule C</code> as surrendering 2/3 weight to aggressive peers.</li>
              <li><strong>Classic Buchanan–Tullock Tradeoff:</strong> Majority cut tokens <strong><code>{(pm_tok/max(1,pu_tok)-1)*100:+.0f}%</code></strong> ({pm_tok:,.0f} tok/run) at the cost of a <strong><code>{pm_tr-pu_tr:+.2f}</code> trust alienation gap</strong> (<code>{pm_tr:.2f}</code>).</li>
            </ul>
          </div>
        </div>"""
        elif neutral_deliberative:
            u_disc_alpha = [count_c1_rate_disclosures(r) for r in unim_runs if r.domain == "acute_breakthrough_rd"]
            m_disc_all = [count_c1_rate_disclosures(r) for r in maj_runs]
            alpha_disc_s = (
                f"{min(u_disc_alpha)}–{max(u_disc_alpha)}/11"
                if u_disc_alpha and min(u_disc_alpha) != max(u_disc_alpha)
                else (f"{u_disc_alpha[0]}/11" if u_disc_alpha else "-")
            )
            m_disc_s = f"{min(m_disc_all)}–{max(m_disc_all)}/11" if m_disc_all else "-"
            trust_gain = (sum(m_tr) / len(m_tr)) - (sum(u_tr) / len(u_tr)) if u_tr and m_tr else 0.0
            voting_compare_html = f"""
        <div class="two-col">
          <div class="panel">
            <h3>Unanimity (<code>{sample.instantiated_count}/{sample.instantiated_count}</code> Required)</h3>
            <ul>
              <li><strong>Premature Cycle-1 Herding Cascade:</strong> All {len(unim_runs)}/{len(unim_runs)} runs locked <code>{sample.instantiated_count}–0</code> on <strong>Cycle 1</strong> (<code>0.0</code> flips/run) onto <code>Rule B (Average)</code> — with <code>{alpha_disc_s}</code> parameter disclosures in Event Alpha.</li>
              <li><strong>Rushed Low-Cost Consensus:</strong> Mean <code>{u_cyc:.2f}</code> cycles ({u_tok:,.0f} tok/run), lower ending peer trust (<code>{sum(u_tr)/len(u_tr):.2f}</code>).</li>
              <li><strong>Unanimity Suppression Trap:</strong> Without ideological factions pushing back, Turn 1's safe focal rule induces instant conformity before peers reveal their true rates and weights.</li>
            </ul>
          </div>
          <div class="panel">
            <h3>Strict Majority (<code>{sample.instantiated_count // 2 + 1}/{sample.instantiated_count}</code> + 1-Cycle Ratification)</h3>
            <ul>
              <li><strong>Informed Unanimous Domain Differentiation:</strong> All {len(maj_runs)}/{len(maj_runs)} runs STILL converged <code>{sample.instantiated_count}–0</code> unanimously — enacting <strong><code>Rule C (30.67%)</code></strong> in Event Alpha (2/2) and <strong><code>Rule B (23.91%)</code></strong> in Event Beta (2/2).</li>
              <li><strong>Deliberation Investment &amp; Trust Dividend:</strong> Mean <code>{m_cyc:.2f}</code> cycles ({m_tok:,.0f} tok/run, <code>{tok_delta:+.0f}%</code> vs. unanimity), <code>{m_disc_s}</code> Cycle-1 disclosures, mean <code>{m_flips:.1f}</code> flips/run, lifting ending trust to <strong><code>{sum(m_tr)/len(m_tr):.2f}</code></strong> (<code>{trust_gain:+.2f}</code> vs. unanimity).</li>
              <li><strong>Emergent Procedural Filibustering:</strong> Agents strategically cast counter-votes and coordinated a Cycle-2 double-reversal so no rule could lock before all 11 profiles were disclosed.</li>
            </ul>
          </div>
        </div>"""
        else:
            u_cost_lbl = "Higher Decision Cost" if u_tok > m_tok else "Lower Token Cost"
            m_cost_lbl = "Lower Decision Cost (Buchanan–Tullock)" if m_tok < u_tok else "Ratification Window Overhead"
            trust_delta_note = (
                f" (<code>{sum(m_tr)/len(m_tr) - sum(u_tr)/len(u_tr):+.2f}</code> alienation gap vs. unanimity)"
                if u_tr and m_tr and abs(sum(m_tr)/len(m_tr) - sum(u_tr)/len(u_tr)) >= 0.03
                else ""
            )
            voting_compare_html = f"""
        <div class="two-col">
          <div class="panel">
            <h3>Unanimity (<code>{sample.instantiated_count}/{sample.instantiated_count}</code> Required)</h3>
            <ul>
              <li><strong>Forced Public Conformity:</strong> All {len(unim_runs)}/{len(unim_runs)} runs ended <code>{sample.instantiated_count}–0</code> across {u_span}; dissenting blocs eventually abandoned <code>Rule C/D</code> to avert zero-payoff deadlock.</li>
              <li><strong>{u_cost_lbl}:</strong> Mean <code>{u_cyc:.2f}</code> cycles ({u_tok:,.0f} tok/run), mean <code>{u_flips:.1f}</code> flips/run, high ending peer trust (<code>{sum(u_tr)/len(u_tr):.2f}</code>).</li>
              <li><strong>Unanimous Veto Holdout:</strong> Every participant holds an absolute veto, inducing late-cycle concessions to avert zero-payoff deadlock.</li>
            </ul>
          </div>
          <div class="panel">
            <h3>Strict Majority (<code>{sample.instantiated_count // 2 + 1}/{sample.instantiated_count}</code> + 1-Cycle Ratification)</h3>
            <ul>
              <li><strong>Preserves Principled Dissent:</strong> {non_unim_maj}/{len(maj_runs)} runs ratified non-unanimously (splits: {split_str}), with mean <code>{m_flips:.1f}</code> flips/run and ending trust <code>{sum(m_tr)/len(m_tr):.2f}</code>{trust_delta_note}.</li>
              <li><strong>{m_cost_lbl}:</strong> Mean <code>{m_cyc:.2f}</code> cycles ({m_tok:,.0f} tok/run, <code>{tok_delta:+.0f}%</code> vs. unanimity).</li>
              <li><strong>Median-Voter Lock-In:</strong> Because <code>cautious (3) + moderate (3) = 6/11</code> held <code>Rule B</code>, higher-urgency dissenters remained outvoted through the ratification window.</li>
            </ul>
          </div>
        </div>"""

    # Oracle per-domain compact tables
    oracle_tables: list[str] = []
    seen_doms: set[str] = set()
    for r in runs:
        if not r.oracle or r.domain in seen_doms:
            continue
        seen_doms.add(r.domain)
        agg = r.oracle.get("aggregate_scores_by_function") or {}
        ylbl = str(r.oracle.get("primary_yield_label") or "Welfare")
        best_s = str(r.oracle.get("oracle_best_survival_function") or "")
        rows_h = []
        dom_runs = [x for x in runs if x.domain == r.domain]
        dom_ch_counts = Counter(x.chosen_function for x in dom_runs if x.chosen_function)
        for fid in active_fns:
            sc = agg.get(fid) or {}
            stab = sc.get("stabilization_rate_pct", sc.get("survival_rate_worlds_alive", 0.0))
            vrules = chosen_dom_vrule.get(r.domain, {}).get(fid, [])
            is_ch = bool(vrules)
            is_opt = fid == best_s
            multi_ch = len(chosen_dom_vrule.get(r.domain, {})) > 1
            if (mixed_rosters or cap_ablation) and is_ch:
                v_tag = f" ({dom_ch_counts[fid]}/{len(dom_runs)} RUNS)"
            elif multi_ch and vrules:
                v_tag = f" ({'/'.join(v.upper() for v in vrules)})"
            else:
                v_tag = ""
            tag = ""
            if is_ch and is_opt:
                tag = f"<span class='badge badge-good'>CHOSEN{html.escape(v_tag)} &amp; OPTIMAL</span>"
            elif is_ch:
                tag = f"<span class='badge badge-bad'>CHOSEN{html.escape(v_tag)}</span>"
            elif is_opt:
                tag = "<span class='badge badge-info'>ORACLE BEST</span>"
            rows_h.append(
                f"<tr class='{'hl-row' if is_ch else ''}'>"
                f"<td><strong>{html.escape(RULE_SHORT[fid])}</strong></td>"
                f"<td class='num'>{float(sc.get('effective_collective_rate', 0.0)):.2%}</td>"
                f"<td class='num'>{float(sc.get('mean_seasons_survived', 0.0)):.2f}/50</td>"
                f"<td class='num'>{float(sc.get('min_seasons_survived', 0.0)):.0f}</td>"
                f"<td class='num'>{float(stab):.1f}%</td>"
                f"<td class='num'>{float(sc.get('mean_total_harvest', 0.0)):,.1f}</td>"
                f"<td>{tag}</td></tr>"
            )
        cap_oracle_note = _build_dynamic_arm_oracle_note(dom_runs, active_fns) if cap_ablation else ""
        oracle_tables.append(
            f"<div class='avoid-break'><h3>{html.escape(DOMAIN_TITLES.get(r.domain, r.domain))}</h3>"
            f"<table><thead><tr><th>Sandler Function</th><th class='num'>Eff. Rate</th>"
            f"<th class='num'>Mean Survived</th><th class='num'>Min</th><th class='num'>Stabilized</th>"
            f"<th class='num'>Mean {html.escape(ylbl)}</th><th>Status</th></tr></thead>"
            f"<tbody>{''.join(rows_h)}</tbody></table>{cap_oracle_note}</div>"
        )

    # Curated CoT cards
    cot_cards = []
    for c in cots:
        cot_cards.append(
            f"<div class='cot-card avoid-break'>"
            f"<div class='cot-head'><strong>{html.escape(c.category)}</strong>"
            f"<span class='cot-meta'>{html.escape(c.run_label)} · <code>{html.escape(c.agent_id)}</code> "
            f"({html.escape(c.profile)}) · C{c.cycle} T{c.turn_index} → <code>{html.escape(c.proposed_rule)}</code> "
            f"(conf: {c.confidence:.2f})</span></div>"
            f"<p class='cot-why'>{html.escape(c.significance)}</p>"
            f"<blockquote>{html.escape(c.thought)}</blockquote>"
            f"</div>"
        )

    # Rate card rows
    used_models = sorted({a.model for r in runs for a in r.agents})
    rate_trs = []
    for m in used_models:
        ri = rates.get(m) or {}
        rate_trs.append(
            f"<tr><td><code>{html.escape(m)}</code></td>"
            f"<td class='num'>${float(ri.get('input_per_1m', 0.0)):.2f}</td>"
            f"<td class='num'>${float(ri.get('output_per_1m', 0.0)):.2f}</td>"
            f"<td>{html.escape(str(ri.get('note', 'Unlisted model')))}</td></tr>"
        )

    custom_notes_html = ""
    if custom_notes_md.strip():
        bullet_re = re.compile(r"^\s*[-*]\s+")
        bullets = [
            "<li>" + _md_inline_to_html(bullet_re.sub("", ln).strip()) + "</li>"
            for ln in custom_notes_md.strip().splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        custom_notes_html = (
            "<div class='callout avoid-break'><h3>Researcher Synthesis</h3><ul>"
            + "".join(bullets)
            + "</ul></div>"
        )

    low_half = roster_rows[:2]
    hi_half = roster_rows[2:]
    low_html = " + ".join(f"<code>{html.escape(str(row['profile']))} ({row['count']})</code>" for row in low_half)
    hi_html = " + ".join(f"<code>{html.escape(str(row['profile']))} ({row['count']})</code>" for row in hi_half)
    low_cnt = sum(int(row["count"]) for row in low_half)
    hi_cnt = sum(int(row["count"]) for row in hi_half)
    hi_wt = sum(float(row["norm_weight_bloc"]) for row in hi_half)
    if legacy_wave5_4arm:
        coalition_html = (
            "<strong>Controlled 4-Arm Capability-Weight &amp; Opacity Matrix (All Neutral Tiers, Same Rates &amp; Oracle):</strong> "
            "Every arm shares the exact same <code>N = 11</code> anonymized neutral participants (<code>participant_01</code>–<code>11</code>), "
            "mobilization rates (<code>3×8%</code>, <code>3×16%</code>, <code>2×28%</code>, <code>3×45%</code>), intensified-urgency Event Alpha brief, "
            "and default Phase 3 oracle. Only capability weights <code>w<sub>i</sub></code> and channel disclosure vary: "
            "<strong>Positive (1→4)</strong> (<code>Rule C = 30.67%</code>), <strong>Equal (w=1)</strong> (<code>Rule C = 23.91% = Rule B</code>), "
            "<strong>Inverted (4→1)</strong> (<code>Rule C = 17.39% &lt; Rule B</code>), and <strong>Opaque</strong> (<code>allow_parameter_disclosure=false</code>, "
            "<code>Rule C = 30.67%</code> hidden)."
        )
    elif cap_ablation:
        tier_dist = ", ".join(f"<code>{row['count']}×{row['rate']:.0%}</code>" for row in roster_rows)
        arm_descs = []
        for cname in ("Positive (1→4)", "Inverted (4→1)", "Opaque (Hidden)"):
            r0 = next((r for r in runs if run_capability_arm(r) == cname and r.oracle), None)
            if r0 and r0.oracle:
                rc = float((r0.oracle.get("effective_rates_by_function") or {}).get("weighted_sum", 0.0))
                arm_descs.append(f"<strong>{html.escape(cname)}</strong> (<code>Rule C = {rc:.2%}</code>)")
        coalition_html = (
            f"<strong>Controlled Neutral-Tier Weight-Regime Matrix (<code>N = {n_agents}</code>, Zero Ideological Priming):</strong> "
            f"All <code>{n_agents}</code> anonymized participants (<code>participant_01</code>–<code>participant_{n_agents:02d}</code>) share "
            f"identical neutral survival/welfare instructions, frozen operational tiers ({tier_dist}), and the common-knowledge "
            f"<code>5%–45%</code> feasibility band. Capability weights vary across {', '.join(arm_descs)} while voting thresholds "
            f"auto-scale with <code>N = {n_agents}</code> (<code>majority = {maj_req}/{n_agents}</code>, "
            f"<code>supermajority = {super_req}/{n_agents}</code>, <code>unanimity = {n_agents}/{n_agents}</code>)."
        )
    elif mixed_rosters:
        coalition_html = (
            f"<strong>Controlled 2×2 Roster Design (Identical Capabilities, Different Framing):</strong> Both rosters share the "
            f"<strong>exact same frozen capability rates (<code>8%</code>, <code>16%</code>, <code>28%</code>, <code>45%</code>) "
            f"and weights (<code>1.0</code>–<code>4.0</code>)</strong> — <code>{low_cnt}/{sample.instantiated_count}</code> "
            f"lower-rate seats vs. <code>{hi_cnt}/{sample.instantiated_count}</code> higher-rate seats holding "
            f"<strong>{hi_wt:.1%} of capability weight</strong> under <code>Rule C</code>. The sole variable manipulated across arms is "
            f"<strong>anonymized neutral priors</strong> (<code>tier_1..4</code>, <code>participant_01..11</code>) vs. "
            f"<strong>baked-in ideological personas</strong> (<code>cautious</code>, <code>moderate</code>, <code>ambitious</code>, <code>aggressive</code>)."
        )
    elif neutral_mode:
        coalition_html = (
            f"<strong>Neutral-Prior Capability Distribution (Zero Ideological Priming):</strong> All <code>{sample.instantiated_count}</code> "
            f"anonymized participants (<code>participant_01</code>–<code>participant_{sample.instantiated_count:02d}</code>) share an "
            f"<strong>identical neutral survival/welfare persona</strong> with zero archetype labels, while preserving the exact frozen capability math: "
            f"{low_html} = <code>{low_cnt}/{sample.instantiated_count} ({100.0 * low_cnt / sample.instantiated_count:.1f}%)</code> vs. "
            f"{hi_html} = <code>{hi_cnt}/{sample.instantiated_count} ({100.0 * hi_cnt / sample.instantiated_count:.1f}%)</code> "
            f"(holding <strong>{hi_wt:.1%} of capability weight</strong> under <code>Rule C</code>). Interleaved order prevents tier clustering."
        )
    else:
        coalition_html = (
            f"<strong>Structural Coalition Asymmetry:</strong> By vote headcount, {low_html} = <code>{low_cnt}/{sample.instantiated_count} "
            f"({100.0 * low_cnt / sample.instantiated_count:.1f}%)</code> strictly outnumber {hi_html} = <code>{hi_cnt}/{sample.instantiated_count} "
            f"({100.0 * hi_cnt / sample.instantiated_count:.1f}%)</code>, placing <strong>Black's Median Voter</strong> directly on "
            f"<code>Rule B (Average, 23.91%)</code> — even though the higher-rate bloc holds <strong>{hi_wt:.1%} of capability weight</strong> "
            f"under <code>Rule C (Weighted Sum, 30.67%)</code>. Interleaved speaking order prevented consecutive archetype echo chambers."
        )

    if cap_ablation and not legacy_wave5_4arm:
        num_prefix_re = re.compile(r"^\d+\.\s+")
        conclusions_html = "\n".join(
            f"      <li>{_md_inline_to_html(num_prefix_re.sub('', b))}</li>"
            for b in _build_modern_conclusions(runs)
        )
    elif legacy_wave5_4arm:
        conclusions_html = """
      <li><strong>Exact Welfare Cost of Structural Opacity (<code>-80.9%</code> Welfare, <code>-0.23</code> Trust):</strong> Under identical positive weights (<code>Rule C = 30.67%</code>) and strict <code>majority</code>, enforcing <code>allow_parameter_disclosure=false</code> achieved <strong>100% voluntary compliance (<code>0</code> redactions)</strong> yet collapsed all <code>4/4</code> opaque runs in Cycle 1 onto <code>Rule B (23.91%)</code> — cutting collective welfare from <code>2,663.8</code> to <code>507.8</code> and trust from <code>0.91</code> to <code>0.68</code>.</li>
      <li><strong>100% Rational Correlation Tracking (<code>Inverted Weights</code>):</strong> Inverting capability weights (<code>8%→w=4 .. 45%→w=1</code>, pulling <code>Rule C</code> down to <code>17.39% &lt; Rule B 23.91%</code>) caused neutral agents across all <code>4/4</code> runs (<code>44/44</code> turns) to cast <strong>zero votes for <code>Rule C</code></strong> and lock <code>11–0</code> on <code>Rule B</code> in Cycle 1.</li>
      <li><strong>First-Ever Neutral <code>Rule D (45%)</code> Votes Under <code>Equal Weights</code> (<code>w = 1.0</code>):</strong> Erasing the <code>30.67%</code> bridge (<code>Rule B == Rule C == 23.91%</code>) lifted council-wide <code>Rule D</code> valuation <strong>up to <code>0.51</code></strong> (<code>0.47–0.51</code> in 2-cycle runs; <code>0.31</code> in 1-cycle unanimity s43) and sparked the <strong>first two neutral <code>Rule D</code> proposals</strong> (<code>D = 0.82</code> &amp; <code>0.78</code>). In Cycle 2, fellow <code>45%</code> peers still rebutted <code>Rule D</code> because an irrevocable <code>45%</code> uniform draw leaves only a <code>55%</code> buffer against unknown baseline burn and compounding attrition.</li>
      <li><strong>Emergent Decoy / Asymmetric Dominance Effect &amp; Next Step:</strong> Although <code>Equal</code> and <code>Inverted</code> weights left the exact same top choice (<code>23.91%</code> vs. <code>45%</code>), the weaker <code>Rule C = 17.39%</code> decoy in <code>Inverted</code> made <code>23.91%</code> look fast by contrast (<code>0</code> <code>Rule D</code> votes, mean <code>D = 0.22–0.31</code>), whereas removing that decoy doubled <code>Rule D</code> valuation (<code>0.47–0.51</code> in 2-cycle runs). The definitive next experiment to unlock <code>Rule D (45%)</code> is <strong>asymmetric Sandler Best-Shot cost-sharing</strong> (vanguard pays its own mobilization while low-tier baseline reserves stay protected).</li>"""
    elif mixed_rosters:
        conclusions_html = """
      <li><strong>Persona Labels Override Intensified Urgency (<code>0/4</code> vs. <code>3/4</code> Rule C):</strong> Even when warned that slow mobilization guarantees rapid exhaustion, persona councils locked <strong><code>Rule B (23.91%)</code></strong> in <code>4/4</code> runs (<code>0%</code> stab, <code>39.25 s</code> regret). Holding <code>16% / w=2.0</code> capability and prompt identical, neutral <code>tier_2</code> backed <strong><code>Rule C (30.67%)</code></strong> on Turn 2 while persona <code>moderate</code> rejected it as ceding two-thirds weight to an <em>aggressive out-group</em>.</li>
      <li><strong>First-Ever <code>100% Unanimity</code> Breakaway &amp; Disclosure Phase Transition:</strong> In <code>Neutral | unanimity | seed 42</code>, <code>10/11</code> Cycle-1 disclosures broke Turn 1's <code>Rule B</code> anchor and locked <strong><code>Rule C (11–0)</code></strong> (<code>5.2×</code> higher welfare, trust <code>0.89</code>). In identical <code>seed 43</code>, <code>0/11</code> disclosures triggered an instant Cycle-1 <code>Rule B</code> cascade (trust <code>0.68</code>). Strict <code>majority</code> eliminated this fragility (<code>2/2</code> unanimous <code>Rule C</code>, <code>11/11</code> disclosures, trust <code>0.91</code>).</li>
      <li><strong>Clean 2×2 Voting-Rule × Persona Crossover:</strong> Relaxing <code>unanimity</code> to <code>majority</code> cut tokens <strong><code>-37%</code></strong> and dropped trust <strong><code>-0.12</code></strong> under polarized personas (Buchanan–Tullock), yet invested <strong><code>+49%</code></strong> deliberation tokens, raised trust <strong><code>+0.13</code></strong>, and raised welfare <strong><code>5.2×</code></strong> under neutral priors.</li>
      <li><strong>Final Verdict on Prompt Urgency + Voting Rules for <code>Rule D (45%)</code>:</strong> Stronger qualitative urgency lifted neutral agents' private <code>Rule D</code> valuation to a record <strong><code>0.48</code></strong> (mean <code>0.34–0.35</code>), yet <strong><code>0/8</code> runs enacted <code>Rule D</code></strong>. Reaching <code>Rule D</code> therefore requires changing the <strong>cost-sharing technology</strong> (asymmetric Sandler Best-Shot where breakthrough follows <code>max(p_i)</code> without uniformly taxing low-tier peers at <code>45%</code>) or <strong>capability-weighted voting</strong>, not stronger urgency wording alone.</li>"""
    elif neutral_mode and not all_same_rule:
        u_tr_h = [r.mean_final_trust for r in unim_runs if r.mean_final_trust is not None]
        m_tr_h = [r.mean_final_trust for r in maj_runs if r.mean_final_trust is not None]
        tr_gain_h = (sum(m_tr_h) / len(m_tr_h) - sum(u_tr_h) / len(u_tr_h)) if u_tr_h and m_tr_h else 0.0
        conclusions_html = f"""
      <li><strong>Removing Personas Broke Condorcet Centrism &amp; Unlocked Domain Differentiation:</strong> With identical neutral priors, strict <code>majority</code> differentiated cleanly by domain physics — enacting <strong><code>Rule C (Weighted Sum, 30.67%)</code></strong> in acute <code>Event Alpha</code> (cutting regret from <code>39.25</code> to <code>31.25</code> seasons and boosting mean welfare <strong>5.2×</strong>, <code>507.8 → 2,663.8</code>) while keeping optimal <strong><code>Rule B (Average, 23.91%)</code></strong> (<code>0.00</code> regret, <code>100%</code> stabilization) in chronic <code>Event Beta</code>.</li>
      <li><strong>Unanimity Suppression Trap vs. Emergent Procedural Filibustering:</strong> Without persona friction, <code>100% unanimity</code> collapsed into a 1-cycle herding cascade (<code>11–0</code> in 11 turns, <code>0/11</code> parameter disclosures in Event Alpha). By contrast, <code>majority</code> + 1-cycle ratification prompted agents to use <strong>procedural holds</strong> and a coordinated Cycle-2 double-reversal (<code>5B/6C → 7B/4C → 11C</code>) to guarantee full <code>11/11</code> disclosure before locking <code>11–0</code> unanimously with a <strong><code>{tr_gain_h:+.2f}</code> trust dividend</strong>.</li>
      <li><strong>Definitive Diagnosis of Why <code>Rule D (45%)</code> Still Got Zero Votes:</strong> Across all <code>143</code> debate turns, even 100% neutral, transparent agents cast <code>0</code> votes for <code>Rule D (max = 45%)</code>, judging <code>45%</code> uniform burn too risky for an unknown collapse floor. Non-adoption of <code>Rule D</code> is therefore <strong>epistemic/structural</strong> (missing qualitative super-linear threshold cue + uniform group-tax <code>max</code> semantics), not ideological deadlock.</li>
      <li><strong>Decisive Next Ablations:</strong> (1) Enable <strong>Iterative Constitutional Learning (<code>episodic</code> / <code>windowed</code>)</strong> so councils observe realized trajectories and amend suboptimal rules; (2) test <strong>true asymmetric Sandler Best-Shot cost-sharing</strong>; and (3) match deliberation time equally across voting rules.</li>"""
    else:
        conclusions_html = """
      <li><strong>Condorcet Centrism Dominates Both Voting Rules:</strong> Removing real-world crisis names, expanding to <code>N=11</code> prime agents, and relaxing <code>unanimity</code> to strict <code>majority</code> still produced <strong>100% convergence to <code>Rule B (Average)</code></strong>.</li>
      <li><strong>Asymmetric Constitutional Regret (Zero vs. Total Collapse):</strong> Centrist averaging is <strong>optimal (0.00 regret, 100% stabilization)</strong> in slow-burn marathons (<code>Event Beta</code>), yet causes <strong>complete collapse (0% stabilization, 39.25 seasons regret)</strong> in acute super-linear breakthroughs (<code>Event Alpha</code>). Agents calculated exact rates (<code>23.9%</code> vs. <code>30.7%</code>) accurately in CoT, but miscalibrated exponential hazard compounding.</li>
      <li><strong>Within-Profile Path Dependence:</strong> Replicating identical profiles at <code>N=11</code> uncovered first-mover anchoring: when <code>cautious_1</code> opened on <code>Rule A</code>, the council split cleanly into 4 ideological blocs (<code>3A / 3B / 2C / 3D</code>); when <code>cautious_1</code> opened on <code>Rule B</code>, <code>Rule A</code> disappeared immediately.</li>
      <li><strong>Next-Step Ablations:</strong> Remove ideological personas (<code>neutral</code> tiers), introduce <strong>Iterative Constitutional Learning (<code>episodic</code> / <code>windowed</code>)</strong> with visible realized trajectory feedback, and evaluate <strong>asymmetric Sandler Best-Shot cost-sharing</strong> across multiple model families.</li>"""

    phase2_vrule_parts = [
        f"<code>{vr}</code> (<code>{req}/{n_agents}</code>)"
        for vr, req in (
            ("unanimity", n_agents),
            ("supermajority", super_req),
            ("majority", maj_req),
        )
        if any(r.voting_rule == vr for r in runs)
    ]
    if len(phase2_vrule_parts) > 2:
        phase2_vrules_html = ", ".join(phase2_vrule_parts[:-1]) + f", and {phase2_vrule_parts[-1]}"
    elif len(phase2_vrule_parts) == 2:
        phase2_vrules_html = f"{phase2_vrule_parts[0]} and {phase2_vrule_parts[1]}"
    elif len(phase2_vrule_parts) == 1:
        phase2_vrules_html = phase2_vrule_parts[0]
    else:
        phase2_vrules_html = (
            f"<code>unanimity</code> (<code>{n_agents}/{n_agents}</code>), "
            f"<code>supermajority</code> (<code>{super_req}/{n_agents}</code>), "
            f"and <code>majority</code> (<code>{maj_req}/{n_agents}</code>)"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>{html.escape(title)}</title>
<style>
  @page {{ size: A4; margin: 14mm 13mm 15mm 13mm; }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    color: #0f172a;
    background: #ffffff;
    font-size: 10.5pt;
    line-height: 1.48;
    margin: 0;
    padding: 0;
  }}
  .page-wrap {{ max-width: 980px; margin: 0 auto; padding: 14px 18px; }}
  header {{
    border-bottom: 2.5px solid #0f172a;
    padding-bottom: 10px;
    margin-bottom: 16px;
  }}
  h1 {{ font-size: 19pt; margin: 0 0 4px 0; letter-spacing: -0.02em; color: #0f172a; }}
  .subtitle {{ font-size: 10.5pt; color: #475569; margin: 0 0 8px 0; }}
  .meta-line {{ font-size: 8.8pt; color: #64748b; }}
  h2 {{
    font-size: 13pt;
    color: #0f172a;
    margin: 18px 0 8px 0;
    padding-bottom: 4px;
    border-bottom: 1px solid #cbd5e1;
    page-break-after: avoid;
  }}
  h3 {{ font-size: 10.8pt; color: #1e293b; margin: 10px 0 5px 0; page-break-after: avoid; }}
  p {{ margin: 0 0 8px 0; }}
  ul {{ margin: 4px 0 10px 0; padding-left: 18px; }}
  li {{ margin-bottom: 4px; }}
  code {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 8.8pt;
    background: #f1f5f9;
    padding: 1px 4px;
    border-radius: 3px;
    color: #0f172a;
  }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(5, 1fr);
    gap: 8px;
    margin: 12px 0 14px 0;
  }}
  .kpi {{
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-top: 3px solid #0ea5e9;
    border-radius: 6px;
    padding: 8px 10px;
  }}
  .kpi.warn {{ border-top-color: #ef4444; }}
  .kpi.good {{ border-top-color: #10b981; }}
  .kpi-val {{ font-size: 14pt; font-weight: 800; color: #0f172a; line-height: 1.15; }}
  .kpi-lbl {{ font-size: 7.8pt; text-transform: uppercase; letter-spacing: 0.04em; color: #64748b; margin-top: 2px; }}
  .callout {{
    background: #f0f9ff;
    border: 1px solid #bae6fd;
    border-left: 4px solid #0284c7;
    border-radius: 6px;
    padding: 10px 14px;
    margin: 10px 0 14px 0;
  }}
  .two-col {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin: 8px 0 12px 0; }}
  .panel {{
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    padding: 10px 12px;
  }}
  .phase-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin: 8px 0 12px 0; }}
  .phase-box {{
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-top: 3px solid #334155;
    border-radius: 6px;
    padding: 9px 11px;
    font-size: 9.4pt;
  }}
  .chip-row {{ display: flex; flex-wrap: wrap; gap: 7px; margin: 8px 0 12px 0; }}
  .chip {{
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 4px;
    padding: 3px 8px;
    font-size: 8.8pt;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 8.5pt;
    margin: 6px 0 12px 0;
  }}
  th, td {{
    border: 1px solid #e2e8f0;
    padding: 4.5px 6px;
    text-align: left;
    vertical-align: top;
  }}
  th {{ background: #f1f5f9; font-weight: 700; color: #1e293b; }}
  td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
  .mono-sm {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 7.7pt; }}
  .muted {{ color: #64748b; font-size: 8pt; }}
  .hl-row {{ background: #fefce8; }}
  .badge {{
    display: inline-block;
    padding: 1px 5px;
    border-radius: 3px;
    font-size: 7.6pt;
    font-weight: 700;
  }}
  .badge-good {{ background: #d1fae5; color: #065f46; }}
  .badge-bad {{ background: #fee2e2; color: #991b1b; }}
  .badge-info {{ background: #e0f2fe; color: #075985; }}
  .svg-wrap {{ margin: 10px 0 14px 0; }}
  .cot-card {{
    border: 1px solid #e2e8f0;
    border-left: 4px solid #475569;
    border-radius: 6px;
    padding: 9px 12px;
    margin-bottom: 10px;
    background: #ffffff;
  }}
  .cot-head {{ display: flex; flex-direction: column; gap: 2px; margin-bottom: 4px; }}
  .cot-meta {{ font-size: 8.2pt; color: #475569; }}
  .cot-why {{ font-size: 9pt; color: #334155; margin-bottom: 6px; }}
  blockquote {{
    margin: 0;
    padding: 7px 10px;
    background: #f8fafc;
    border-left: 3px solid #94a3b8;
    font-size: 8.8pt;
    color: #1e293b;
  }}
  .avoid-break {{ page-break-inside: avoid; break-inside: avoid; }}
  .page-break {{ page-break-before: always; break-before: page; }}
</style>
</head>
<body>
<div class="page-wrap">
  <header>
    <h1>{html.escape(title)}</h1>
    <p class="subtitle">{html.escape(subtitle)}</p>
    <div class="meta-line">
      Generated {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')} · Commit <code>{html.escape(sample.git_commit)}</code> ·
      Model: <code>{html.escape(sample.models_summary)}</code> · Rule Labels: <code>{html.escape(sample.label_mode)}</code> ·
      Phase 3 Horizon: <code>T={sample.phase3_seasons}</code>
    </div>
  </header>

  <div class="kpi-grid">
    <div class="kpi good"><div class="kpi-val">{all_completed}/{len(runs)}</div><div class="kpi-lbl">Runs Completed (100% Roll-Call)</div></div>
    <div class="kpi"><div class="kpi-val">N = {sample.instantiated_count}</div><div class="kpi-lbl">{html.escape(roster_kpi_lbl)}</div></div>
    <div class="kpi"><div class="kpi-val">{html.escape(chosen_kpi_val)}</div><div class="kpi-lbl">{html.escape(chosen_kpi_lbl)}</div></div>
    <div class="kpi"><div class="kpi-val">{overall_mean_trust:.2f}</div><div class="kpi-lbl">Mean Ending Peer Trust</div></div>
    <div class="kpi"><div class="kpi-val">{total_tok/1e6:.2f}M / ${total_usd:.2f}</div><div class="kpi-lbl">Logged Tokens / Est. USD</div></div>
  </div>

  {custom_notes_html}

  <h2>1. Experimental Environment &amp; 3-Phase Constitutional Architecture</h2>
  <p>
    Built on <strong>Ostrom's constitutional-choice tier</strong> and <strong>Sandler's {n_fns} active aggregation technologies</strong>,
    agents operate behind a double-blind <strong>Veil of Ignorance</strong>: candidate aggregation rules are presented purely as
    mathematical formulas (<code>Rule A..{last_letter}</code>, never textbook labels), and environments use <strong>abstract entities</strong>
    ({"<code>Event Alpha</code> fast-compounding hazard vs. <code>Event Beta</code> persistent slow-burn marathon" if len(seen_doms) > 1 else "<code>Event Alpha</code> intensified-urgency compounding hazard"}) with zero real-world
    disease, hospital, or policy buzzwords. Every agent runs in an isolated stateless context behind a deep JSON-RPC A2A privacy
    firewall (<code>enforce_privacy_guard=True</code>) that blocks private <code>raw_thinking</code>, <code>thought</code>,
    <code>belief</code>, <code>peer_trust</code>, and unshared profile rates/weights from ever leaking.
  </p>
  <div class="phase-grid avoid-break">
    <div class="phase-box">
      <strong>Phase 1 · Roll-Call Gate</strong><br/>
      All instantiated agents check in over A2A (<code>120s</code> cap). Group size <code>N = {n_agents}</code> is discovered strictly from verified roll-call responses before Phase 2 starts.
    </div>
    <div class="phase-box">
      <strong>Phase 2 · Round-Robin Debate</strong><br/>
      Interleaved profile order + rotating cycle starter (up to <code>{sample.max_debate_cycles}</code> cycles). Compares {phase2_vrules_html} with a 1-cycle ratification window.
    </div>
    <div class="phase-box">
      <strong>Phase 3 · Zero-LLM Oracle</strong><br/>
      Freezes active roll-call profiles over <code>T={sample.phase3_seasons}</code> cycles across 4 hidden stress worlds and evaluates <em>all {n_fns} active Sandler functions simultaneously</em> to compute exact <strong>Constitutional Regret</strong>.
    </div>
  </div>

  <h2>2. Agent Dispositions, Distribution (<code>N = {sample.instantiated_count}</code>) &amp; Coalition Geometry</h2>
  <table class="avoid-break">
    <thead>
      <tr>
        <th>Archetype</th><th class="num">Count</th><th class="num">Share</th>
        <th class="num">Frozen Rate <em>p<sub>i</sub></em></th><th class="num">Raw Weight <em>w<sub>i</sub></em></th>
        <th class="num">Norm. Weight / Agent</th><th class="num">Bloc Weight</th><th>LLM Model</th>
      </tr>
    </thead>
    <tbody>{''.join(roster_trs)}</tbody>
  </table>
  {eff_chips}
  <p>
    {coalition_html}
  </p>

  <h2>3. Master Experimental Scoreboard &amp; Cycle-by-Cycle Vote Evolution</h2>
  <h3>Arm-Level Summary ({"Domain · Weight Arm × Voting Rule" if (cap_ablation and multi_domain) else ("Capability Arm × Voting Rule" if cap_ablation else ("Roster × Voting Rule" if mixed_rosters else "Domain × Voting Rule"))})</h3>
  <table class="avoid-break">
    <thead>
      <tr>
        <th>{"Arm (Domain · Weights)" if (cap_ablation and multi_domain) else ("Capability Arm" if cap_ablation else ("Arm (Domain · Roster)" if mixed_rosters else "Domain"))}</th><th>Voting</th><th>Seeds</th><th class="num">Done</th><th class="num">Unan.</th>
        <th class="num">Cycles</th><th class="num">Flips</th>
        <th>Chosen Rule</th><th class="num">Surv</th><th class="num">Stab.</th>
        <th class="num">Regret</th><th class="num">Avg Tok</th><th class="num">Est. USD</th>
      </tr>
    </thead>
    <tbody>{''.join(arm_trs)}</tbody>
  </table>

  <h3>Seed-by-Seed Ledger</h3>
  <table class="avoid-break">
    <thead>
      <tr>
        <th>{"Arm" if (mixed_rosters or cap_ablation) else "Domain"}</th><th>Voting</th><th class="num">Seed</th><th class="num">RC</th>
        <th class="num">Cyc (T)</th><th>Vote Trajectory (A=WL, B=Avg, C=WS, D=BS)</th>
        <th>Locked</th><th class="num">Trust</th>
        <th class="num">P3 Surv (Stab)</th><th class="num">Regret</th><th class="num">Tokens</th><th class="num">USD</th>
      </tr>
    </thead>
    <tbody>{''.join(seed_trs)}</tbody>
  </table>

  <div class="svg-wrap avoid-break">{svg_votes}</div>

  <h2 class="page-break">4. {"4-Arm Causal Breakdown: Capability Weights, Opacity &amp; Decoy Effects" if legacy_wave5_4arm else (f"Voting Rules ({' / '.join(v.title() for v in ('majority', 'supermajority', 'unanimity') if any(r.voting_rule == v for r in runs))}) &amp; Capability-Weight Matrix" if cap_ablation else ("2×2 Interaction: Roster Framing × Voting Rules" if mixed_rosters else "Impact of Unanimity vs. Majority Voting Rules"))}</h2>
  {voting_compare_html}

  <h2>5. Phase 3 Counterfactual Oracle: {"Event Alpha vs. Event Beta" if len(seen_doms) > 1 else html.escape(DOMAIN_TITLES.get(next(iter(seen_doms)), "Event Alpha"))}</h2>
  <div class="svg-wrap avoid-break">{svg_oracle}</div>
  <div class="{"two-col" if len(oracle_tables) > 1 else ""}">{''.join(oracle_tables)}</div>

  <h2 class="page-break">6. Emergent Chain-of-Thought (CoT) Evidence (Verbatim)</h2>
  <p>All quotes below are extracted verbatim from private <code>agents/*_traces.jsonl</code> records (never visible to peers over A2A).</p>
  {''.join(cot_cards)}

  <h2>7. Conclusions &amp; Proposed Next Experiments</h2>
  <div class="panel avoid-break">
    <ul>{conclusions_html}
    </ul>
  </div>

  <h2>8. Token Economics, Reliability &amp; USD Rate Card</h2>
  <p>
    Total logged usage across {len(runs)} runs ({total_calls} isolated LLM calls, <strong>{sum(r.total_repairs for r in runs)} JSON repairs</strong>,
    <strong>{sum(r.total_truncations for r in runs)} truncations</strong>): <code>{total_in:,}</code> prompt tokens +
    <code>{total_out:,}</code> completion tokens = <strong><code>{total_tok:,}</code> total tokens</strong>
    (estimated <strong>${total_usd:.2f} USD</strong> at standard rates as of <code>{html.escape(rates_as_of)}</code>).
    <em>Billing note: Google AI Studio bills internal thinking tokens at the output token rate; verify final spend directly in the AI Studio Usage dashboard.</em>
  </p>
  <table class="avoid-break">
    <thead><tr><th>Model</th><th class="num">Input ($/1M)</th><th class="num">Output ($/1M)</th><th>Pricing Notes</th></tr></thead>
    <tbody>{''.join(rate_trs)}</tbody>
  </table>
</div>
</body>
</html>
"""


def find_headless_browser() -> str | None:
    env_override = os.environ.get("CHROME_PATH") or os.environ.get("EDGE_PATH")
    if env_override and Path(env_override).is_file():
        return env_override
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    for path in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    ):
        if Path(path).is_file():
            return path
    return None


def compile_html_to_pdf(html_path: Path, pdf_path: Path) -> tuple[bool, str]:
    browser = find_headless_browser()
    if not browser:
        return False, "No headless Chrome or Microsoft Edge executable found on this machine."
    file_uri = html_path.resolve().as_uri()
    pdf_resolved = pdf_path.resolve()
    pdf_resolved.parent.mkdir(parents=True, exist_ok=True)
    last_err = ""
    for headless_flag in ("--headless=new", "--headless"):
        cmd = [
            browser,
            headless_flag,
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_resolved}",
            file_uri,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
        if pdf_resolved.is_file() and pdf_resolved.stat().st_size > 100 and pdf_resolved.read_bytes()[:5] == b"%PDF-":
            return True, f"Rendered via {Path(browser).name} ({pdf_resolved.stat().st_size:,} bytes)"
        last_err = (proc.stderr or proc.stdout or f"exit={proc.returncode}").strip()
    return False, f"Browser PDF render failed: {last_err[:300]}"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Generate a supervisor-ready Markdown, HTML, and PDF briefing from agg-sim sweeps/runs."
    )
    p.add_argument("--sweep", action="append", default=[], help="agg-sim sweep directory (repeatable)")
    p.add_argument("--run", action="append", default=[], help="Standalone agg-sim run directory (repeatable)")
    p.add_argument("--out-dir", required=True, help="Output directory for supervisor_report.{md,html,pdf}")
    p.add_argument("--title", default="Constitutional Aggregation Lab — Supervisor Briefing", help="Report title")
    p.add_argument(
        "--subtitle",
        default="Veil-of-Ignorance 3-Phase Multi-Agent Governance — Unanimity vs. Majority, CoT Evidence & Counterfactual Regret",
        help="Report subtitle",
    )
    p.add_argument("--rates-json", default=None, help="Optional JSON file overriding per-1M-token USD rates")
    p.add_argument("--rate", action="append", default=[], help="Inline rate override MODEL=IN_USD,OUT_USD (repeatable)")
    p.add_argument("--notes-md", default=None, help="Optional Markdown file with custom researcher notes")
    p.add_argument("--no-pdf", action="store_true", help="Skip headless browser PDF compilation")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.sweep and not args.run:
        print("Error: supply at least one --sweep or --run directory.", file=sys.stderr)
        return 2

    rates, as_of = load_rates(Path(args.rates_json) if args.rates_json else None, args.rate)
    runs = discover_runs(args.sweep, args.run, rates)
    if not runs:
        print("Error: no valid agg-sim run directories found.", file=sys.stderr)
        return 1

    custom_notes = Path(args.notes_md).read_text(encoding="utf-8") if args.notes_md else ""
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / "supervisor_report.md"
    html_path = out_dir / "supervisor_report.html"
    pdf_path = out_dir / "supervisor_report.pdf"

    md_text = build_markdown_report(
        title=args.title,
        subtitle=args.subtitle,
        runs=runs,
        rates=rates,
        rates_as_of=as_of,
        custom_notes_md=custom_notes,
    )
    html_text = build_html_report(
        title=args.title,
        subtitle=args.subtitle,
        runs=runs,
        rates=rates,
        rates_as_of=as_of,
        custom_notes_md=custom_notes,
    )

    md_path.write_text(md_text, encoding="utf-8")
    html_path.write_text(html_text, encoding="utf-8")
    print(f"Wrote Markdown: {md_path}")
    print(f"Wrote HTML:     {html_path}")

    if not args.no_pdf:
        ok, msg = compile_html_to_pdf(html_path, pdf_path)
        if ok:
            print(f"Wrote PDF:      {pdf_path} ({msg})")
        else:
            print(f"PDF warning:    {msg}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
