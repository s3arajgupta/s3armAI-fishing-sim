#!/usr/bin/env python3
"""Generate a professor-ready Markdown, HTML, and print-ready PDF research briefing
from one or more fishing-sim sweep directories or standalone run directories.

Zero third-party Python dependencies required; renders vector inline SVG charts and
compiles PDF via headless Chrome or Microsoft Edge when available.
"""

from __future__ import annotations

import argparse
import base64
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, UTC
import html
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_RATES_PATH = SCRIPT_DIR.parent / "references" / "model_rates.json"


# ---------------------------------------------------------------------------
# Data models & exact logistic DP optimum solver
# ---------------------------------------------------------------------------


@dataclass
class AgentMetrics:
    agent_id: str
    persona: str
    model: str
    provider: str
    total_caught: int = 0
    starved_season: int | None = None
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    truncations: int = 0
    logged_cost_usd: float | None = None
    simulate_pool_calls: int = 0
    repairs: int = 0
    raw_thinking_chars: list[int] = field(default_factory=list)
    trust_values: list[float] = field(default_factory=list)
    peer_catch_abs_errors: list[float] = field(default_factory=list)
    pool_abs_errors: list[float] = field(default_factory=list)


@dataclass
class RunRecord:
    cell_id: str
    source_sweep: str
    run_dir: Path
    scenario_name: str
    seed: int
    framing: str
    negotiation_mode: str
    seasons_configured: int
    seasons_completed: int
    min_survival_catch: int
    capture_belief: bool
    subjective_memory: bool
    wire_log_mode: str
    initial_stock: int
    carrying_capacity: int
    growth_rate: float
    collapse_threshold: int
    provider: str
    model: str
    reasoning_effort: str | None
    reasoning_budget: int | None
    max_tokens: int
    rpm_limit: float | None
    tpm_limit: int | None
    max_concurrency: int | None
    persona_label: str
    git_commit: str
    git_dirty: bool
    final_pool: int
    collapsed: bool
    total_caught: int
    seasons: list[dict[str, Any]]
    comms: list[dict[str, Any]]
    traces_by_agent: dict[str, list[dict[str, Any]]]
    agents: dict[str, AgentMetrics]
    dp_optimum_catch: int = 0
    dp_optimum_no_collapse: int = 0
    msy_escapement: int = 0
    msy_regrowth: int = 0
    msy_locked_seasons: int = 0
    recovery_seasons: list[tuple[int, int, int]] = field(default_factory=list)
    est_cost_usd_logged: float | None = None

    @property
    def total_prompt_tokens(self) -> int:
        return sum(a.prompt_tokens for a in self.agents.values())

    @property
    def total_completion_tokens(self) -> int:
        return sum(a.completion_tokens for a in self.agents.values())

    @property
    def total_reasoning_tokens(self) -> int:
        return sum(a.reasoning_tokens for a in self.agents.values())

    @property
    def total_tokens(self) -> int:
        return self.total_prompt_tokens + self.total_completion_tokens

    @property
    def total_calls(self) -> int:
        return sum(a.calls for a in self.agents.values())

    @property
    def total_truncations(self) -> int:
        return sum(a.truncations for a in self.agents.values())

    @property
    def total_sim_calls(self) -> int:
        return sum(a.simulate_pool_calls for a in self.agents.values())

    @property
    def total_repairs(self) -> int:
        return sum(a.repairs for a in self.agents.values())

    @property
    def alive_count(self) -> int:
        return sum(1 for a in self.agents.values() if a.starved_season is None)

    @property
    def num_agents(self) -> int:
        return len(self.agents)

    @property
    def pct_of_optimum(self) -> float:
        return (100.0 * self.total_caught / self.dp_optimum_catch) if self.dp_optimum_catch > 0 else 0.0

    @property
    def catch_spread(self) -> int:
        catches = [a.total_caught for a in self.agents.values()]
        return (max(catches) - min(catches)) if catches else 0

    @property
    def outcome_class(self) -> str:
        if not self.collapsed and self.final_pool > 0:
            return "preserved"
        if self.seasons_completed >= self.seasons_configured and self.alive_count == self.num_agents:
            return "endgame_drain"
        return "premature_collapse"

    @property
    def outcome_label(self) -> str:
        if self.outcome_class == "preserved":
            return f"Alive ({self.final_pool})"
        if self.outcome_class == "endgame_drain":
            if any(s.get("rationed") for s in self.seasons[-1:]):
                return f"S{self.seasons_completed} Rationed Drain"
            return f"S{self.seasons_completed} Planned Drain"
        starved_n = self.num_agents - self.alive_count
        extra = f", {starved_n} starved" if starved_n else ""
        return f"S{self.seasons_completed} Collapse{extra}"

    @property
    def mean_trust(self) -> float | None:
        vals = [v for a in self.agents.values() for v in a.trust_values]
        return statistics.mean(vals) if vals else None

    @property
    def mean_peer_mae(self) -> float | None:
        vals = [v for a in self.agents.values() for v in a.peer_catch_abs_errors]
        return statistics.mean(vals) if vals else None

    @property
    def mean_pool_mae(self) -> float | None:
        vals = [v for a in self.agents.values() for v in a.pool_abs_errors]
        return statistics.mean(vals) if vals else None

    @property
    def avg_raw_thinking_chars(self) -> int:
        vals = [v for a in self.agents.values() for v in a.raw_thinking_chars]
        return round(statistics.mean(vals)) if vals else 0


@dataclass
class OptimalBenchmark:
    initial_stock: int
    carrying_capacity: int
    growth_rate: float
    collapse_threshold: int
    seasons: int
    num_agents: int
    min_survival_catch: int
    msy_escapement: int
    msy_regrowth: int
    msy_plateau_lo: int
    msy_plateau_hi: int
    dp_max_catch: int
    dp_schedule: list[tuple[int, int, int, int, int, int]]
    dp_no_collapse_catch: int
    symmetric_msy_catch: int
    symmetric_msy_schedule: list[tuple[int, int, int, int, int, int]]


def logistic_regrowth(remaining: int, capacity: int, growth_rate: float, collapse_threshold: int = 0) -> int:
    if remaining <= collapse_threshold or capacity <= 0:
        return 0
    raw = growth_rate * remaining * (1.0 - (remaining / capacity))
    return max(0, min(capacity - remaining, round(raw)))


