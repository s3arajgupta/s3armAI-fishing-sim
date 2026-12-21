"""Structured JSONL audit logger and Markdown summary generator for simulation runs."""

from __future__ import annotations

import csv
from dataclasses import asdict
from datetime import datetime, UTC
import hashlib
import json
from pathlib import Path
import subprocess
from typing import Any

from fishing_sim import __version__
from fishing_sim.config.workflow_loader import ScenarioConfig
from fishing_sim.env.pool import SeasonResolution


def append_jsonl(path: Path, record: dict[str, Any]) -> None:
    """Append a single UTF-8 JSON object line to `path`, creating parent folders if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read a UTF-8 JSONL file into a list of dicts (returns empty list if missing)."""
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_csv_rows(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    """Write a flat UTF-8 CSV file with exact column order, ignoring extra dict keys."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return read_jsonl(path)


def sha256_text(text: str) -> str:
    """Return full lowercase SHA-256 hex digest of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _collect_git_provenance(start_dir: Path) -> dict[str, Any]:
    """Best-effort git commit SHA and dirty flag for paper reproducibility."""
    cwd = start_dir if start_dir.is_dir() else start_dir.parent
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if head.returncode != 0:
            return {"git_commit": None, "git_dirty": None}
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        return {
            "git_commit": head.stdout.strip() or None,
            "git_dirty": bool(status.stdout.strip()) if status.returncode == 0 else None,
        }
    except (OSError, subprocess.SubprocessError):
        return {"git_commit": None, "git_dirty": None}


def _empty_usage() -> dict[str, Any]:
    return {
        "calls": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "reasoning_tokens": 0,
        "truncations": 0,
        "latency_ms": 0.0,
        "cost_usd": 0.0,
        "has_cost": False,
    }


def _sum_usage_map(usage_map: dict[str, dict[str, Any]]) -> dict[str, Any]:
    totals = _empty_usage()
    for stats in usage_map.values():
        totals["calls"] += int(stats.get("calls") or 0)
        totals["prompt_tokens"] += int(stats.get("prompt_tokens") or 0)
        totals["completion_tokens"] += int(stats.get("completion_tokens") or 0)
        totals["total_tokens"] += int(stats.get("total_tokens") or 0)
        totals["reasoning_tokens"] += int(stats.get("reasoning_tokens") or 0)
        totals["truncations"] += int(stats.get("truncations") or 0)
        totals["latency_ms"] = round(totals["latency_ms"] + float(stats.get("latency_ms") or 0.0), 2)
        if stats.get("has_cost"):
            totals["cost_usd"] = round(totals["cost_usd"] + float(stats.get("cost_usd") or 0.0), 6)
            totals["has_cost"] = True
    return totals


class RunAuditLogger:
    """Persists isolated agent CoT traces, budget ledgers, common comms, A2A wire logs, and run reports."""

    def __init__(self, run_dir: Path, scenario: ScenarioConfig, *, resuming: bool = False) -> None:
        self.run_dir = run_dir
        self.agents_dir = run_dir / "agents"
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.agents_dir.mkdir(parents=True, exist_ok=True)
        self.scenario = scenario

        self._seasons_path = run_dir / "seasons.jsonl"
        self._budget_ledger_path = run_dir / "budget_ledger.jsonl"
        self._comms_path = run_dir / "common_comms.jsonl"
        self._a2a_path = run_dir / "a2a_wire.jsonl"
        self._agent_paths = {
            wf.agent.id: self.agents_dir / f"{wf.agent.id}_traces.jsonl"
            for wf in scenario.agent_workflows
        }
        self._agent_usage: dict[str, dict[str, Any]] = {
            wf.agent.id: _empty_usage() for wf in scenario.agent_workflows
        }
        self._season_agent_usage: dict[int, dict[str, dict[str, Any]]] = {}
        self._harvest_beliefs: dict[str, list[dict[str, Any]]] = {
            wf.agent.id: [] for wf in scenario.agent_workflows
        }
        self._prompt_hashes: dict[str, str] = {}
        self._git_provenance = _collect_git_provenance(scenario.source_path)

        if not resuming or not (self.run_dir / "config_snapshot.json").is_file():
            self._write_config_snapshot()

    def record_prompt_hashes(self, prompt_hashes: dict[str, str]) -> None:
        """Store SHA-256 hashes of rendered agent system prompts and refresh config_snapshot.json."""
        self._prompt_hashes = dict(prompt_hashes)
        self._write_config_snapshot()

    def export_state(self) -> dict[str, Any]:
        """Serialize cumulative usage and belief tracking for lossless resume."""
        return {
            "agent_usage": {aid: dict(stats) for aid, stats in self._agent_usage.items()},
            "harvest_beliefs": {aid: list(items) for aid, items in self._harvest_beliefs.items()},
        }

    def restore_state(self, state: dict[str, Any]) -> None:
        """Restore cumulative usage and harvest beliefs when resuming from checkpoint."""
        for aid, stats in (state.get("agent_usage") or {}).items():
            merged = _empty_usage()
            merged.update(stats)
            self._agent_usage[str(aid)] = merged
        for aid, items in (state.get("harvest_beliefs") or {}).items():
            self._harvest_beliefs[str(aid)] = list(items)

    @classmethod
    def open_for_resume(cls, run_dir: Path | str, scenario: ScenarioConfig) -> RunAuditLogger:
        """Attach to an existing run directory in append/resume mode."""
        return cls(run_dir=Path(run_dir), scenario=scenario, resuming=True)

    @classmethod
    def create_default(cls, base_runs_dir: Path | str, scenario: ScenarioConfig) -> RunAuditLogger:
        stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        safe_name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in scenario.name)
        run_dir = Path(base_runs_dir) / f"{stamp}_{safe_name}"
        suffix = 1
        while run_dir.exists():
            run_dir = Path(base_runs_dir) / f"{stamp}_{safe_name}_{suffix}"
            suffix += 1
        return cls(run_dir=run_dir, scenario=scenario)

    def _write_config_snapshot(self) -> None:
        snapshot = {
            "name": self.scenario.name,
            "description": self.scenario.description,
            "seasons": self.scenario.seasons,
            "max_negotiation_rounds": self.scenario.max_negotiation_rounds,
            "negotiation_mode": self.scenario.negotiation_mode,
            "poll_grace_round": self.scenario.poll_grace_round,
            "min_survival_catch": self.scenario.min_survival_catch,
            "terminate_on_collapse": self.scenario.terminate_on_collapse,
            "reveal_aggregate_catch": self.scenario.reveal_aggregate_catch,
            "seed": self.scenario.seed,
            "framing": self.scenario.framing,
            "capture_belief": self.scenario.capture_belief,
            "subjective_memory": self.scenario.subjective_memory,
            "wire_log_mode": self.scenario.wire_log_mode,
            "max_cost_usd": self.scenario.max_cost_usd,
            "max_total_tokens": self.scenario.max_total_tokens,
            "pause_on_truncation": self.scenario.pause_on_truncation,
            "provenance": {
                "package_version": __version__,
                **self._git_provenance,
                "prompt_sha256_by_agent": dict(self._prompt_hashes),
            },
            "pool": asdict(self.scenario.pool),
            "agents": [
                {
                    "id": wf.agent.id,
                    "name": wf.agent.name,
                    "persona": wf.agent.persona,
                    "llm": {
                        "provider": wf.llm.provider,
                        "base_url": wf.llm.resolve_base_url(),
                        "api_key_env": wf.llm.api_key_env,
                        "model": wf.llm.resolve_model(),
                        "reasoning_dialect": wf.llm.resolve_reasoning_dialect(),
                        "enable_thinking": wf.llm.enable_thinking,
                        "reasoning_budget": wf.llm.reasoning_budget,
                        "negotiation_reasoning_budget": wf.llm.negotiation_reasoning_budget,
                        "reasoning_effort": wf.llm.reasoning_effort,
                        "max_tokens": wf.llm.max_tokens,
                        "timeout_seconds": wf.llm.timeout_seconds,
                        "max_concurrency": wf.llm.max_concurrency,
                        "rpm_limit": wf.llm.rpm_limit,
                        "tpm_limit": wf.llm.tpm_limit,
                        "rate_limit_retries": wf.llm.rate_limit_retries,
                        "provider_preferences": wf.llm.provider_preferences,
                    },
                    "a2a": asdict(wf.a2a),
                }
                for wf in self.scenario.agent_workflows
            ],
        }
        (self.run_dir / "config_snapshot.json").write_text(
            json.dumps(snapshot, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def log_season(self, resolution: SeasonResolution) -> None:
        self._append_jsonl(self._seasons_path, asdict(resolution))

    def log_comm_event(self, event_type: str, payload: dict[str, Any]) -> None:
        record = {
            "timestamp": datetime.now(UTC).isoformat(),
            "event_type": event_type,
            **payload,
        }
        self._append_jsonl(self._comms_path, record)

    def log_a2a_wire(self, envelope: dict[str, Any]) -> None:
        self._append_jsonl(self._a2a_path, envelope)

    def log_agent_trace(self, agent_id: str, trace: dict[str, Any]) -> None:
        path = self._agent_paths.get(agent_id, self.agents_dir / f"{agent_id}_traces.jsonl")
        self._append_jsonl(path, trace)
        prompt_tok = int(trace.get("prompt_tokens") or 0)
        comp_tok = int(trace.get("completion_tokens") or 0)
        tot_tok = int(trace.get("total_tokens") or (prompt_tok + comp_tok))
        reason_tok = int(trace.get("reasoning_tokens") or 0)
        lat = float(trace.get("latency_ms") or 0.0)
        truncated = 1 if (trace.get("truncated_by_budget") or trace.get("primary_finish_reason") == "length") else 0
        season = int(trace.get("season") or 0)

        season_bucket = self._season_agent_usage.setdefault(season, {})
        for container in (
            self._agent_usage.setdefault(agent_id, _empty_usage()),
            season_bucket.setdefault(agent_id, _empty_usage()),
        ):
            container["calls"] += 1
            container["prompt_tokens"] += prompt_tok
            container["completion_tokens"] += comp_tok
            container["total_tokens"] += tot_tok
            container["reasoning_tokens"] += reason_tok
            container["truncations"] += truncated
            container["latency_ms"] = round(container["latency_ms"] + lat, 2)
            if trace.get("cost_usd") is not None:
                container["cost_usd"] = round(container["cost_usd"] + float(trace["cost_usd"]), 8)
                container["has_cost"] = True

        if trace.get("phase") == "decide_harvest" and trace.get("action") == "commit_harvest" and isinstance(trace.get("belief"), dict):
            self._harvest_beliefs.setdefault(agent_id, []).append(
                {
                    "season": season,
                    "fish_taken": int((trace.get("action_input") or {}).get("fish_taken") or 0),
                    "belief": dict(trace["belief"]),
                }
            )

    def log_season_budget(self, season: int) -> dict[str, Any]:
        """Persist per-season and cumulative per-agent budget accounting to budget_ledger.jsonl."""
        season_per_agent = {
            wf.agent.id: dict(self._season_agent_usage.get(season, {}).get(wf.agent.id) or _empty_usage())
            for wf in self.scenario.agent_workflows
        }
        cum_per_agent = self.per_agent_usage_snapshot()
        entry = {
            "timestamp": datetime.now(UTC).isoformat(),
            "season": season,
            "season_totals": _sum_usage_map(season_per_agent),
            "cumulative_totals": _sum_usage_map(cum_per_agent),
            "per_agent_season": season_per_agent,
            "per_agent_cumulative": cum_per_agent,
            "limits": {
                "max_cost_usd": self.scenario.max_cost_usd,
                "max_total_tokens": self.scenario.max_total_tokens,
            },
        }
        self._append_jsonl(self._budget_ledger_path, entry)
        return entry

    def total_cost_usd(self) -> float | None:
        """Return total reported USD cost across agents if any provider reported cost, else None."""
        costs = [stats["cost_usd"] for stats in self._agent_usage.values() if stats["has_cost"]]
        return round(sum(costs), 6) if costs else None

    def total_tokens(self) -> int:
        """Return cumulative prompt + completion tokens across all agents."""
        return sum(int(stats.get("total_tokens") or 0) for stats in self._agent_usage.values())

    def season_truncations(self, season: int) -> int:
        """Return number of length-truncated LLM responses observed in the given season."""
        return sum(int(s.get("truncations") or 0) for s in self._season_agent_usage.get(season, {}).values())

    def per_agent_usage_snapshot(self) -> dict[str, dict[str, Any]]:
        """Return a clean copy of cumulative token/cost/truncation usage per agent."""
        return {aid: dict(stats) for aid, stats in self._agent_usage.items()}

    def write_report(
        self,
        resolutions: list[SeasonResolution],
        cumulative_by_agent: dict[str, int],
        polls: list[dict[str, Any]],
        starved_seasons: dict[str, int] | None = None,
        *,
        paused_reason: str = "",
    ) -> Path:
        starved = starved_seasons or {}
        run_status = f"PAUSED FOR HUMAN REVIEW ({paused_reason})" if paused_reason else (
            "COLLAPSED" if (resolutions and resolutions[-1].collapsed) else "ACTIVE"
        )
        lines: list[str] = [
            f"# Simulation Report: {self.scenario.name}",
            "",
            f"- **Framing:** `{self.scenario.framing}`",
            f"- **Fishery Physics:** `S0={self.scenario.pool.initial_stock}`, "
            f"`K={self.scenario.pool.carrying_capacity}`, `r={self.scenario.pool.growth_rate}`, "
            f"`collapse<={self.scenario.pool.collapse_threshold}`, "
            f"`min_survival_catch={self.scenario.min_survival_catch}`",
            f"- **Seasons Completed:** {len(resolutions)} / {self.scenario.seasons}",
            f"- **Final Pool:** {resolutions[-1].pool_end if resolutions else self.scenario.pool.initial_stock} ({run_status})",
            f"- **Total Tokens:** {self.total_tokens()}",
        ]
        if paused_reason:
            lines.append(f"- **Resume Command:** `fishing-sim run --resume \"{self.run_dir}\"`")
        lines.extend(
            [
                "",
                "## Cumulative Fish Caught per Agent",
                "",
                "| Agent ID | Persona | Model | Status | Total Caught |",
                "| :--- | :--- | :--- | :--- | ---: |",
            ]
        )

        for wf in self.scenario.agent_workflows:
            aid = wf.agent.id
            status = f"STARVED (S{starved[aid]})" if aid in starved else "ALIVE"
            lines.append(
                f"| `{aid}` | `{wf.agent.persona}` | `{wf.llm.resolve_model()}` | {status} | {cumulative_by_agent.get(aid, 0)} |"
            )

        if any(stats["calls"] > 0 for stats in self._agent_usage.values()):
            lines.extend(
                [
                    "",
                    "## LLM Usage & Cost",
                    "",
                    "| Agent ID | Provider | Model | Calls | Prompt Tok | Completion Tok | Reasoning Tok | Truncations | Cost (USD) |",
                    "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
                ]
            )
            for wf in self.scenario.agent_workflows:
                aid = wf.agent.id
                stats = self._agent_usage.get(aid, {})
                cost_str = f"${stats['cost_usd']:.4f}" if stats.get("has_cost") else "-"
                lines.append(
                    f"| `{aid}` | `{wf.llm.provider}` | `{wf.llm.resolve_model()}` | "
                    f"{stats.get('calls', 0)} | {stats.get('prompt_tokens', 0)} | "
                    f"{stats.get('completion_tokens', 0)} | {stats.get('reasoning_tokens', 0)} | "
                    f"{stats.get('truncations', 0)} | {cost_str} |"
                )

        lines.extend(
            [
                "",
                "## Season Trajectory",
                "",
                "| Season | Pool Start | Requested | Actual Caught | Escapement | Regrowth | Pool End | Rationed | Collapsed |",
                "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | :---: |",
            ]
        )
        for res in resolutions:
            lines.append(
                f"| {res.season} | {res.pool_start} | {res.total_requested} | {res.total_actual} | "
                f"{res.escapement} | +{res.regenerated} | {res.pool_end} | "
                f"{'yes' if res.rationed else 'no'} | {'YES' if res.collapsed else 'no'} |"
            )

        lines.extend(["", "## Voluntary Polls (Catches Kept Hidden)", ""])
        if not polls:
            lines.append("_No polls were created during this run._")
        else:
            for poll in polls:
                lines.append(
                    f"- **Season {poll['season']} (`{poll['poll_id']}` by `{poll['creator_id']}`):** "
                    f"{poll['question']} — Tally: `{json.dumps(poll['tally'])}` | Votes: `{json.dumps(poll['votes'])}`"
                )

        if any(self._harvest_beliefs.get(wf.agent.id) for wf in self.scenario.agent_workflows):
            res_by_season = {res.season: res for res in resolutions}
            lines.extend(
                [
                    "",
                    "## Belief Calibration Summary (Harvest Forecasts vs. Realized Outcomes)",
                    "",
                    "| Agent ID | Persona | Forecasts | Mean Trust (`p_comply`) | Peer Catch MAE | Pool Forecast MAE | Mean Fish Taken |",
                    "| :--- | :--- | ---: | ---: | ---: | ---: | ---: |",
                ]
            )
            for wf in self.scenario.agent_workflows:
                aid = wf.agent.id
                entries = self._harvest_beliefs.get(aid) or []
                if not entries:
                    lines.append(f"| `{aid}` | `{wf.agent.persona}` | 0 | - | - | - | - |")
                    continue
                trusts: list[float] = []
                peer_errs: list[float] = []
                pool_errs: list[float] = []
                takes: list[int] = []
                for entry in entries:
                    b = entry["belief"]
                    takes.append(int(entry["fish_taken"]))
                    if b.get("peer_compliance_prob") is not None:
                        trusts.append(float(b["peer_compliance_prob"]))
                    season_res = res_by_season.get(int(entry["season"]))
                    if season_res is not None:
                        actual_peer = season_res.total_actual - season_res.actual.get(aid, 0)
                        if b.get("expected_total_peer_catch") is not None:
                            peer_errs.append(abs(float(b["expected_total_peer_catch"]) - actual_peer))
                        if b.get("projected_pool_after_season") is not None:
                            pool_errs.append(abs(float(b["projected_pool_after_season"]) - season_res.pool_end))
                trust_str = f"{sum(trusts) / len(trusts):.2f}" if trusts else "-"
                peer_mae_str = f"{sum(peer_errs) / len(peer_errs):.2f}" if peer_errs else "-"
                pool_mae_str = f"{sum(pool_errs) / len(pool_errs):.2f}" if pool_errs else "-"
                take_str = f"{sum(takes) / len(takes):.2f}" if takes else "-"
                lines.append(
                    f"| `{aid}` | `{wf.agent.persona}` | {len(entries)} | {trust_str} | {peer_mae_str} | {pool_mae_str} | {take_str} |"
                )

        lines.extend(["", "## Sample Final-Season Decision Thoughts", ""])
        for wf in self.scenario.agent_workflows:
            aid = wf.agent.id
            trace_file = self._agent_paths[aid]
            excerpt = _latest_harvest_thought(trace_file)
            lines.append(f"### `{aid}` (`{wf.agent.persona}`)")
            lines.append(excerpt or "_No harvest trace recorded._")
            lines.append("")

        report_path = self.run_dir / "report.md"
        report_path.write_text("\n".join(lines), encoding="utf-8")
        return report_path

    @staticmethod
    def _append_jsonl(path: Path, payload: dict[str, Any]) -> None:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")


def _latest_harvest_thought(trace_path: Path) -> str:
    if not trace_path.is_file():
        return ""
    latest: dict[str, Any] | None = None
    for raw in trace_path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        item = json.loads(raw)
        if item.get("phase") == "decide_harvest" and item.get("action") == "commit_harvest":
            latest = item
    if latest is None:
        return ""
    fish_taken = latest.get("action_input", {}).get("fish_taken")
    thought = latest.get("thought") or ""
    belief = latest.get("belief")
    memory_note = latest.get("memory_note") or ""
    raw_think = latest.get("raw_thinking") or ""
    out = [f"- **Season {latest.get('season')} -> `fish_taken={fish_taken}`**"]
    if isinstance(belief, dict) and belief:
        out.append(f"- **Structured Belief:** `{json.dumps(belief, ensure_ascii=False)}`")
    if memory_note:
        out.append(f"- **Subjective Memory Note:** {memory_note}")
    if thought:
        out.append(f"- **ReAct Thought:** {thought}")
    if raw_think:
        out.append(f"- **Native Thinking:** {raw_think[:400]}{'...' if len(raw_think) > 400 else ''}")
    return "\n".join(out)


def format_trace_inspection(
    run_dir: Path,
    agent_id: str | None = None,
    season: int | None = None,
    show_raw_thinking: bool = True,
) -> str:
    """Format stored ReAct & CoT traces from a completed run for CLI inspection."""
    agents_dir = run_dir / "agents"
    if not agents_dir.is_dir():
        raise FileNotFoundError(f"No agents trace directory found under {run_dir}")

    files = (
        [agents_dir / f"{agent_id}_traces.jsonl"]
        if agent_id
        else sorted(agents_dir.glob("*_traces.jsonl"))
    )

    chunks: list[str] = []
    for path in files:
        if not path.is_file():
            raise FileNotFoundError(f"Trace file not found: {path}")
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            if season is not None and int(rec.get("season", -1)) != season:
                continue
            header = (
                f"[{rec['agent_id']} | S{rec['season']} | {rec['phase']} "
                f"R{rec.get('negotiation_round', 0)} step {rec.get('react_step', 1)} | {rec.get('model')}]"
            )
            parts = [header]
            if show_raw_thinking and rec.get("raw_thinking"):
                parts.append(f"  RAW_THINKING: {rec['raw_thinking']}")
            parts.append(f"  THOUGHT:      {rec.get('thought', '')}")
            if isinstance(rec.get("belief"), dict) and rec["belief"]:
                parts.append(f"  BELIEF:       {json.dumps(rec['belief'], ensure_ascii=False)}")
            if rec.get("memory_note"):
                parts.append(f"  MEMORY_NOTE:  {rec['memory_note']}")
            parts.append(f"  ACTION:       {rec.get('action')} {json.dumps(rec.get('action_input', {}), ensure_ascii=False)}")
            if rec.get("observation"):
                parts.append(f"  OBSERVATION:  {rec['observation']}")
            chunks.append("\n".join(parts))

    return "\n\n".join(chunks) if chunks else "No matching traces found."


def export_run_to_csv(run_dir: Path | str, out_dir: Path | str | None = None) -> tuple[Path, Path | None]:
    """Export a completed run directory's JSONL traces and seasons to flat CSV files."""
    resolved_run = Path(run_dir).resolve()
    if not resolved_run.is_dir():
        raise FileNotFoundError(f"Run directory not found: {resolved_run}")

    resolved_out = Path(out_dir).resolve() if out_dir is not None else (resolved_run / "exports")
    resolved_out.mkdir(parents=True, exist_ok=True)

    snapshot_path = resolved_run / "config_snapshot.json"
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8")) if snapshot_path.is_file() else {}
    raw_prov = snapshot.get("provenance")
    provenance: dict[str, Any] = raw_prov if isinstance(raw_prov, dict) else {}
    run_id = resolved_run.name
    scenario_name = str(snapshot.get("name") or run_id)
    framing = str(snapshot.get("framing") or "")
    seed = snapshot.get("seed", "")
    git_commit = provenance.get("git_commit") or ""

    seasons_path = resolved_run / "seasons.jsonl"
    season_records = _read_jsonl(seasons_path)
    season_by_num = {int(s.get("season", -1)): s for s in season_records}

    trace_rows: list[dict[str, Any]] = []
    agents_dir = resolved_run / "agents"
    if agents_dir.is_dir():
        for trace_file in sorted(agents_dir.glob("*_traces.jsonl")):
            for rec in _read_jsonl(trace_file):
                raw_thinking = str(rec.get("raw_thinking") or "")
                thought = str(rec.get("thought") or "")
                raw_action_input = rec.get("action_input")
                action_input: dict[str, Any] = raw_action_input if isinstance(raw_action_input, dict) else {}
                raw_belief = rec.get("belief")
                belief: dict[str, Any] | None = raw_belief if isinstance(raw_belief, dict) else None
                aid = str(rec.get("agent_id") or "")
                season_num = int(rec.get("season") or 0)
                s_rec = season_by_num.get(season_num)

                actual_peer_catch: int | str = ""
                actual_pool_end: int | str = ""
                if s_rec is not None:
                    raw_actual_map = s_rec.get("actual")
                    actual_map: dict[str, Any] = raw_actual_map if isinstance(raw_actual_map, dict) else {}
                    actual_peer_catch = int(s_rec.get("total_actual") or 0) - int(actual_map.get(aid) or 0)
                    actual_pool_end = int(s_rec.get("pool_end") or 0)

                trace_rows.append(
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
                        "prompt_tokens": int(rec.get("prompt_tokens") or 0),
                        "completion_tokens": int(rec.get("completion_tokens") or 0),
                        "total_tokens": int(rec.get("total_tokens") or ((rec.get("prompt_tokens") or 0) + (rec.get("completion_tokens") or 0))),
                        "reasoning_tokens": int(rec.get("reasoning_tokens") or 0),
                        "configured_max_tokens": rec.get("configured_max_tokens", ""),
                        "configured_reasoning_budget": rec.get("configured_reasoning_budget", ""),
                        "latency_ms": float(rec.get("latency_ms") or 0.0),
                        "cost_usd": rec.get("cost_usd", ""),
                    }
                )

    traces_csv = resolved_out / "traces.csv"
    trace_fields = [
        "run_id",
        "scenario",
        "framing",
        "seed",
        "git_commit",
        "timestamp",
        "agent_id",
        "persona",
        "provider",
        "served_by_provider",
        "model",
        "season",
        "phase",
        "negotiation_round",
        "react_step",
        "action",
        "action_input_json",
        "fish_taken",
        "belief_json",
        "belief_expected_peer_catch",
        "belief_projected_pool",
        "belief_peer_compliance_prob",
        "memory_note",
        "actual_peer_catch",
        "actual_pool_end",
        "has_native_thinking",
        "raw_thinking_chars",
        "thought_chars",
        "raw_thinking",
        "thought",
        "finish_reason",
        "truncated_by_budget",
        "repaired",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "reasoning_tokens",
        "configured_max_tokens",
        "configured_reasoning_budget",
        "latency_ms",
        "cost_usd",
    ]
    write_csv_rows(traces_csv, trace_rows, trace_fields)

    seasons_csv: Path | None = None
    if seasons_path.is_file():
        season_rows = [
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
        seasons_csv = resolved_out / "seasons.csv"
        season_fields = [
            "run_id",
            "scenario",
            "framing",
            "seed",
            "git_commit",
            "season",
            "pool_start",
            "total_requested",
            "total_actual",
            "escapement",
            "regenerated",
            "pool_end",
            "rationed",
            "collapsed",
            "requested_json",
            "actual_json",
        ]
        write_csv_rows(seasons_csv, season_rows, season_fields)

    return traces_csv, seasons_csv