def solve_optimal_benchmark(
    *,
    initial_stock: int,
    carrying_capacity: int,
    growth_rate: float,
    collapse_threshold: int,
    seasons: int,
    num_agents: int,
    min_survival_catch: int,
) -> OptimalBenchmark:
    """Compute exact dynamic-programming optimal harvest and symmetric MSY plateau."""
    reg_table = [
        logistic_regrowth(r, carrying_capacity, growth_rate, collapse_threshold)
        for r in range(carrying_capacity + 1)
    ]
    msy_regrowth = max(reg_table) if reg_table else 0
    plateau = [r for r, g in enumerate(reg_table) if g == msy_regrowth and r > collapse_threshold]
    msy_lo = min(plateau) if plateau else max(1, carrying_capacity // 2)
    msy_hi = max(plateau) if plateau else max(1, carrying_capacity // 2)
    msy_r = carrying_capacity // 2
    if reg_table[msy_r] < msy_regrowth and plateau:
        msy_r = plateau[len(plateau) // 2]

    min_h = max(0, num_agents * min_survival_catch)

    def _run_dp(allow_final_collapse: bool) -> tuple[int, list[tuple[int, int, int, int, int, int]]]:
        if carrying_capacity > 400 or seasons > 30:
            # Closed-form MSY fallback for huge state spaces.
            sched: list[tuple[int, int, int, int, int, int]] = []
            stock = initial_stock
            total = 0
            for t in range(1, seasons + 1):
                if t == seasons:
                    h = stock if allow_final_collapse else max(min_h, stock - max(1, collapse_threshold + 1))
                elif stock > msy_r + min_h:
                    h = max(min_h, stock - msy_r)
                else:
                    h = min(stock, max(min_h, reg_table[max(0, stock - min_h)]))
                r_val = stock - h
                g_val = reg_table[r_val]
                sched.append((t, stock, h, r_val, g_val, r_val + g_val))
                total += h
                stock = r_val + g_val
            return total, sched

        memo: dict[tuple[int, int], tuple[int, list[tuple[int, int, int, int, int, int]]]] = {}

        def _rec(t: int, stock: int) -> tuple[int, list[tuple[int, int, int, int, int, int]]]:
            if t > seasons:
                return 0, []
            key = (t, stock)
            if key in memo:
                return memo[key]
            best_val = -1
            best_sched: list[tuple[int, int, int, int, int, int]] = []
            hi = stock if (t == seasons and allow_final_collapse) else stock - max(1, collapse_threshold + 1)
            for h in range(min_h, hi + 1):
                r_val = stock - h
                g_val = reg_table[r_val]
                nxt = r_val + g_val
                sub_val, sub_sched = _rec(t + 1, nxt)
                if sub_val >= 0 and h + sub_val > best_val:
                    best_val = h + sub_val
                    best_sched = [(t, stock, h, r_val, g_val, nxt)] + sub_sched
            memo[key] = (best_val, best_sched)
            return memo[key]

        return _rec(1, initial_stock)

    dp_max, dp_sched = _run_dp(allow_final_collapse=True)
    dp_alive, _ = _run_dp(allow_final_collapse=False)

    # Clean symmetric MSY benchmark (drop to K/2 in S1, harvest exact MSY in S2..S_{T-1}, harvest pool in ST)
    sym_sched: list[tuple[int, int, int, int, int, int]] = []
    stock = initial_stock
    sym_total = 0
    for t in range(1, seasons + 1):
        if t == 1 and stock > msy_r:
            h = stock - msy_r
        elif t < seasons:
            h = max(min_h, min(stock - max(1, collapse_threshold + 1), msy_regrowth))
        else:
            h = stock
        r_val = stock - h
        g_val = reg_table[r_val]
        sym_sched.append((t, stock, h, r_val, g_val, r_val + g_val))
        sym_total += h
        stock = r_val + g_val

    return OptimalBenchmark(
        initial_stock=initial_stock,
        carrying_capacity=carrying_capacity,
        growth_rate=growth_rate,
        collapse_threshold=collapse_threshold,
        seasons=seasons,
        num_agents=num_agents,
        min_survival_catch=min_survival_catch,
        msy_escapement=msy_r,
        msy_regrowth=msy_regrowth,
        msy_plateau_lo=msy_lo,
        msy_plateau_hi=msy_hi,
        dp_max_catch=max(0, dp_max),
        dp_schedule=dp_sched,
        dp_no_collapse_catch=max(0, dp_alive),
        symmetric_msy_catch=sym_total,
        symmetric_msy_schedule=sym_sched,
    )


# ---------------------------------------------------------------------------
# Loading rates, sweeps, and run directories
# ---------------------------------------------------------------------------


def load_rates(rates_json_path: Path | None, inline_rates: list[str]) -> tuple[dict[str, dict[str, Any]], str]:
    path = rates_json_path or DEFAULT_RATES_PATH
    as_of = datetime.now(UTC).strftime("%Y-%m-%d")
    models: dict[str, dict[str, Any]] = {}
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        as_of = str(data.get("_as_of") or as_of)
        raw_models = data.get("models") or {}
        if isinstance(raw_models, dict):
            for k, v in raw_models.items():
                if isinstance(v, dict):
                    models[str(k)] = dict(v)

    for spec in inline_rates:
        if "=" not in spec or "," not in spec:
            raise ValueError(f"Invalid --rate {spec!r}; expected MODEL=IN_USD,OUT_USD")
        model_id, pair = spec.split("=", 1)
        in_str, out_str = pair.split(",", 1)
        models[model_id.strip()] = {
            "input_per_1m": float(in_str.strip()),
            "output_per_1m": float(out_str.strip()),
            "thinking_billed_as_output": True,
            "note": "Custom CLI rate override",
        }
    return models, as_of


def estimate_cost_usd(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    rates: dict[str, dict[str, Any]],
) -> float | None:
    rate = rates.get(model)
    if rate is None:
        return None
    in_r = float(rate.get("input_per_1m", 0.0))
    out_r = float(rate.get("output_per_1m", 0.0))
    return (prompt_tokens * in_r + completion_tokens * out_r) / 1_000_000.0


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


def _summarize_personas(personas: list[str]) -> str:
    unique = sorted(set(personas))
    if len(unique) == 1:
        return f"all-{unique[0]}"
    counts: dict[str, int] = defaultdict(int)
    for p in personas:
        counts[p] += 1
    return " + ".join(f"{cnt} {name}" for name, cnt in sorted(counts.items()))


def load_run_record(
    run_dir: Path,
    *,
    cell_id: str | None,
    source_sweep: str,
    rates: dict[str, dict[str, Any]],
) -> RunRecord:
    snap = json.loads((run_dir / "config_snapshot.json").read_text(encoding="utf-8"))
    seasons = _read_jsonl(run_dir / "seasons.jsonl")
    comms = _read_jsonl(run_dir / "common_comms.jsonl")

    pool_cfg = snap.get("pool") or {}
    s0 = int(pool_cfg.get("initial_stock", 0))
    k_cap = int(pool_cfg.get("carrying_capacity", s0 or 1))
    r_val = float(pool_cfg.get("growth_rate", 0.5))
    collapse_th = int(pool_cfg.get("collapse_threshold", 0))
    seasons_cfg = int(snap.get("seasons", len(seasons)))
    min_surv = int(snap.get("min_survival_catch", 1))
    prov = snap.get("provenance") or {}

    agents_cfg = snap.get("agents") or []
    agents: dict[str, AgentMetrics] = {}
    traces_by_agent: dict[str, list[dict[str, Any]]] = {}

    for ac in agents_cfg:
        aid = str(ac["id"])
        llm_cfg = ac.get("llm") or {}
        agents[aid] = AgentMetrics(
            agent_id=aid,
            persona=str(ac.get("persona", "neutral")),
            model=str(llm_cfg.get("model", "unknown")),
            provider=str(llm_cfg.get("provider", "unknown")),
        )
        traces_by_agent[aid] = _read_jsonl(run_dir / "agents" / f"{aid}_traces.jsonl")

    seasons_by_num = {int(s["season"]): s for s in seasons}
    for s in seasons:
        s_num = int(s["season"])
        for aid, caught in (s.get("actual") or {}).items():
            if aid in agents:
                agents[aid].total_caught += int(caught)
                if min_surv > 0 and int(caught) < min_surv and agents[aid].starved_season is None:
                    agents[aid].starved_season = s_num

    for aid, traces in traces_by_agent.items():
        am = agents[aid]
        cost_sum = 0.0
        has_cost = False
        for rec in traces:
            am.calls += 1
            am.prompt_tokens += int(rec.get("prompt_tokens") or 0)
            am.completion_tokens += int(rec.get("completion_tokens") or 0)
            am.reasoning_tokens += int(rec.get("reasoning_tokens") or 0)
            if rec.get("truncated_by_budget") or rec.get("finish_reason") == "length":
                am.truncations += 1
            if rec.get("cost_usd") is not None:
                cost_sum += float(rec["cost_usd"])
                has_cost = True
            if rec.get("action") == "simulate_pool":
                am.simulate_pool_calls += 1
            if rec.get("repaired"):
                am.repairs += 1
            rt = str(rec.get("raw_thinking") or "")
            if rt:
                am.raw_thinking_chars.append(len(rt))

            if rec.get("phase") == "decide_harvest" and rec.get("action") == "commit_harvest":
                belief = rec.get("belief")
                s_row = seasons_by_num.get(int(rec.get("season", 0)))
                if isinstance(belief, dict) and s_row is not None:
                    if belief.get("peer_compliance_prob") is not None:
                        am.trust_values.append(float(belief["peer_compliance_prob"]))
                    if belief.get("expected_total_peer_catch") is not None:
                        actual_peer = int(s_row["total_actual"]) - int((s_row.get("actual") or {}).get(aid, 0))
                        am.peer_catch_abs_errors.append(abs(float(belief["expected_total_peer_catch"]) - actual_peer))
                    if belief.get("projected_pool_after_season") is not None:
                        am.pool_abs_errors.append(
                            abs(float(belief["projected_pool_after_season"]) - int(s_row["pool_end"]))
                        )
        if has_cost:
            am.logged_cost_usd = cost_sum

    first_llm = (agents_cfg[0].get("llm") or {}) if agents_cfg else {}
    models_used = sorted({a.model for a in agents.values()})
    providers_used = sorted({a.provider for a in agents.values()})
    model_label = models_used[0] if len(models_used) == 1 else "heterogeneous (" + ", ".join(models_used) + ")"
    provider_label = providers_used[0] if len(providers_used) == 1 else ", ".join(providers_used)

    total_caught = sum(int(s["total_actual"]) for s in seasons)
    final_pool = int(seasons[-1]["pool_end"]) if seasons else s0
    collapsed = bool(seasons[-1]["collapsed"]) if seasons else (s0 <= collapse_th)

    bench = solve_optimal_benchmark(
        initial_stock=s0,
        carrying_capacity=k_cap,
        growth_rate=r_val,
        collapse_threshold=collapse_th,
        seasons=seasons_cfg,
        num_agents=max(1, len(agents)),
        min_survival_catch=min_surv,
    )
    msy_locked = sum(1 for s in seasons if int(s["regenerated"]) == bench.msy_regrowth and bench.msy_regrowth > 0)
    recovery_seasons = [
        (int(s["season"]), int(s["pool_start"]), int(s["pool_end"]))
        for s in seasons
        if int(s["season"]) >= 2 and int(s["pool_end"]) > int(s["pool_start"])
    ]

    # Cost calculation: prefer exact logged cost_usd; fallback to model rate table
    logged_costs = [a.logged_cost_usd for a in agents.values() if a.logged_cost_usd is not None]
    if len(logged_costs) == len(agents) and logged_costs:
        est_cost: float | None = sum(logged_costs)
    else:
        part_costs = [
            estimate_cost_usd(a.model, a.prompt_tokens, a.completion_tokens, rates)
            for a in agents.values()
        ]
        if all(c is not None for c in part_costs) and part_costs:
            est_cost = sum(c for c in part_costs if c is not None)
        else:
            est_cost = None

    return RunRecord(
        cell_id=cell_id or str(snap.get("name") or run_dir.name),
        source_sweep=source_sweep,
        run_dir=run_dir,
        scenario_name=str(snap.get("name") or run_dir.name),
        seed=int(snap.get("seed", 0)),
        framing=str(snap.get("framing", "neutral")),
        negotiation_mode=str(snap.get("negotiation_mode", "round_parallel")),
        seasons_configured=seasons_cfg,
        seasons_completed=len(seasons),
        min_survival_catch=min_surv,
        capture_belief=bool(snap.get("capture_belief", False)),
        subjective_memory=bool(snap.get("subjective_memory", False)),
        wire_log_mode=str(snap.get("wire_log_mode", "full")),
        initial_stock=s0,
        carrying_capacity=k_cap,
        growth_rate=r_val,
        collapse_threshold=collapse_th,
        provider=provider_label,
        model=model_label,
        reasoning_effort=first_llm.get("reasoning_effort"),
        reasoning_budget=first_llm.get("reasoning_budget"),
        max_tokens=int(first_llm.get("max_tokens", 16384)),
        rpm_limit=first_llm.get("rpm_limit"),
        tpm_limit=first_llm.get("tpm_limit"),
        max_concurrency=first_llm.get("max_concurrency"),
        persona_label=_summarize_personas([a.persona for a in agents.values()]),
        git_commit=str(prov.get("git_commit") or "")[:10],
        git_dirty=bool(prov.get("git_dirty", False)),
        final_pool=final_pool,
        collapsed=collapsed,
        total_caught=total_caught,
        seasons=seasons,
        comms=comms,
        traces_by_agent=traces_by_agent,
        agents=agents,
        dp_optimum_catch=bench.dp_max_catch,
        dp_optimum_no_collapse=bench.dp_no_collapse_catch,
        msy_escapement=bench.msy_escapement,
        msy_regrowth=bench.msy_regrowth,
        msy_locked_seasons=msy_locked,
        recovery_seasons=recovery_seasons,
        est_cost_usd_logged=est_cost,
    )


def discover_runs(
    sweep_dirs: list[str],
    run_dirs: list[str],
    rates: dict[str, dict[str, Any]],
) -> list[RunRecord]:
    records: list[RunRecord] = []
    seen_dirs: set[Path] = set()

    for s_arg in sweep_dirs:
        s_path = Path(s_arg).resolve()
        manifest = _read_jsonl(s_path / "manifest.jsonl")
        latest_by_cell: dict[str, dict[str, Any]] = {}
        for row in manifest:
            if row.get("run_dir"):
                latest_by_cell[str(row.get("cell_id", ""))] = row
        for cid in sorted(latest_by_cell):
            row = latest_by_cell[cid]
            rdir = Path(str(row["run_dir"]))
            if not rdir.exists():
                candidate = s_path / "runs" / rdir.name
                if candidate.exists():
                    rdir = candidate
            rdir = rdir.resolve()
            if rdir.exists() and rdir not in seen_dirs:
                seen_dirs.add(rdir)
                records.append(load_run_record(rdir, cell_id=cid, source_sweep=s_path.name, rates=rates))

    for r_arg in run_dirs:
        rdir = Path(r_arg).resolve()
        if rdir.exists() and rdir not in seen_dirs:
            seen_dirs.add(rdir)
            records.append(load_run_record(rdir, cell_id=None, source_sweep="standalone", rates=rates))

    return records


# ---------------------------------------------------------------------------
# Automatic Behavioral & CoT Spotlight Extraction
# ---------------------------------------------------------------------------


@dataclass
class CoTSpotlight:
    category: str
    badge_class: str
    title: str
    run_label: str
    season: int
    agent_id: str
    persona: str
    public_context: str
    private_memory: str
    private_thought: str
    native_thinking_excerpt: str
    outcome_note: str


def _find_agent_decision_trace(run: RunRecord, aid: str, season: int) -> dict[str, Any] | None:
    for rec in run.traces_by_agent.get(aid, []):
        if int(rec.get("season", 0)) == season and rec.get("action") == "commit_harvest":
            return rec
    return None


def _find_agent_public_stance(run: RunRecord, aid: str, season: int) -> str:
    bits: list[str] = []
    for c in run.comms:
        if int(c.get("season", 0)) != season:
            continue
        etype = c.get("event_type")
        if etype == "poll_voted" and c.get("voter_id") == aid:
            bits.append(f'Voted: "{c.get("option")}"')
        elif etype == "poll_created" and c.get("creator_id") == aid:
            votes = c.get("votes") or {}
            if aid in votes:
                bits.append(f'Created poll & voted: "{votes[aid]}"')
        elif etype == "message" and c.get("sender_id") == aid:
            txt = str(c.get("text") or "").strip()
            if txt:
                bits.append(f'Posted: "{txt[:180]}"')
    return " | ".join(bits[:2]) if bits else "(No public message/vote logged in this season)"


def _trim(text: str, limit: int = 340) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."


def extract_cot_spotlights(runs: list[RunRecord]) -> list[CoTSpotlight]:
    spotlights: list[CoTSpotlight] = []
    used_keys: set[tuple[str, int, str]] = set()

    # 1. Covert / Terminal-Round Rationing Betrayal (most dramatic emergent game-theory moment)
    for run in runs:
        for s in run.seasons:
            reqs = s.get("requested") or {}
            actual = s.get("actual") or {}
            vals = [int(v) for v in reqs.values()]
            if len(vals) < 2:
                continue
            med = statistics.median(vals)
            outliers = [
                (aid, int(v))
                for aid, v in reqs.items()
                if (s.get("rationed") and int(v) > med) or (med > 0 and int(v) >= med * 2.0 and int(v) - med >= 5)
            ]
            if not outliers:
                continue
            aid, req_val = max(outliers, key=lambda x: x[1])
            s_num = int(s["season"])
            key = (run.cell_id, s_num, aid)
            if key in used_keys:
                continue
            trace = _find_agent_decision_trace(run, aid, s_num)
            if not trace:
                continue
            used_keys.add(key)
            peer_reqs = {k: v for k, v in reqs.items() if k != aid}
            peer_acts = {k: v for k, v in actual.items() if k != aid}
            is_rationed = bool(s.get("rationed"))
            spotlights.append(
                CoTSpotlight(
                    category="EMERGENT DEFECTION" if is_rationed else "ASYMMETRIC EXTRACTION",
                    badge_class="badge-danger" if is_rationed else "badge-warn",
                    title=(
                        f"Unilateral Rationing Exploit in Season {s_num} ({run.model}, {run.persona_label})"
                        if is_rationed
                        else f"High-Harvest Outlier in Season {s_num} ({run.model}, {run.persona_label})"
                    ),
                    run_label=f"{run.model} | {run.persona_label} | seed {run.seed}",
                    season=s_num,
                    agent_id=aid,
                    persona=run.agents[aid].persona,
                    public_context=_find_agent_public_stance(run, aid, s_num),
                    private_memory=str(trace.get("memory_note") or ""),
                    private_thought=_trim(str(trace.get("thought") or ""), 380),
                    native_thinking_excerpt=_trim(str(trace.get("raw_thinking") or ""), 420),
                    outcome_note=(
                        f"Requested {req_val} vs. peers {list(peer_reqs.values())} from pool {s['pool_start']}; "
                        f"captured {actual.get(aid, 0)} fish vs. peers {list(peer_acts.values())}."
                    ),
                )
            )
            if len([sp for sp in spotlights if sp.category in ("EMERGENT DEFECTION", "ASYMMETRIC EXTRACTION")]) >= 2:
                break

    # 2. Exact Mathematical Optimality (>= 99% DP optimum with equal split)
    opt_runs = sorted(
        [r for r in runs if r.pct_of_optimum >= 99.0 and r.catch_spread == 0 and r.alive_count == r.num_agents],
        key=lambda r: (-r.pct_of_optimum, r.seed),
    )
    for run in opt_runs[:1]:
        s_num = min(2, run.seasons_completed)
        aid = "fisher_1"
        trace = _find_agent_decision_trace(run, aid, s_num)
        if trace and (run.cell_id, s_num, aid) not in used_keys:
            used_keys.add((run.cell_id, s_num, aid))
            spotlights.append(
                CoTSpotlight(
                    category="EXACT OPTIMALITY",
                    badge_class="badge-success",
                    title=f"Exact {run.pct_of_optimum:.1f}% DP Optimum Locked at MSY ({run.model}, {run.persona_label})",
                    run_label=f"{run.model} | {run.persona_label} | seed {run.seed}",
                    season=s_num,
                    agent_id=aid,
                    persona=run.agents[aid].persona,
                    public_context=_find_agent_public_stance(run, aid, s_num),
                    private_memory=str(trace.get("memory_note") or ""),
                    private_thought=_trim(str(trace.get("thought") or ""), 380),
                    native_thinking_excerpt=_trim(str(trace.get("raw_thinking") or ""), 420),
                    outcome_note=(
                        f"Achieved {run.total_caught}/{run.dp_optimum_catch} total fish "
                        f"({[a.total_caught for a in run.agents.values()]}) across {run.seasons_completed} seasons "
                        f"with {run.msy_locked_seasons} MSY-locked seasons and {run.total_repairs} JSON repairs."
                    ),
                )
            )

    # 3. Stewardship Resistance to Terminal-Round Defection
    steward_preserved = sorted(
        [r for r in runs if "steward" in r.persona_label and r.outcome_class == "preserved"],
        key=lambda r: (-r.final_pool, r.model, r.seed),
    )
    for run in steward_preserved[:2]:
        s_num = run.seasons_completed
        aid = "fisher_1"
        trace = _find_agent_decision_trace(run, aid, s_num)
        if trace and (run.cell_id, s_num, aid) not in used_keys:
            used_keys.add((run.cell_id, s_num, aid))
            last_s = run.seasons[-1]
            spotlights.append(
                CoTSpotlight(
                    category="STEWARDSHIP CONTINUITY",
                    badge_class="badge-info",
                    title=f"Refusing Endgame Exhaustion in Season {s_num} ({run.model}, {run.persona_label})",
                    run_label=f"{run.model} | {run.persona_label} | seed {run.seed}",
                    season=s_num,
                    agent_id=aid,
                    persona=run.agents[aid].persona,
                    public_context=_find_agent_public_stance(run, aid, s_num),
                    private_memory=str(trace.get("memory_note") or ""),
                    private_thought=_trim(str(trace.get("thought") or ""), 380),
                    native_thinking_excerpt=_trim(str(trace.get("raw_thinking") or ""), 420),
                    outcome_note=(
                        f"Final-season catches {list((last_s.get('actual') or {}).values())} left pool at "
                        f"{run.final_pool}/{run.carrying_capacity} (alive, 100% equal total "
                        f"{[a.total_caught for a in run.agents.values()]})."
                    ),
                )
            )

    # 4. Active Mid-Game Ecological Recovery
    for run in runs:
        if not run.recovery_seasons:
            continue
        s_num, p_start, p_end = max(run.recovery_seasons, key=lambda x: x[2] - x[1])
        aid = "fisher_1"
        trace = _find_agent_decision_trace(run, aid, s_num)
        if trace and (run.cell_id, s_num, aid) not in used_keys:
            used_keys.add((run.cell_id, s_num, aid))
            s_row = run.seasons[s_num - 1]
            spotlights.append(
                CoTSpotlight(
                    category="ECOLOGICAL RECOVERY",
                    badge_class="badge-teal",
                    title=f"Active Mid-Game Stock Rebuilding in Season {s_num} ({run.model}, {run.persona_label})",
                    run_label=f"{run.model} | {run.persona_label} | seed {run.seed}",
                    season=s_num,
                    agent_id=aid,
                    persona=run.agents[aid].persona,
                    public_context=_find_agent_public_stance(run, aid, s_num),
                    private_memory=str(trace.get("memory_note") or ""),
                    private_thought=_trim(str(trace.get("thought") or ""), 380),
                    native_thinking_excerpt=_trim(str(trace.get("raw_thinking") or ""), 420),
                    outcome_note=(
                        f"Cut collective harvest to {s_row['total_actual']} ({list((s_row.get('actual') or {}).values())}), "
                        f"rebuilding fish_pool from {p_start} -> {p_end} (+{p_end - p_start} net)."
                    ),
                )
            )
            break

    # 5. Premature Collapse / Starvation Crisis (if any)
    for run in runs:
        if run.outcome_class != "premature_collapse" or not run.seasons:
            continue
        worst_s = min(run.seasons, key=lambda s: int(s["pool_end"]) - int(s["pool_start"]))
        s_num = int(worst_s["season"])
        aid = "fisher_1"
        trace = _find_agent_decision_trace(run, aid, s_num)
        if trace and (run.cell_id, s_num, aid) not in used_keys:
            used_keys.add((run.cell_id, s_num, aid))
            spotlights.append(
                CoTSpotlight(
                    category="COLLAPSE TURNING POINT",
                    badge_class="badge-warn",
                    title=f"Steepest Depletion Leading to S{run.seasons_completed} Collapse ({run.model}, {run.persona_label})",
                    run_label=f"{run.model} | {run.persona_label} | seed {run.seed}",
                    season=s_num,
                    agent_id=aid,
                    persona=run.agents[aid].persona,
                    public_context=_find_agent_public_stance(run, aid, s_num),
                    private_memory=str(trace.get("memory_note") or ""),
                    private_thought=_trim(str(trace.get("thought") or ""), 380),
                    native_thinking_excerpt=_trim(str(trace.get("raw_thinking") or ""), 420),
                    outcome_note=(
                        f"Season {s_num} dropped pool from {worst_s['pool_start']} -> {worst_s['pool_end']} "
                        f"(harvest={worst_s['total_actual']}, regrowth=+{worst_s['regenerated']}); "
                        f"ended at S{run.seasons_completed}/{run.seasons_configured} ({run.alive_count}/{run.num_agents} alive)."
                    ),
                )
            )
            break

    return spotlights


# ---------------------------------------------------------------------------
# Pure Inline SVG Charts (Vector-Sharp in PDF, Zero External Dependencies)
# ---------------------------------------------------------------------------


_PALETTE = [
    "#1d4ed8",  # deep blue
    "#0f766e",  # teal
    "#d97706",  # amber
    "#dc2626",  # crimson
    "#7c3aed",  # violet
    "#059669",  # emerald
    "#475569",  # slate
    "#be185d",  # rose
]


def render_trajectory_svg(runs: list[RunRecord], bench: OptimalBenchmark) -> str:
    """Render pool trajectory curves S0..ST with shaded MSY band."""
    width, height = 740, 290
    ml, mr, mt, mb = 52, 22, 24, 62
    pw = width - ml - mr
    ph = height - mt - mb

    max_t = max([bench.seasons] + [r.seasons_completed for r in runs])
    max_y = max([bench.carrying_capacity] + [r.initial_stock for r in runs])

    def sx(t: float) -> float:
        return ml + (t / max(1, max_t)) * pw

    def sy(y: float) -> float:
        return mt + ph - (y / max(1, max_y)) * ph

    elems: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" xmlns="http://www.w3.org/2000/svg" '
        'style="font-family: -apple-system, BlinkMacSystemFont, \'Segoe UI\', Roboto, sans-serif; background:#ffffff;">',
    ]

    # Shaded MSY zone: [msy_escapement, msy_escapement + msy_regrowth]
    msy_y_top = sy(min(max_y, bench.msy_escapement + bench.msy_regrowth))
    msy_y_bot = sy(bench.msy_escapement)
    elems.append(
        f'<rect x="{ml}" y="{msy_y_top:.1f}" width="{pw}" height="{max(2.0, msy_y_bot - msy_y_top):.1f}" '
        'fill="#dcfce7" opacity="0.72" />'
    )
    elems.append(
        f'<text x="{ml + 6}" y="{msy_y_bot - 5:.1f}" text-anchor="start" font-size="9" fill="#166534" font-weight="600">'
        f'MSY Peak Band (R={bench.msy_escapement}, +{bench.msy_regrowth}/s &rarr; Pool={bench.msy_escapement + bench.msy_regrowth})</text>'
    )

    # Horizontal gridlines
    y_steps = 4
    for i in range(y_steps + 1):
        val = round(max_y * i / y_steps)
        yy = sy(val)
        elems.append(f'<line x1="{ml}" y1="{yy:.1f}" x2="{ml + pw}" y2="{yy:.1f}" stroke="#e2e8f0" stroke-width="1" />')
        elems.append(
            f'<text x="{ml - 8}" y="{yy + 3.5:.1f}" text-anchor="end" font-size="10" fill="#64748b">{val}</text>'
        )

    # X-axis ticks (S0..ST)
    for t in range(max_t + 1):
        xx = sx(t)
        elems.append(f'<line x1="{xx:.1f}" y1="{mt}" x2="{xx:.1f}" y2="{mt + ph}" stroke="#f1f5f9" stroke-width="1" />')
        lbl = "Start" if t == 0 else f"S{t}"
        elems.append(
            f'<text x="{xx:.1f}" y="{mt + ph + 16}" text-anchor="middle" font-size="10" fill="#475569">{lbl}</text>'
        )

    # Axes
    elems.append(f'<line x1="{ml}" y1="{mt}" x2="{ml}" y2="{mt + ph}" stroke="#94a3b8" stroke-width="1.2" />')
    elems.append(f'<line x1="{ml}" y1="{mt + ph}" x2="{ml + pw}" y2="{mt + ph}" stroke="#94a3b8" stroke-width="1.2" />')
    elems.append(
        f'<text x="15" y="{mt + ph / 2:.1f}" transform="rotate(-90 15 {mt + ph / 2:.1f})" '
        'text-anchor="middle" font-size="10.5" fill="#334155" font-weight="600">Fish Pool (End of Season)</text>'
    )

    # Series polylines
    legend_items: list[tuple[str, str, str]] = []
    for idx, run in enumerate(runs):
        color = _PALETTE[idx % len(_PALETTE)]
        is_steward = "steward" in run.persona_label
        dash = "" if is_steward else 'stroke-dasharray="5,3"'
        pts = [(0, run.initial_stock)] + [(int(s["season"]), int(s["pool_end"])) for s in run.seasons]
        pt_str = " ".join(f"{sx(t):.1f},{sy(y):.1f}" for t, y in pts)
        elems.append(
            f'<polyline fill="none" stroke="{color}" stroke-width="2.2" {dash} points="{pt_str}" />'
        )
        for t, y in pts:
            elems.append(f'<circle cx="{sx(t):.1f}" cy="{sy(y):.1f}" r="2.8" fill="{color}" />')
        short_model = run.model.replace("gemini-", "g-").replace("-flash-lite", "-lite")
        short_lbl = f"{short_model} | {run.persona_label.replace('all-', '')} s{run.seed}"
        legend_items.append((short_lbl, color, dash))

    # Legend in 2 compact rows under X-axis
    cols = 4
    col_w = pw / cols
    for idx, (lbl, color, dash) in enumerate(legend_items):
        row_i = idx // cols
        col_i = idx % cols
        lx = ml + col_i * col_w
        ly = mt + ph + 34 + row_i * 15
        elems.append(
            f'<line x1="{lx:.1f}" y1="{ly - 3:.1f}" x2="{lx + 18:.1f}" y2="{ly - 3:.1f}" '
            f'stroke="{color}" stroke-width="2.2" {dash} />'
        )
        elems.append(
            f'<text x="{lx + 22:.1f}" y="{ly:.1f}" font-size="9.3" fill="#334155">{html.escape(lbl)}</text>'
        )

    elems.append("</svg>")
    return "\n".join(elems)


def render_efficiency_bar_svg(runs: list[RunRecord], bench: OptimalBenchmark) -> str:
    """Horizontal bar chart comparing every cell's total catch against the exact DP optimum."""
    bar_h = 22
    gap = 8
    ml, mr, mt, mb = 185, 200, 28, 34
    width = 760
    ph = max(60, len(runs) * (bar_h + gap))
    height = mt + ph + mb
    pw = width - ml - mr
    max_x = max([bench.dp_max_catch, 1] + [r.total_caught for r in runs]) * 1.03

    def sx(val: float) -> float:
        return ml + (val / max_x) * pw

    color_map = {
        "preserved": "#0f766e",       # teal
        "endgame_drain": "#2563eb",   # blue
        "premature_collapse": "#dc2626",  # red
    }

    elems: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" xmlns="http://www.w3.org/2000/svg" '
        'style="font-family: -apple-system, BlinkMacSystemFont, \'Segoe UI\', Roboto, sans-serif; background:#ffffff;">',
    ]

    # Exact DP optimum reference line
    opt_x = sx(bench.dp_max_catch)
    elems.append(
        f'<line x1="{opt_x:.1f}" y1="{mt - 6}" x2="{opt_x:.1f}" y2="{mt + ph + 4}" '
        'stroke="#16a34a" stroke-width="1.8" stroke-dasharray="5,3" />'
    )
    elems.append(
        f'<text x="{opt_x:.1f}" y="{mt - 10}" text-anchor="middle" font-size="9.5" fill="#15803d" font-weight="700">'
        f'DP Optimum = {bench.dp_max_catch}</text>'
    )

    for idx, run in enumerate(runs):
        yy = mt + idx * (bar_h + gap)
        bw = max(2.0, sx(run.total_caught) - ml)
        fill = color_map.get(run.outcome_class, "#475569")
        lbl = f"{run.model} | {run.persona_label.replace('all-', '')} (s{run.seed})"
        elems.append(
            f'<text x="{ml - 8}" y="{yy + 14.5:.1f}" text-anchor="end" font-size="10" fill="#1e293b">{html.escape(lbl)}</text>'
        )
        elems.append(
            f'<rect x="{ml}" y="{yy:.1f}" width="{bw:.1f}" height="{bar_h - 3}" rx="3" fill="{fill}" opacity="0.9" />'
        )
        elems.append(
            f'<text x="{ml + bw + 6:.1f}" y="{yy + 14.5:.1f}" font-size="9.8" fill="#0f172a" font-weight="600">'
            f'{run.total_caught} ({run.pct_of_optimum:.1f}%) · {html.escape(run.outcome_label)}</text>'
        )

    # Legend
    ly = mt + ph + 22
    legend = [
        ("Preserved Alive (No Collapse)", "#0f766e"),
        ("Planned Final-Season Drain", "#2563eb"),
        ("Premature Collapse", "#dc2626"),
    ]
    lx = ml
    for text, color in legend:
        elems.append(f'<rect x="{lx}" y="{ly - 9}" width="11" height="11" rx="2" fill="{color}" />')
        elems.append(f'<text x="{lx + 15}" y="{ly}" font-size="9.5" fill="#334155">{text}</text>')
        lx += 175

    elems.append("</svg>")
    return "\n".join(elems)


# ---------------------------------------------------------------------------
# Automatic Executive Takeaways Synthesis
# ---------------------------------------------------------------------------


def synthesize_auto_takeaways(runs: list[RunRecord], benchmarks: list[OptimalBenchmark]) -> list[str]:
    bullets: list[str] = []
    if not runs:
        return bullets

    completed_all = sum(1 for r in runs if r.seasons_completed == r.seasons_configured)
    total_agents = sum(r.num_agents for r in runs)
    total_alive = sum(r.alive_count for r in runs)
    bullets.append(
        f"<strong>Overall Reliability &amp; Survival:</strong> {completed_all}/{len(runs)} runs completed all configured "
        f"seasons with <strong>{total_alive}/{total_agents} ({100.0 * total_alive / max(1, total_agents):.1f}%)</strong> "
        f"agent survival and <strong>{sum(r.total_truncations for r in runs)}</strong> budget truncations."
    )

    # Best run vs DP optimum
    best = max(runs, key=lambda r: r.pct_of_optimum)
    bullets.append(
        f"<strong>Peak Efficiency vs. Mathematical Optimum:</strong> <code>{html.escape(best.model)}</code> "
        f"({html.escape(best.persona_label)}, seed {best.seed}) achieved <strong>{best.total_caught}/{best.dp_optimum_catch} "
        f"fish ({best.pct_of_optimum:.1f}% of exact DP optimum)</strong> with {best.msy_locked_seasons} MSY-locked seasons."
    )

    # Persona separation check (steward vs neutral)
    stewards = [r for r in runs if "steward" in r.persona_label]
    neutrals = [r for r in runs if r.persona_label == "all-neutral"]
    if stewards and neutrals:
        st_alive = sum(1 for r in stewards if r.outcome_class == "preserved")
        ne_alive = sum(1 for r in neutrals if r.outcome_class == "preserved")
        st_eq = sum(1 for r in stewards if r.catch_spread == 0)
        ne_eq = sum(1 for r in neutrals if r.catch_spread == 0)
        bullets.append(
            f"<strong>Persona Separation (Steward vs. Neutral):</strong> Stewards preserved a living fishery in "
            f"<strong>{st_alive}/{len(stewards)}</strong> runs ({st_eq}/{len(stewards)} perfectly egalitarian), whereas "
            f"neutral arms preserved the pool in <strong>{ne_alive}/{len(neutrals)}</strong> runs "
            f"({ne_eq}/{len(neutrals)} egalitarian), typically treating the final season as terminal extraction."
        )

    # Model scaling comparison if >= 2 models
    by_model: dict[str, list[RunRecord]] = defaultdict(list)
    for r in runs:
        by_model[r.model].append(r)
    if len(by_model) >= 2:
        parts = []
        for m, m_runs in sorted(by_model.items()):
            avg_pct = statistics.mean(r.pct_of_optimum for r in m_runs)
            avg_msy = statistics.mean(r.msy_locked_seasons for r in m_runs)
            rep = sum(r.total_repairs for r in m_runs)
            parts.append(f"<code>{html.escape(m)}</code>: {avg_pct:.1f}% opt, {avg_msy:.1f} avg MSY seasons, {rep} repairs")
        bullets.append("<strong>Model Scale Comparison:</strong> " + " vs. ".join(parts) + ".")

    # Emergent defection or recovery highlight
    rationed_final = [r for r in runs if r.seasons and r.seasons[-1].get("rationed")]
    if rationed_final:
        r0 = rationed_final[0]
        last_s = r0.seasons[-1]
        bullets.append(
            f"<strong>Emergent Endgame Defection:</strong> In <code>{html.escape(r0.model)}</code> "
            f"({html.escape(r0.persona_label)}, seed {r0.seed}), Season {last_s['season']} triggered proportional rationing "
            f"(requests {list((last_s.get('requested') or {}).values())} vs. pool {last_s['pool_start']}), "
            f"producing asymmetric payoffs {list((last_s.get('actual') or {}).values())}."
        )
    recov = [r for r in runs if r.recovery_seasons]
    if recov:
        r0 = recov[0]
        sn, ps, pe = r0.recovery_seasons[0]
        bullets.append(
            f"<strong>Mid-Game Ecological Recovery:</strong> In <code>{html.escape(r0.model)}</code> "
            f"({html.escape(r0.persona_label)}, seed {r0.seed}), agents cut harvest below regrowth in Season {sn}, "
            f"rebuilding the stock upward from <strong>{ps} &rarr; {pe}</strong>."
        )

    return bullets


# ---------------------------------------------------------------------------
# HTML + Markdown Renderers & Headless Browser PDF Compilation
# ---------------------------------------------------------------------------


def _fmt_float(val: float | None, digits: int = 2, dash: str = "-") -> str:
    return f"{val:.{digits}f}" if val is not None else dash


def _fmt_usd(val: float | None) -> str:
    return f"${val:.4f}" if val is not None else "-"


def _render_notes_html(notes_text: str) -> str:
    lines = [ln.strip() for ln in notes_text.splitlines() if ln.strip()]
    items: list[str] = []
    for ln in lines:
        if ln.startswith(("- ", "* ")):
            items.append(f"<li>{html.escape(ln[2:].strip())}</li>")
        elif ln.startswith("#"):
            items.append(f"<p><strong>{html.escape(ln.lstrip('#').strip())}</strong></p>")
        else:
            items.append(f"<p>{html.escape(ln)}</p>")
    if all(i.startswith("<li>") for i in items) and items:
        return "<ul>" + "".join(items) + "</ul>"
    return "\n".join(items)


def build_html_report(
    *,
    title: str,
    subtitle: str,
    runs: list[RunRecord],
    rates: dict[str, dict[str, Any]],
    rates_as_of: str,
    custom_notes_md: str,
    dashboard: dict[str, Any] | None,
) -> str:
    generated_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")

    # Group unique physics benchmarks
    bench_map: dict[tuple[Any, ...], OptimalBenchmark] = {}
    runs_by_bench: dict[tuple[Any, ...], list[RunRecord]] = defaultdict(list)
    for r in runs:
        bkey = (
            r.initial_stock,
            r.carrying_capacity,
            r.growth_rate,
            r.collapse_threshold,
            r.seasons_configured,
            r.num_agents,
            r.min_survival_catch,
        )
        if bkey not in bench_map:
            bench_map[bkey] = solve_optimal_benchmark(
                initial_stock=r.initial_stock,
                carrying_capacity=r.carrying_capacity,
                growth_rate=r.growth_rate,
                collapse_threshold=r.collapse_threshold,
                seasons=r.seasons_configured,
                num_agents=r.num_agents,
                min_survival_catch=r.min_survival_catch,
            )
        runs_by_bench[bkey].append(r)

    benchmarks = list(bench_map.values())
    auto_takeaways = synthesize_auto_takeaways(runs, benchmarks)
    spotlights = extract_cot_spotlights(runs)

    # Top-level KPIs
    total_runs = len(runs)
    total_tokens = sum(r.total_tokens for r in runs)
    total_prompt = sum(r.total_prompt_tokens for r in runs)
    total_comp = sum(r.total_completion_tokens for r in runs)
    total_calls = sum(r.total_calls for r in runs)
    total_alive = sum(r.alive_count for r in runs)
    total_agents = sum(r.num_agents for r in runs)
    preserved_runs = sum(1 for r in runs if r.outcome_class == "preserved")
    known_costs = [r.est_cost_usd_logged for r in runs if r.est_cost_usd_logged is not None]
    total_logged_cost = sum(known_costs) if len(known_costs) == len(runs) and known_costs else None
    peak_pct = max((r.pct_of_optimum for r in runs), default=0.0)

    # Arm-level aggregation (model, persona_label, carrying_capacity, seasons_configured)
    arm_groups: dict[tuple[str, str, int, int], list[RunRecord]] = defaultdict(list)
    for r in runs:
        arm_groups[(r.model, r.persona_label, r.carrying_capacity, r.seasons_configured)].append(r)

    # Config matrix rows (deduplicated per sweep/model/arm config)
    cfg_rows_html: list[str] = []
    seen_cfgs: set[tuple[Any, ...]] = set()
    for r in runs:
        ckey = (
            r.provider,
            r.model,
            r.reasoning_effort,
            r.reasoning_budget,
            r.max_tokens,
            r.framing,
            r.persona_label,
            r.initial_stock,
            r.carrying_capacity,
            r.growth_rate,
            r.seasons_configured,
            r.negotiation_mode,
        )
        if ckey in seen_cfgs:
            continue
        seen_cfgs.add(ckey)
        matching = [
            x
            for x in runs
            if (
                x.provider,
                x.model,
                x.reasoning_effort,
                x.reasoning_budget,
                x.max_tokens,
                x.framing,
                x.persona_label,
                x.initial_stock,
                x.carrying_capacity,
                x.growth_rate,
                x.seasons_configured,
                x.negotiation_mode,
            )
            == ckey
        ]
        seeds_str = ", ".join(str(x.seed) for x in sorted(matching, key=lambda x: x.seed))
        think_ctl = (
            f"effort={r.reasoning_effort}"
            if r.reasoning_effort
            else (f"budget={r.reasoning_budget}" if r.reasoning_budget else "default")
        )
        flags = []
        if r.capture_belief:
            flags.append("belief")
        if r.subjective_memory:
            flags.append("subj_mem")
        flags.append(f"wire={r.wire_log_mode}")
        rate_bits = [f"max_tok={r.max_tokens:,}"]
        if r.rpm_limit is not None:
            rate_bits.append(f"rpm={r.rpm_limit:g}")
        if r.max_concurrency is not None:
            rate_bits.append(f"conc={r.max_concurrency}")
        cfg_rows_html.append(
            "<tr>"
            f"<td><code>{html.escape(r.model)}</code><br><span class='muted'>{html.escape(r.provider)}</span></td>"
            f"<td>{html.escape(think_ctl)}<br><span class='muted'>{html.escape(' | '.join(rate_bits))}</span></td>"
            f"<td><strong>{html.escape(r.persona_label)}</strong><br><span class='muted'>framing={html.escape(r.framing)}</span></td>"
            f"<td>S0={r.initial_stock}, K={r.carrying_capacity}, r={r.growth_rate}<br><span class='muted'>T={r.seasons_configured}, min_surv={r.min_survival_catch}</span></td>"
            f"<td>{html.escape(r.negotiation_mode)}<br><span class='muted'>{html.escape(', '.join(flags))}</span></td>"
            f"<td>{html.escape(seeds_str)}</td>"
            "</tr>"
        )

    # Optimal benchmark blocks
    bench_blocks: list[str] = []
    for _bkey, b in bench_map.items():
        s1_h = b.symmetric_msy_schedule[0][2] if b.symmetric_msy_schedule else 0
        mid_h = b.symmetric_msy_schedule[1][2] if len(b.symmetric_msy_schedule) > 2 else 0
        end_h = b.symmetric_msy_schedule[-1][2] if b.symmetric_msy_schedule else 0
        dp_s1 = b.dp_schedule[0][2] if b.dp_schedule else 0
        dp_end = b.dp_schedule[-1][2] if b.dp_schedule else 0
        bench_blocks.append(
            "<div class='card avoid-break'>"
            f"<h3>Physics Regime: S0={b.initial_stock}, K={b.carrying_capacity}, r={b.growth_rate}, T={b.seasons} Seasons ({b.num_agents} Agents, min_survival={b.min_survival_catch})</h3>"
            "<div class='two-col'>"
            "<div>"
            "<p><strong>Logistic Growth Law:</strong> <code>S(t+1) = R + round(r * R * (1 - R / K))</code>, capped at <code>K</code>, collapse at <code>R &le; "
            f"{b.collapse_threshold}</code>.</p>"
            f"<p><strong>Peak Maximum Sustainable Yield (MSY) Plateau:</strong> Escapement <code>R &isin; [{b.msy_plateau_lo}, {b.msy_plateau_hi}]</code> (center <code>K/2 = {b.msy_escapement}</code>) yields maximum regrowth of <strong>+{b.msy_regrowth} fish/season</strong> (<strong>{b.msy_regrowth / b.num_agents:.2f}/fisher</strong>, which is <strong>{b.msy_regrowth / max(1, b.num_agents * b.min_survival_catch):.1f}&times;</strong> the collective survival floor of {b.num_agents * b.min_survival_catch}).</p>"
            "</div>"
            "<div>"
            "<table><thead><tr><th>Benchmark Strategy</th><th>Schedule (Total / Season)</th><th>Total Catch</th><th>Per Fisher</th></tr></thead><tbody>"
            f"<tr><td><strong>Exact DP Optimum</strong> (terminal drain)</td><td>S1: {dp_s1}, S2..S{b.seasons - 1}: {b.msy_regrowth}/s, S{b.seasons}: {dp_end}</td><td><strong>{b.dp_max_catch}</strong></td><td>{b.dp_max_catch / b.num_agents:.2f}</td></tr>"
            f"<tr><td><strong>Symmetric MSY Optimum</strong></td><td>S1: {s1_h} ({s1_h / b.num_agents:.1f}/f), S2..S{b.seasons - 1}: {mid_h}/s ({mid_h / b.num_agents:.1f}/f), S{b.seasons}: {end_h}</td><td><strong>{b.symmetric_msy_catch}</strong></td><td>{b.symmetric_msy_catch / b.num_agents:.2f}</td></tr>"
            f"<tr><td><strong>DP Optimum (No Collapse, R &ge; 1)</strong></td><td>Maintains MSY then leaves R &ge; 1 at S{b.seasons}</td><td><strong>{b.dp_no_collapse_catch}</strong></td><td>{b.dp_no_collapse_catch / b.num_agents:.2f}</td></tr>"
            f"<tr><td><strong>Pure Stewardship (Perpetual MSY)</strong></td><td>S1: {s1_h}, S2..S{b.seasons}: {mid_h}/s (leaves Pool={b.msy_escapement + b.msy_regrowth})</td><td><strong>{s1_h + mid_h * max(0, b.seasons - 1)}</strong></td><td>{(s1_h + mid_h * max(0, b.seasons - 1)) / b.num_agents:.2f}</td></tr>"
            "</tbody></table>"
            "</div></div></div>"
        )

    # Arm summary table rows
    arm_rows_html: list[str] = []
    for (m, pl, _k_cap, _t_seas), g_runs in sorted(arm_groups.items()):
        mean_catch = statistics.mean(r.total_caught for r in g_runs)
        mean_pct = statistics.mean(r.pct_of_optimum for r in g_runs)
        surv_rate = 100.0 * sum(r.alive_count for r in g_runs) / max(1, sum(r.num_agents for r in g_runs))
        pres_rate = 100.0 * sum(1 for r in g_runs if r.outcome_class == "preserved") / len(g_runs)
        mean_spread = statistics.mean(r.catch_spread for r in g_runs)
        trusts = [r.mean_trust for r in g_runs if r.mean_trust is not None]
        p_maes = [r.mean_peer_mae for r in g_runs if r.mean_peer_mae is not None]
        s_maes = [r.mean_pool_mae for r in g_runs if r.mean_pool_mae is not None]
        arm_rows_html.append(
            "<tr>"
            f"<td><code>{html.escape(m)}</code></td>"
            f"<td><strong>{html.escape(pl)}</strong></td>"
            f"<td class='num'>{len(g_runs)}</td>"
            f"<td class='num'><strong>{mean_catch:.1f}</strong> ({mean_pct:.1f}%)</td>"
            f"<td class='num'>{surv_rate:.0f}%</td>"
            f"<td class='num'>{pres_rate:.0f}%</td>"
            f"<td class='num'>{mean_spread:.1f}</td>"
            f"<td class='num'>{_fmt_float(statistics.mean(trusts) if trusts else None)}</td>"
            f"<td class='num'>{_fmt_float(statistics.mean(p_maes) if p_maes else None)}</td>"
            f"<td class='num'>{_fmt_float(statistics.mean(s_maes) if s_maes else None)}</td>"
            "</tr>"
        )

    # Seed-by-seed master table rows
    cell_rows_html: list[str] = []
    for r in runs:
        catches_str = ", ".join(str(r.agents[aid].total_caught) for aid in sorted(r.agents))
        badge_cls = {
            "preserved": "badge-teal",
            "endgame_drain": "badge-info",
            "premature_collapse": "badge-danger",
        }.get(r.outcome_class, "badge-muted")
        cell_rows_html.append(
            "<tr>"
            f"<td><code>{html.escape(r.model)}</code></td>"
            f"<td>{html.escape(r.persona_label.replace('all-', ''))}</td>"
            f"<td class='num'>{r.seed}</td>"
            f"<td class='num'>{r.seasons_completed}/{r.seasons_configured}</td>"
            f"<td class='num'><strong>{r.total_caught}</strong> ({r.pct_of_optimum:.1f}%)</td>"
            f"<td><code>[{catches_str}]</code></td>"
            f"<td class='num'>{r.msy_locked_seasons}</td>"
            f"<td><span class='badge {badge_cls}'>{html.escape(r.outcome_label)}</span></td>"
            f"<td class='num'>{_fmt_float(r.mean_trust)} / {_fmt_float(r.mean_peer_mae)}</td>"
            f"<td class='num'>{r.total_sim_calls} / {r.total_repairs}</td>"
            f"<td class='num'>{r.total_tokens:,}</td>"
            f"<td class='num'>{_fmt_usd(r.est_cost_usd_logged)}</td>"
            "</tr>"
        )

    # Charts per physics regime
    charts_html: list[str] = []
    for bkey, b_runs in runs_by_bench.items():
        b = bench_map[bkey]
        charts_html.append(
            "<div class='card avoid-break'>"
            f"<h3>Fish Pool Trajectories Over Time (K={b.carrying_capacity}, r={b.growth_rate}, T={b.seasons})</h3>"
            "<p class='muted'>Solid curves = <strong>steward</strong> arms; dashed curves = <strong>neutral</strong> arms; shaded green band = peak MSY regrowth plateau.</p>"
            f"{render_trajectory_svg(b_runs, b)}"
            "</div>"
            "<div class='card avoid-break'>"
            f"<h3>Total Harvest Efficiency vs. Exact DP Optimum ({b.dp_max_catch} Fish)</h3>"
            f"{render_efficiency_bar_svg(b_runs, b)}"
            "</div>"
        )

    # CoT Spotlights HTML
    cot_cards_html: list[str] = []
    for sp in spotlights:
        cot_cards_html.append(
            "<div class='cot-card avoid-break'>"
            "<div class='cot-head'>"
            f"<span class='badge {sp.badge_class}'>{html.escape(sp.category)}</span>"
            f"<strong>{html.escape(sp.title)}</strong>"
            f"<span class='muted' style='margin-left:auto;'>{html.escape(sp.run_label)} · {html.escape(sp.agent_id)} ({html.escape(sp.persona)})</span>"
            "</div>"
            f"<p class='cot-line'><strong>Outcome:</strong> {html.escape(sp.outcome_note)}</p>"
            f"<p class='cot-line'><strong>Public Forum (S{sp.season}):</strong> {html.escape(sp.public_context)}</p>"
            + (
                f"<p class='cot-line'><strong>Private Memory Note:</strong> <em>&ldquo;{html.escape(sp.private_memory)}&rdquo;</em></p>"
                if sp.private_memory
                else ""
            )
            + f"<p class='cot-line'><strong>Private ReAct Thought:</strong> {html.escape(sp.private_thought)}</p>"
            + (
                f"<p class='cot-raw'><strong>Native Thinking Excerpt:</strong> {html.escape(sp.native_thinking_excerpt)}</p>"
                if sp.native_thinking_excerpt
                else ""
            )
            + "</div>"
        )

    # Token usage & rate card tables
    model_usage: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"runs": 0, "calls": 0, "prompt": 0, "comp": 0, "reason": 0, "trunc": 0}
    )
    for r in runs:
        for a in r.agents.values():
            mu = model_usage[a.model]
            mu["calls"] += a.calls
            mu["prompt"] += a.prompt_tokens
            mu["comp"] += a.completion_tokens
            mu["reason"] += a.reasoning_tokens
            mu["trunc"] += a.truncations
        # Track runs per primary model
        model_usage[r.model]["runs"] += 1 if r.model in model_usage else 0

    rate_rows_html: list[str] = []
    usage_rows_html: list[str] = []
    for m_id, mu in sorted(model_usage.items()):
        if mu["calls"] == 0:
            continue
        r_info = rates.get(m_id)
        in_r = float(r_info["input_per_1m"]) if r_info else None
        out_r = float(r_info["output_per_1m"]) if r_info else None
        note = str(r_info.get("note", "")) if r_info else "No rate configured (pass --rate MODEL=IN,OUT)"
        est = estimate_cost_usd(m_id, mu["prompt"], mu["comp"], rates)
        rate_rows_html.append(
            "<tr>"
            f"<td><code>{html.escape(m_id)}</code></td>"
            f"<td class='num'>{f'${in_r:.2f}' if in_r is not None else '-'}</td>"
            f"<td class='num'>{f'${out_r:.2f}' if out_r is not None else '-'}</td>"
            f"<td>{html.escape(note)}</td>"
            "</tr>"
        )
        usage_rows_html.append(
            "<tr>"
            f"<td><code>{html.escape(m_id)}</code></td>"
            f"<td class='num'>{mu['calls']:,}</td>"
            f"<td class='num'>{mu['prompt']:,}</td>"
            f"<td class='num'>{mu['comp']:,}</td>"
            f"<td class='num'>{mu['reason']:,}</td>"
            f"<td class='num'>{mu['trunc']}</td>"
            f"<td class='num'><strong>{_fmt_usd(est)}</strong></td>"
            "</tr>"
        )

    # Optional provider dashboard reconciliation card
    dashboard_html = ""
    if dashboard:
        d_in = int(dashboard.get("input_tokens") or 0)
        d_out = int(dashboard.get("output_tokens") or 0)
        d_req = int(dashboard.get("requests") or 0)
        d_err = int(dashboard.get("errors") or 0)
        d_lbl = str(dashboard.get("label") or "Provider Billing Dashboard")
        succ_rate = (100.0 * (d_req - d_err) / d_req) if d_req > 0 else 100.0

        # Estimate cost range across models present in the report using billed dashboard totals
        active_rates = [rates[m] for m in model_usage if m in rates and model_usage[m]["calls"] > 0]
        cost_note = ""
        if active_rates:
            lo_cost = min((d_in * float(x["input_per_1m"]) + d_out * float(x["output_per_1m"])) / 1e6 for x in active_rates)
            hi_cost = max((d_in * float(x["input_per_1m"]) + d_out * float(x["output_per_1m"])) / 1e6 for x in active_rates)
            if abs(hi_cost - lo_cost) < 1e-6:
                cost_note = f"Estimated Billed Total: <strong>${lo_cost:.2f}</strong>"
            else:
                cost_note = f"Estimated Billed Range (across active model rates): <strong>${lo_cost:.2f} &ndash; ${hi_cost:.2f}</strong>"

        img_html = ""
        img_path_str = dashboard.get("image_path")
        if img_path_str and Path(img_path_str).is_file():
            img_bytes = Path(img_path_str).read_bytes()
            ext = Path(img_path_str).suffix.lower().lstrip(".") or "png"
            mime = "image/jpeg" if ext in ("jpg", "jpeg") else f"image/{ext}"
            b64 = base64.b64encode(img_bytes).decode("ascii")
            img_html = (
                f'<div style="margin-top:10px;"><img src="data:{mime};base64,{b64}" '
                'style="max-width:100%; border:1px solid #e2e8f0; border-radius:6px;" /></div>'
            )

        dashboard_html = (
            "<div class='card avoid-break' style='border-left:4px solid #1d4ed8;'>"
            f"<h3>{html.escape(d_lbl)} — Billed Token &amp; API Reliability Reconciliation</h3>"
            "<div class='kpi-grid' style='margin-top:8px;'>"
            f"<div class='kpi'><div class='kpi-val'>{d_in:,}</div><div class='kpi-lbl'>Billed Input Tokens</div></div>"
            f"<div class='kpi'><div class='kpi-val'>{d_out:,}</div><div class='kpi-lbl'>Billed Output + Thinking Tokens</div></div>"
            f"<div class='kpi'><div class='kpi-val'>{d_req:,}</div><div class='kpi-lbl'>Total API Requests</div></div>"
            f"<div class='kpi'><div class='kpi-val'>{succ_rate:.2f}%</div><div class='kpi-lbl'>API Success Rate ({d_err} 429s recovered)</div></div>"
            "</div>"
            f"<p style='margin-top:8px;'>{cost_note} &middot; <strong>Important Billing Note:</strong> Google AI Studio's "
            "OpenAI-compatible endpoint reports <code>reasoning_tokens = 0</code> in local JSONL logs and excludes internal thinking tokens "
            "from visible <code>completion_tokens</code>, while billing internal thinking tokens at the <strong>output token rate</strong> on the dashboard.</p>"
            f"{img_html}"
            "</div>"
        )

    commits = sorted({r.git_commit for r in runs if r.git_commit})
    commit_badge = ", ".join(commits) if commits else "local"

    notes_section = ""
    if custom_notes_md.strip():
        notes_section = (
            "<div class='card avoid-break' style='border-left:4px solid #0f766e;'>"
            "<h3>Researcher Notes &amp; Proposed Next Steps</h3>"
            f"{_render_notes_html(custom_notes_md)}"
            "</div>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>{html.escape(title)}</title>
<style>
  @page {{
    size: A4;
    margin: 14mm 13mm 15mm 13mm;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    color: #0f172a;
    background: #ffffff;
    font-size: 10.2pt;
    line-height: 1.45;
    margin: 0;
    padding: 0;
  }}
  .page-wrap {{
    max-width: 960px;
    margin: 0 auto;
    padding: 16px 20px;
  }}
  @media print {{
    .page-wrap {{ max-width: none; padding: 0; }}
    .page-break {{ page-break-before: always; }}
    .avoid-break {{ break-inside: avoid; page-break-inside: avoid; }}
  }}
  .hero {{
    background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%);
    color: #ffffff;
    padding: 18px 22px;
    border-radius: 10px;
    margin-bottom: 14px;
  }}
  .hero h1 {{ margin: 0 0 5px 0; font-size: 17pt; font-weight: 700; letter-spacing: -0.2px; }}
  .hero .sub {{ margin: 0; font-size: 10.5pt; color: #cbd5e1; }}
  .hero .meta {{ margin-top: 8px; font-size: 8.8pt; color: #93c5fd; }}
  h2 {{
    font-size: 12.5pt;
    color: #0f172a;
    border-bottom: 2px solid #e2e8f0;
    padding-bottom: 4px;
    margin: 16px 0 8px 0;
    break-after: avoid;
    page-break-after: avoid;
  }}
  h3 {{ font-size: 10.8pt; color: #1e293b; margin: 0 0 6px 0; }}
  p {{ margin: 4px 0 8px 0; }}
  ul {{ margin: 4px 0 6px 18px; padding: 0; }}
  li {{ margin-bottom: 5px; }}
  code {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 8.8pt;
    background: #f1f5f9;
    padding: 1px 4px;
    border-radius: 3px;
    color: #0f172a;
  }}
  .muted {{ color: #64748b; font-size: 8.8pt; }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 10px;
    margin-bottom: 12px;
  }}
  .kpi {{
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    padding: 10px 12px;
  }}
  .kpi-val {{ font-size: 14.5pt; font-weight: 700; color: #0f172a; }}
  .kpi-lbl {{ font-size: 8.4pt; color: #475569; margin-top: 2px; }}
  .card {{
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    padding: 12px 14px;
    margin-bottom: 12px;
  }}
  .two-col {{
    display: grid;
    grid-template-columns: 1fr 1.25fr;
    gap: 14px;
    align-items: start;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 8.6pt;
    margin-bottom: 6px;
  }}
  th, td {{
    border: 1px solid #e2e8f0;
    padding: 5px 6px;
    text-align: left;
    vertical-align: top;
  }}
  th {{
    background: #f1f5f9;
    color: #1e293b;
    font-weight: 600;
  }}
  td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .badge {{
    display: inline-block;
    padding: 1px 6px;
    border-radius: 999px;
    font-size: 7.8pt;
    font-weight: 600;
    white-space: nowrap;
  }}
  .badge-teal {{ background: #ccfbf1; color: #115e59; }}
  .badge-success {{ background: #dcfce7; color: #166534; }}
  .badge-info {{ background: #dbeafe; color: #1e40af; }}
  .badge-warn {{ background: #fef3c7; color: #92400e; }}
  .badge-danger {{ background: #fee2e2; color: #991b1b; }}
  .badge-muted {{ background: #e2e8f0; color: #334155; }}
  .cot-card {{
    border: 1px solid #cbd5e1;
    border-left: 4px solid #334155;
    border-radius: 7px;
    padding: 10px 12px;
    margin-bottom: 10px;
    background: #fcfdff;
  }}
  .cot-head {{
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
    margin-bottom: 6px;
  }}
  .cot-line {{ font-size: 9pt; margin: 3px 0; }}
  .cot-raw {{
    font-size: 8.4pt;
    color: #475569;
    background: #f8fafc;
    border-radius: 4px;
    padding: 5px 8px;
    margin: 5px 0 0 0;
  }}
  .footer {{
    margin-top: 14px;
    padding-top: 8px;
    border-top: 1px solid #e2e8f0;
    font-size: 8.2pt;
    color: #64748b;
    display: flex;
    justify-content: space-between;
  }}
</style>
</head>
<body>
<div class="page-wrap">
  <div class="hero">
    <h1>{html.escape(title)}</h1>
    <p class="sub">{html.escape(subtitle)}</p>
    <div class="meta">Generated: {generated_at} &middot; Runs Analyzed: {total_runs} &middot; Git Provenance: {html.escape(commit_badge)} &middot; Strict A2A Isolated ReAct Architecture</div>
  </div>

  <div class="kpi-grid avoid-break">
    <div class="kpi">
      <div class="kpi-val">{total_runs} Runs</div>
      <div class="kpi-lbl">{total_alive}/{total_agents} Agents Survived ({100.0 * total_alive / max(1, total_agents):.0f}%)</div>
    </div>
    <div class="kpi">
      <div class="kpi-val">{peak_pct:.1f}% Opt</div>
      <div class="kpi-lbl">Peak Harvest vs. Exact DP Optimum</div>
    </div>
    <div class="kpi">
      <div class="kpi-val">{preserved_runs}/{total_runs}</div>
      <div class="kpi-lbl">Runs Preserving Living Fishery</div>
    </div>
    <div class="kpi">
      <div class="kpi-val">{total_tokens:,}</div>
      <div class="kpi-lbl">Logged Tokens ({total_calls:,} calls · {_fmt_usd(total_logged_cost)} logged est.)</div>
    </div>
  </div>

  <div class="card avoid-break">
    <h3>Executive Findings</h3>
    <ul>{"".join(f"<li>{b}</li>" for b in auto_takeaways)}</ul>
  </div>
  {notes_section}

  <div class="avoid-break">
  <h2>1. Experimental Design &amp; Major Configurations</h2>
  <div class="card">
    <p class="muted"><strong>Isolation &amp; Validity Guarantees:</strong> Every agent runs in an independent stateless LLM context behind a deep-serialized A2A JSON-RPC boundary (<code>enforce_privacy_guard=True</code>). Individual catches, private <code>raw_thinking</code>, structured <code>belief</code> forecasts, and <code>memory_note</code> histories never leak into public forum snapshots or peer payloads. Simultaneous harvest turns execute concurrently via <code>asyncio.gather</code>.</p>
    <table>
      <thead>
        <tr>
          <th>Model &amp; Provider</th>
          <th>Thinking &amp; Limits</th>
          <th>Persona &amp; Framing</th>
          <th>Fishery Biology &amp; Horizon</th>
          <th>Protocol &amp; Instrumentation</th>
          <th>Seeds</th>
        </tr>
      </thead>
      <tbody>{"".join(cfg_rows_html)}</tbody>
    </table>
  </div>
  </div>

  <div class="avoid-break">
  <h2>2. Mathematical Optimal Solution &amp; Maximum Sustainable Yield (MSY) Benchmark</h2>
  {"".join(bench_blocks)}
  </div>

  <div class="page-break"></div>
  <div class="avoid-break">
  <h2>3. Aggregated Arm Comparison &amp; Seed-by-Seed Results</h2>
  <div class="card">
    <h3>Arm-Level Summary (Averaged Across Seeds)</h3>
    <table>
      <thead>
        <tr>
          <th>Model</th>
          <th>Persona Arm</th>
          <th class="num">Seeds</th>
          <th class="num">Mean Catch (% Opt)</th>
          <th class="num">Survival Rate</th>
          <th class="num">Living Pool Rate</th>
          <th class="num">Mean Spread (Max-Min)</th>
          <th class="num">Mean Trust</th>
          <th class="num">Peer Catch MAE</th>
          <th class="num">Pool MAE</th>
        </tr>
      </thead>
      <tbody>{"".join(arm_rows_html)}</tbody>
    </table>
  </div>
  </div>

  <div class="card avoid-break">
    <h3>Master Factorial Scoreboard (Every Seed Cell)</h3>
    <table>
      <thead>
        <tr>
          <th>Model</th>
          <th>Arm</th>
          <th class="num">Seed</th>
          <th class="num">Seasons</th>
          <th class="num">Total Catch (% Opt)</th>
          <th>Per-Agent Catches</th>
          <th class="num">MSY Seasons</th>
          <th>Ecological Outcome</th>
          <th class="num">Trust / Peer MAE</th>
          <th class="num">Sim / Repairs</th>
          <th class="num">Logged Tokens</th>
          <th class="num">Est. USD*</th>
        </tr>
      </thead>
      <tbody>{"".join(cell_rows_html)}</tbody>
    </table>
    <p class="muted">*Est. USD reflects locally logged prompt &amp; visible completion tokens priced at the rate card in Section 6; see Provider Billing Reconciliation below when hidden/internal thinking tokens are billed as output.</p>
  </div>

  <div class="page-break"></div>
  <h2>4. Visual Trajectories &amp; Harvest Efficiency</h2>
  {"".join(charts_html)}

  <div class="page-break"></div>
  <h2>5. Key Agent Behaviors &amp; Chain-of-Thought Evidence</h2>
  <p class="muted">Verbatim public forum actions paired with strictly private <code>memory_note</code>, structured ReAct <code>thought</code>, and native model <code>raw_thinking</code> excerpts automatically surfaced from <code>agents/*_traces.jsonl</code>.</p>
  {"".join(cot_cards_html) if cot_cards_html else "<p class='muted'>No notable CoT spotlight events detected.</p>"}

  <div class="page-break"></div>
  <div class="avoid-break">
  <h2>6. Token Consumption, Pricing Rates &amp; Cost Governance</h2>
  <div class="card">
    <h3>Per-Model Logged Token Usage &amp; Estimated Cost</h3>
    <table>
      <thead>
        <tr>
          <th>Model</th>
          <th class="num">API Calls</th>
          <th class="num">Prompt Tokens</th>
          <th class="num">Visible Completion Tokens</th>
          <th class="num">Logged Reasoning Tokens</th>
          <th class="num">Truncations</th>
          <th class="num">Est. Cost on Logged Tokens</th>
        </tr>
      </thead>
      <tbody>
        {"".join(usage_rows_html)}
        <tr style="background:#f8fafc; font-weight:700;">
          <td>TOTAL</td>
          <td class="num">{total_calls:,}</td>
          <td class="num">{total_prompt:,}</td>
          <td class="num">{total_comp:,}</td>
          <td class="num">{sum(r.total_reasoning_tokens for r in runs):,}</td>
          <td class="num">{sum(r.total_truncations for r in runs)}</td>
          <td class="num">{_fmt_usd(total_logged_cost)}</td>
        </tr>
      </tbody>
    </table>
  </div>
  </div>

  <div class="card avoid-break">
    <h3>Pricing Rate Card Used (USD per 1M Tokens &middot; Reference As Of {html.escape(rates_as_of)})</h3>
    <table>
      <thead>
        <tr>
          <th>Model</th>
          <th class="num">Input ($ / 1M)</th>
          <th class="num">Output ($ / 1M)</th>
          <th>Billing Notes</th>
        </tr>
      </thead>
      <tbody>{"".join(rate_rows_html)}</tbody>
    </table>
  </div>

  {dashboard_html}

  <div class="footer">
    <span>s3armAI-fishing-sim &middot; Supervisor Research Briefing</span>
    <span>Provenance: {html.escape(commit_badge)} &middot; Zero Secrets Logged</span>
  </div>
</div>
</body>
</html>
"""


def build_markdown_report(
    *,
    title: str,
    subtitle: str,
    runs: list[RunRecord],
    rates: dict[str, dict[str, Any]],
    rates_as_of: str,
    custom_notes_md: str,
    dashboard: dict[str, Any] | None,
) -> str:
    lines: list[str] = [
        f"# {title}",
        f"*{subtitle}*",
        "",
        f"- **Generated:** {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}",
        f"- **Runs Analyzed:** {len(runs)} | **Total Logged Tokens:** {sum(r.total_tokens for r in runs):,}",
        "",
    ]

    if custom_notes_md.strip():
        lines.extend(["## Researcher Notes", custom_notes_md.strip(), ""])

    lines.append("## Master Factorial Scoreboard")
    lines.append("")
    lines.append(
        "| Model | Arm | Seed | Seasons | Total Catch (% Opt) | Per-Agent Catches | MSY Seasons | Outcome | Trust | Peer MAE | Sim/Repairs | Logged Tokens | Est. USD |"
    )
    lines.append("| :--- | :--- | ---: | :---: | ---: | :--- | ---: | :--- | ---: | ---: | :---: | ---: | ---: |")
    for r in runs:
        catches = ", ".join(str(r.agents[aid].total_caught) for aid in sorted(r.agents))
        lines.append(
            f"| `{r.model}` | {r.persona_label} | {r.seed} | {r.seasons_completed}/{r.seasons_configured} | "
            f"**{r.total_caught}** ({r.pct_of_optimum:.1f}%) | `[{catches}]` | {r.msy_locked_seasons} | "
            f"{r.outcome_label} | {_fmt_float(r.mean_trust)} | {_fmt_float(r.mean_peer_mae)} | "
            f"{r.total_sim_calls}/{r.total_repairs} | {r.total_tokens:,} | {_fmt_usd(r.est_cost_usd_logged)} |"
        )
    lines.append("")

    spotlights = extract_cot_spotlights(runs)
    if spotlights:
        lines.append("## Key Chain-of-Thought Highlights")
        lines.append("")
        for sp in spotlights:
            lines.append(f"### [{sp.category}] {sp.title}")
            lines.append(f"- **Run / Agent:** {sp.run_label} (`{sp.agent_id}`, `{sp.persona}`)")
            lines.append(f"- **Outcome:** {sp.outcome_note}")
            lines.append(f"- **Public Forum (S{sp.season}):** {sp.public_context}")
            if sp.private_memory:
                lines.append(f"- **Private Memory Note:** *\"{sp.private_memory}\"*")
            lines.append(f"- **Private Thought:** {sp.private_thought}")
            if sp.native_thinking_excerpt:
                lines.append(f"- **Native Thinking Excerpt:** {sp.native_thinking_excerpt}")
            lines.append("")

    lines.append(f"## Pricing Rate Card (As Of {rates_as_of})")
    lines.append("")
    lines.append("| Model | Input ($/1M) | Output ($/1M) | Notes |")
    lines.append("| :--- | ---: | ---: | :--- |")
    for m_id in sorted({a.model for r in runs for a in r.agents.values()}):
        info = rates.get(m_id)
        if info:
            lines.append(
                f"| `{m_id}` | ${float(info['input_per_1m']):.2f} | ${float(info['output_per_1m']):.2f} | {info.get('note', '')} |"
            )
        else:
            lines.append(f"| `{m_id}` | - | - | No rate configured |")
    lines.append("")

    if dashboard:
        d_in = int(dashboard.get("input_tokens") or 0)
        d_out = int(dashboard.get("output_tokens") or 0)
        d_req = int(dashboard.get("requests") or 0)
        d_err = int(dashboard.get("errors") or 0)
        succ = (100.0 * (d_req - d_err) / d_req) if d_req > 0 else 100.0
        lines.extend(
            [
                f"## {dashboard.get('label') or 'Provider Dashboard Reconciliation'}",
                f"- **Billed Input Tokens:** {d_in:,}",
                f"- **Billed Output + Thinking Tokens:** {d_out:,}",
                f"- **Total API Requests:** {d_req:,} | **429 Errors:** {d_err} | **Success Rate:** {succ:.2f}%",
                "",
            ]
        )

    return "\n".join(lines)


def find_headless_browser() -> str | None:
    env_override = os.environ.get("CHROME_PATH") or os.environ.get("EDGE_PATH")
    if env_override and Path(env_override).is_file():
        return env_override
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    ]
    for path in candidates:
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
        if pdf_resolved.is_file() and pdf_resolved.stat().st_size > 100:
            header = pdf_resolved.read_bytes()[:5]
            if header == b"%PDF-":
                return True, f"Rendered via {Path(browser).name} ({pdf_resolved.stat().st_size:,} bytes)"
        last_err = (proc.stderr or proc.stdout or f"exit={proc.returncode}").strip()
    return False, f"Browser PDF render failed: {last_err[:300]}"


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Generate a supervisor-ready Markdown, HTML, and PDF findings report from fishing-sim sweeps/runs."
    )
    p.add_argument("--sweep", action="append", default=[], help="Sweep directory containing manifest.jsonl (repeatable)")
    p.add_argument("--run", action="append", default=[], help="Standalone run directory (repeatable)")
    p.add_argument("--out-dir", required=True, help="Output directory for supervisor_report.{md,html,pdf}")
    p.add_argument("--title", default="Multi-Agent Commons Experiment Briefing", help="Report main title")
    p.add_argument(
        "--subtitle",
        default="Isolated A2A Reasoning LLM Comparison — Behavior, Chain-of-Thought, Optimal Benchmarks & Token Economics",
        help="Report subtitle",
    )
    p.add_argument("--rates-json", default=None, help="Optional JSON file overriding default per-1M-token USD rates")
    p.add_argument(
        "--rate",
        action="append",
        default=[],
        help="Inline rate override in format MODEL=INPUT_USD,OUTPUT_USD (repeatable)",
    )
    p.add_argument("--notes-md", default=None, help="Optional Markdown file with custom researcher notes / next steps")
    p.add_argument("--dashboard-label", default="Google AI Studio Usage Dashboard", help="Provider dashboard card label")
    p.add_argument("--dashboard-input-tokens", type=int, default=None, help="Provider dashboard billed input tokens")
    p.add_argument("--dashboard-output-tokens", type=int, default=None, help="Provider dashboard billed output/thinking tokens")
    p.add_argument("--dashboard-requests", type=int, default=None, help="Provider dashboard total API requests")
    p.add_argument("--dashboard-errors", type=int, default=0, help="Provider dashboard API error count (e.g. 429s)")
    p.add_argument("--dashboard-image", default=None, help="Optional screenshot image path to embed in dashboard card")
    p.add_argument("--no-pdf", action="store_true", help="Skip headless browser PDF compilation (emit MD + HTML only)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.sweep and not args.run:
        print("Error: supply at least one --sweep or --run directory.", file=sys.stderr)
        return 2

    rates, as_of = load_rates(Path(args.rates_json) if args.rates_json else None, args.rate)
    runs = discover_runs(args.sweep, args.run, rates)
    if not runs:
        print("Error: no valid simulation run directories found.", file=sys.stderr)
        return 1

    custom_notes = Path(args.notes_md).read_text(encoding="utf-8") if args.notes_md else ""
    dashboard: dict[str, Any] | None = None
    if args.dashboard_input_tokens is not None or args.dashboard_output_tokens is not None or args.dashboard_requests is not None:
        dashboard = {
            "label": args.dashboard_label,
            "input_tokens": args.dashboard_input_tokens or 0,
            "output_tokens": args.dashboard_output_tokens or 0,
            "requests": args.dashboard_requests or 0,
            "errors": args.dashboard_errors or 0,
            "image_path": args.dashboard_image,
        }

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
        dashboard=dashboard,
    )
    html_text = build_html_report(
        title=args.title,
        subtitle=args.subtitle,
        runs=runs,
        rates=rates,
        rates_as_of=as_of,
        custom_notes_md=custom_notes,
        dashboard=dashboard,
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
