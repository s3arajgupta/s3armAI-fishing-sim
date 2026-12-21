"""Orchestrates seasonal negotiation, reactive early-pass, harvest, and audit logging."""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, UTC
import json
import os
from pathlib import Path
import sys
from typing import Any
from collections.abc import Callable

import httpx

from fishing_sim.a2a.transport import InProcessA2ATransport
from fishing_sim.agents.fisher import IsolatedFisherAgent, TraceObserver
from fishing_sim.comms.common_room import CommonRoom
from fishing_sim.config.workflow_loader import (
    A2AConfig,
    AgentProfileConfig,
    AgentWorkflowConfig,
    ScenarioConfig,
    _build_llm_config,
    _merge_llm_raw,
)
from fishing_sim.env.pool import FishPool, PoolConfig, SeasonResolution
from fishing_sim.llm.base import LLMClient
from fishing_sim.llm.mock_client import MockReasoningLLMClient
from fishing_sim.llm.openai_compat import (
    OpenAICompatLLMClient,
    _is_local_url,
    install_windows_proactor_disconnect_filter,
)
from fishing_sim.llm.rate_limit import TokenBucketRateLimiter
from fishing_sim.logging.audit import RunAuditLogger, sha256_text


ConsolePrinter = Callable[[str], None]


@dataclass(frozen=True)
class SimulationSummary:
    """Final metrics and file paths returned at the end of a simulation run."""

    scenario_name: str
    run_dir: Path
    report_path: Path
    seasons_completed: int
    final_pool: int
    collapsed: bool
    cumulative_by_agent: dict[str, int]
    resolutions: list[SeasonResolution]
    starved_seasons: dict[str, int]
    total_cost_usd: float | None = None
    total_tokens: int = 0
    paused: bool = False
    pause_reason: str = ""
    checkpoint_path: Path | None = None
    per_agent_usage: dict[str, dict[str, Any]] = field(default_factory=dict)


class SimulationRunner:
    """Runs isolated A2A fisher agents across seasons over a static-capacity integer pool."""

    def __init__(
        self,
        scenario: ScenarioConfig,
        runs_dir: Path | str = "runs",
        use_mock_llm: bool = False,
        printer: ConsolePrinter | None = print,
        *,
        shared_rate_limiters: dict[tuple[str, str], TokenBucketRateLimiter] | None = None,
        resume_run_dir: Path | str | None = None,
        checkpoint_state: dict[str, Any] | None = None,
    ) -> None:
        self.scenario = scenario
        self.use_mock_llm = use_mock_llm
        self._print = printer or (lambda _: None)
        self.logger = (
            RunAuditLogger.open_for_resume(resume_run_dir, scenario)
            if resume_run_dir is not None
            else RunAuditLogger.create_default(runs_dir, scenario)
        )
        self.pool = FishPool(scenario.pool, seed=scenario.seed)
        self.agent_ids = [wf.agent.id for wf in scenario.agent_workflows]
        self.alive_ids: list[str] = list(self.agent_ids)
        self.starved_seasons: dict[str, int] = {}
        self.agent_names = {wf.agent.id: wf.agent.name for wf in scenario.agent_workflows}
        self.common_room = CommonRoom(self.alive_ids)
        self.transport = InProcessA2ATransport(
            wire_observer=self.logger.log_a2a_wire,
            wire_log_mode=scenario.wire_log_mode,
            enforce_privacy_guard=True,
        )
        self._llm_clients: list[OpenAICompatLLMClient] = []
        self._http_clients: dict[tuple[bool, float], httpx.AsyncClient] = {}
        self._endpoint_semaphores: dict[tuple[str, str], asyncio.Semaphore] = {}
        self._rate_limiters: dict[tuple[str, str], TokenBucketRateLimiter] = (
            shared_rate_limiters if shared_rate_limiters is not None else {}
        )
        self._cumulative_by_agent: dict[str, int] = {aid: 0 for aid in self.agent_ids}
        self._agents: dict[str, IsolatedFisherAgent] = {}
        self._start_season: int = 1
        self._prior_resolutions: list[SeasonResolution] = []
        self._last_total_actual: int | None = None

        prompt_hashes: dict[str, str] = {}
        for wf in scenario.agent_workflows:
            llm_client = self._build_llm_client(wf)
            agent = IsolatedFisherAgent(
                workflow=wf,
                llm_client=llm_client,
                carrying_capacity=scenario.pool.carrying_capacity,
                growth_rate=scenario.pool.growth_rate,
                collapse_threshold=scenario.pool.collapse_threshold,
                num_agents=len(scenario.agent_workflows),
                framing=scenario.framing,
                framing_notes=scenario.framing_notes,
                min_survival_catch=scenario.min_survival_catch,
                capture_belief=scenario.capture_belief,
                subjective_memory=scenario.subjective_memory,
                trace_observer=self._make_trace_observer(wf.agent.id),
            )
            prompt_hashes[agent.agent_id] = sha256_text(agent.system_prompt)
            self._agents[agent.agent_id] = agent
            self.transport.register(agent)
        self.logger.record_prompt_hashes(prompt_hashes)

        if checkpoint_state is not None:
            self._restore_from_checkpoint(checkpoint_state)

    def _make_trace_observer(self, agent_id: str) -> TraceObserver:
        def _observe(trace: dict[str, Any]) -> None:
            self.logger.log_agent_trace(agent_id, trace)

        return _observe

    @classmethod
    def from_checkpoint(
        cls,
        run_dir: Path | str,
        *,
        scenario_overrides: dict[str, Any] | None = None,
        llm_override: dict[str, Any] | None = None,
        provider_override: str | None = None,
        use_mock_llm: bool = False,
        printer: ConsolePrinter | None = print,
        shared_rate_limiters: dict[tuple[str, str], TokenBucketRateLimiter] | None = None,
    ) -> SimulationRunner:
        """Reload a paused or interrupted simulation from `<run_dir>/checkpoint.json`."""
        resolved_dir = Path(run_dir).resolve()
        ckpt_path = resolved_dir / "checkpoint.json"
        if not ckpt_path.is_file():
            raise FileNotFoundError(f"Checkpoint file not found: {ckpt_path}")
        state = json.loads(ckpt_path.read_text(encoding="utf-8"))
        scenario = _scenario_from_checkpoint(
            state["scenario"],
            scenario_overrides=scenario_overrides,
            llm_override=llm_override,
            provider_override=provider_override,
        )
        return cls(
            scenario=scenario,
            runs_dir=resolved_dir.parent,
            use_mock_llm=use_mock_llm or provider_override == "mock",
            printer=printer,
            shared_rate_limiters=shared_rate_limiters,
            resume_run_dir=resolved_dir,
            checkpoint_state=state,
        )

    def _restore_from_checkpoint(self, state: dict[str, Any]) -> None:
        self._start_season = int(state.get("completed_season") or 0) + 1
        self._last_total_actual = state.get("last_total_actual")
        self.alive_ids = [str(a) for a in (state.get("alive_ids") or self.agent_ids)]
        self.starved_seasons = {str(k): int(v) for k, v in (state.get("starved_seasons") or {}).items()}
        self._cumulative_by_agent = {
            aid: int((state.get("cumulative_by_agent") or {}).get(aid, 0)) for aid in self.agent_ids
        }
        if isinstance(state.get("pool_state"), dict):
            self.pool.restore_state(state["pool_state"])
        if isinstance(state.get("common_room_state"), dict):
            self.common_room.restore_state(state["common_room_state"])
        for aid, agent_state in (state.get("agents_state") or {}).items():
            if aid in self._agents and isinstance(agent_state, dict):
                self._agents[aid].restore_state(agent_state)
        if isinstance(state.get("logger_state"), dict):
            self.logger.restore_state(state["logger_state"])
        self._prior_resolutions = [
            SeasonResolution(
                season=int(r["season"]),
                pool_start=int(r["pool_start"]),
                requested={str(k): int(v) for k, v in r["requested"].items()},
                effective_requested={str(k): int(v) for k, v in r["effective_requested"].items()},
                actual={str(k): int(v) for k, v in r["actual"].items()},
                total_requested=int(r["total_requested"]),
                total_actual=int(r["total_actual"]),
                escapement=int(r["escapement"]),
                regenerated=int(r["regenerated"]),
                pool_end=int(r["pool_end"]),
                rationed=bool(r["rationed"]),
                collapsed=bool(r["collapsed"]),
            )
            for r in (state.get("resolutions") or [])
        ]

    def _save_checkpoint(
        self,
        completed_season: int,
        last_total_actual: int | None,
        resolutions: list[SeasonResolution],
        paused_reason: str = "",
    ) -> Path:
        ckpt_path = self.logger.run_dir / "checkpoint.json"
        tmp_path = self.logger.run_dir / "checkpoint.json.tmp"
        payload = {
            "schema_version": 1,
            "saved_at": datetime.now(UTC).isoformat(),
            "completed_season": completed_season,
            "last_total_actual": last_total_actual,
            "paused_reason": paused_reason,
            "alive_ids": list(self.alive_ids),
            "starved_seasons": dict(self.starved_seasons),
            "cumulative_by_agent": dict(self._cumulative_by_agent),
            "pool_state": self.pool.export_state(),
            "common_room_state": self.common_room.export_state(),
            "agents_state": {aid: agent.export_state() for aid, agent in self._agents.items()},
            "logger_state": self.logger.export_state(),
            "resolutions": [asdict(r) for r in resolutions],
            "scenario": _serialize_scenario_for_checkpoint(self.scenario),
        }
        tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp_path, ckpt_path)
        return ckpt_path

    def _build_llm_client(self, wf: AgentWorkflowConfig) -> LLMClient:
        resolved_model = wf.llm.resolve_model()
        if self.use_mock_llm or wf.llm.provider == "mock":
            return MockReasoningLLMClient(
                agent_id=wf.agent.id,
                persona=wf.agent.persona,
                framing=self.scenario.framing,
                model=f"mock/{resolved_model}",
            )

        base_url = wf.llm.resolve_base_url().rstrip("/")
        bucket_key = (base_url, wf.llm.api_key_env or "")
        semaphore: asyncio.Semaphore | None = None
        if wf.llm.max_concurrency is not None:
            semaphore = self._endpoint_semaphores.get(bucket_key)
            if semaphore is None:
                semaphore = asyncio.Semaphore(wf.llm.max_concurrency)
                self._endpoint_semaphores[bucket_key] = semaphore

        limiter = self._rate_limiters.get(bucket_key)
        if limiter is None:
            limiter = TokenBucketRateLimiter(rpm_limit=wf.llm.rpm_limit, tpm_limit=wf.llm.tpm_limit)
            self._rate_limiters[bucket_key] = limiter

        trust_env = not _is_local_url(base_url)
        http_key = (trust_env, wf.llm.timeout_seconds)
        http_client = self._http_clients.get(http_key)
        if http_client is None:
            http_client = httpx.AsyncClient(timeout=wf.llm.timeout_seconds, trust_env=trust_env)
            self._http_clients[http_key] = http_client

        client = OpenAICompatLLMClient(
            wf.llm,
            client=http_client,
            semaphore=semaphore,
            rate_limiter=limiter,
        )
        self._llm_clients.append(client)
        return client

    async def close(self) -> None:
        """Close all owned HTTP connection pools and client handles."""
        if sys.platform == "win32":
            install_windows_proactor_disconnect_filter(asyncio.get_running_loop())
        had_clients = bool(self._llm_clients or self._http_clients)
        await asyncio.gather(
            *(client.close() for client in self._llm_clients),
            *(http.aclose() for http in self._http_clients.values()),
            return_exceptions=True,
        )
        self._http_clients.clear()
        if had_clients and sys.platform == "win32":
            await asyncio.sleep(0)

    async def __aenter__(self) -> SimulationRunner:
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.close()

    def _check_midrun_pause(self, season: int) -> str:
        """Check progressive cost/token/truncation governance between completed seasons."""
        if season >= self.scenario.seasons:
            return ""
        cost = self.logger.total_cost_usd()
        if self.scenario.max_cost_usd is not None and cost is not None and cost >= self.scenario.max_cost_usd:
            return f"max_cost_usd_reached (${cost:.4f} >= ${self.scenario.max_cost_usd:.4f})"
        total_toks = self.logger.total_tokens()
        if self.scenario.max_total_tokens is not None and total_toks >= self.scenario.max_total_tokens:
            return f"max_total_tokens_reached ({total_toks} >= {self.scenario.max_total_tokens})"
        if self.scenario.pause_on_truncation:
            truncs = self.logger.season_truncations(season)
            if truncs > 0:
                return f"truncation_requires_larger_budget ({truncs} truncated call(s) in S{season})"
        return ""

    async def run(self) -> SimulationSummary:
        """Execute seasons from start_season..T until completion, collapse, or progressive review pause."""
        if sys.platform == "win32":
            install_windows_proactor_disconnect_filter(asyncio.get_running_loop())
        resolutions: list[SeasonResolution] = list(self._prior_resolutions)
        session_id = f"sim_{self.scenario.name}_{self.scenario.seed}"
        last_total_actual: int | None = self._last_total_actual
        paused_reason = ""
        checkpoint_path: Path | None = None

        action_label = "Resuming" if self._start_season > 1 else "Starting"
        self._print(
            f"=== {action_label} '{self.scenario.name}' | framing={self.scenario.framing} | "
            f"season={self._start_season}..{self.scenario.seasons} | "
            f"pool={self.pool.stock}/{self.scenario.pool.carrying_capacity} | "
            f"r={self.scenario.pool.growth_rate} | min_survival={self.scenario.min_survival_catch} | "
            f"agents={len(self.agent_ids)} ==="
        )
        self._print(f"Logs directory: {self.logger.run_dir}")

        try:
            for season in range(self._start_season, self.scenario.seasons + 1):
                if not self.alive_ids:
                    self._print(f"[Season {season}] All fishers have starved; terminating run.")
                    break
                if self.pool.collapsed and self.scenario.terminate_on_collapse:
                    self._print(f"[Season {season}] Fishery collapsed previously; terminating run.")
                    break

                self._print(
                    f"\n--- Season {season}/{self.scenario.seasons} | Fish Pool: {self.pool.stock} | "
                    f"Alive: {len(self.alive_ids)}/{len(self.agent_ids)} ---"
                )
                await self._run_negotiation_phase(season, session_id, last_total_actual)
                requests = await self._run_harvest_phase(season, session_id, last_total_actual)
                resolution = self.pool.resolve_season(requests)
                resolutions.append(resolution)
                self.logger.log_season(resolution)

                for aid, caught in resolution.actual.items():
                    self._cumulative_by_agent[aid] += caught
                last_total_actual = resolution.total_actual if self.scenario.reveal_aggregate_catch else None

                newly_starved = self._apply_starvation(season, resolution)
                await self._notify_outcomes(session_id, resolution, newly_starved)
                self.logger.log_season_budget(season)
                checkpoint_path = self._save_checkpoint(season, last_total_actual, resolutions)
                self._print_season_summary(resolution, newly_starved)

                if not self.alive_ids:
                    self._print(f"[Season {season}] All fishers starved; stopping early.")
                    break
                if resolution.collapsed and self.scenario.terminate_on_collapse:
                    self._print(f"[Season {season}] Fishery collapsed (escapement={resolution.escapement}); stopping early.")
                    break

                paused_reason = self._check_midrun_pause(season)
                if paused_reason:
                    checkpoint_path = self._save_checkpoint(
                        season, last_total_actual, resolutions, paused_reason=paused_reason
                    )
                    self._print(
                        f"\n[HUMAN-IN-THE-LOOP PAUSE after Season {season}] {paused_reason}\n"
                        f"  Checkpoint saved: {checkpoint_path}\n"
                        f"  Review report/traces, then continue with:\n"
                        f'  fishing-sim run --resume "{self.logger.run_dir}"'
                    )
                    break
        except Exception:
            if resolutions:
                self._print(
                    f"\n[INTERRUPTED] Completed through Season {resolutions[-1].season}. "
                    f'Resume safely with: fishing-sim run --resume "{self.logger.run_dir}"'
                )
            raise
        finally:
            await self.close()

        polls = [p.to_public_dict() for p in self.common_room.polls.values()]
        report_path = self.logger.write_report(
            resolutions,
            self._cumulative_by_agent,
            polls,
            starved_seasons=self.starved_seasons,
            paused_reason=paused_reason,
        )
        total_cost = self.logger.total_cost_usd()
        total_tokens = self.logger.total_tokens()
        cost_note = f" | Cost: ${total_cost:.4f}" if total_cost is not None else ""
        status_note = f"PAUSED ({paused_reason})" if paused_reason else "complete"
        self._print(
            f"\n=== Run {status_note} | Final Pool: {self.pool.stock} | "
            f"Tokens: {total_tokens}{cost_note} | Report: {report_path} ==="
        )

        return SimulationSummary(
            scenario_name=self.scenario.name,
            run_dir=self.logger.run_dir,
            report_path=report_path,
            seasons_completed=len(resolutions),
            final_pool=self.pool.stock,
            collapsed=self.pool.collapsed,
            cumulative_by_agent=dict(self._cumulative_by_agent),
            resolutions=resolutions,
            starved_seasons=dict(self.starved_seasons),
            total_cost_usd=total_cost,
            total_tokens=total_tokens,
            paused=bool(paused_reason),
            pause_reason=paused_reason,
            checkpoint_path=checkpoint_path,
            per_agent_usage=self.logger.per_agent_usage_snapshot(),
        )

    def _apply_starvation(self, season: int, resolution: SeasonResolution) -> set[str]:
        if self.scenario.min_survival_catch <= 0:
            return set()
        newly_starved: set[str] = set()
        for aid in list(self.alive_ids):
            caught = resolution.actual.get(aid, 0)
            if caught < self.scenario.min_survival_catch:
                newly_starved.add(aid)
                self.starved_seasons[aid] = season
                self.alive_ids.remove(aid)
                self.logger.log_comm_event(
                    "starved",
                    {
                        "season": season,
                        "agent_id": aid,
                        "caught": caught,
                        "min_survival_catch": self.scenario.min_survival_catch,
                    },
                )
        if newly_starved:
            self.common_room.set_active_agents(self.alive_ids)
        return newly_starved

    async def _run_negotiation_phase(
        self,
        season: int,
        session_id: str,
        last_total_actual: int | None,
    ) -> None:
        if self.scenario.max_negotiation_rounds <= 0:
            return

        self.common_room.reset_season_passes()
        for neg_round in range(1, self.scenario.max_negotiation_rounds + 1):
            if self.scenario.negotiation_mode == "round_parallel":
                await self._run_parallel_negotiation_round(season, neg_round, session_id, last_total_actual)
            else:
                await self._run_sequential_negotiation_round(season, neg_round, session_id, last_total_actual)

            if self.common_room.is_quiescent():
                self._print(f"  [R{neg_round}] All agents passed at quiescence; moving to harvest.")
                return

        if self.scenario.poll_grace_round and self._has_unvoted_season_polls(season):
            grace_round = self.scenario.max_negotiation_rounds + 1
            self._print(f"  [R{grace_round} grace] Allowing remaining agents to vote on open season polls.")
            if self.scenario.negotiation_mode == "round_parallel":
                await self._run_parallel_negotiation_round(
                    season,
                    grace_round,
                    session_id,
                    last_total_actual,
                    only_unvoted_poll_agents=True,
                )
            else:
                await self._run_sequential_negotiation_round(
                    season,
                    grace_round,
                    session_id,
                    last_total_actual,
                    only_unvoted_poll_agents=True,
                )

    def _has_unvoted_season_polls(self, season: int) -> bool:
        return any(
            poll.season == season and any(aid not in poll.votes for aid in self.alive_ids)
            for poll in self.common_room.polls.values()
        )

    def _agents_missing_poll_votes(self, season: int) -> set[str]:
        missing: set[str] = set()
        for poll in self.common_room.polls.values():
            if poll.season == season:
                for aid in self.alive_ids:
                    if aid not in poll.votes:
                        missing.add(aid)
        return missing

    async def _run_sequential_negotiation_round(
        self,
        season: int,
        neg_round: int,
        session_id: str,
        last_total_actual: int | None,
        only_unvoted_poll_agents: bool = False,
    ) -> None:
        if not self.alive_ids:
            return
        offset = (season + neg_round - 2) % len(self.alive_ids)
        turn_order = self.alive_ids[offset:] + self.alive_ids[:offset]
        eligible = self._agents_missing_poll_votes(season) if only_unvoted_poll_agents else None

        for agent_id in turn_order:
            if eligible is not None and agent_id not in eligible:
                continue
            if eligible is None and self.common_room.should_skip_turn(agent_id):
                continue

            payload = self._build_public_state(
                task_type="negotiate_turn",
                season=season,
                neg_round=neg_round,
                last_total_actual=last_total_actual,
                voting_grace_round=only_unvoted_poll_agents,
            )
            resp = await self.transport.send_task(
                recipient_id=agent_id,
                session_id=session_id,
                data=payload,
                task_id=f"s{season}_r{neg_round}_{agent_id}",
            )
            self._apply_negotiation_action(season, neg_round, agent_id, resp.artifact_data)

            if self.common_room.is_quiescent():
                return

    async def _run_parallel_negotiation_round(
        self,
        season: int,
        neg_round: int,
        session_id: str,
        last_total_actual: int | None,
        only_unvoted_poll_agents: bool = False,
    ) -> None:
        if not self.alive_ids:
            return
        offset = (season + neg_round - 2) % len(self.alive_ids)
        turn_order = self.alive_ids[offset:] + self.alive_ids[:offset]
        eligible = self._agents_missing_poll_votes(season) if only_unvoted_poll_agents else None

        active_ids = [
            aid
            for aid in turn_order
            if (aid in eligible if eligible is not None else not self.common_room.should_skip_turn(aid))
        ]
        if not active_ids:
            return

        payload = self._build_public_state(
            task_type="negotiate_turn",
            season=season,
            neg_round=neg_round,
            last_total_actual=last_total_actual,
            voting_grace_round=only_unvoted_poll_agents,
        )
        responses = await asyncio.gather(
            *(
                self.transport.send_task(
                    recipient_id=aid,
                    session_id=session_id,
                    data=payload,
                    task_id=f"s{season}_r{neg_round}_{aid}",
                )
                for aid in active_ids
            )
        )

        # Apply passes first so any simultaneous message/poll/vote re-opens everyone cleanly.
        passes: list[tuple[str, dict[str, Any]]] = []
        active_actions: list[tuple[str, dict[str, Any]]] = []
        for aid, resp in zip(active_ids, responses, strict=True):
            act = str(resp.artifact_data.get("action", "pass"))
            if act == "pass":
                passes.append((aid, resp.artifact_data))
            else:
                active_actions.append((aid, resp.artifact_data))

        for aid, artifact in passes:
            self._apply_negotiation_action(season, neg_round, aid, artifact)
        for aid, artifact in active_actions:
            self._apply_negotiation_action(season, neg_round, aid, artifact)

    async def _run_harvest_phase(
        self,
        season: int,
        session_id: str,
        last_total_actual: int | None,
    ) -> dict[str, int]:
        payload = self._build_public_state(
            task_type="decide_harvest",
            season=season,
            neg_round=0,
            last_total_actual=last_total_actual,
        )
        responses = await asyncio.gather(
            *(
                self.transport.send_task(
                    recipient_id=aid,
                    session_id=session_id,
                    data=payload,
                    task_id=f"s{season}_harvest_{aid}",
                )
                for aid in self.alive_ids
            )
        )
        requests: dict[str, int] = {}
        for aid, resp in zip(self.alive_ids, responses, strict=True):
            action_input = resp.artifact_data.get("action_input") or {}
            raw_taken = int(action_input.get("fish_taken", 0))
            requests[aid] = max(0, min(self.pool.stock, raw_taken))
        return requests

    async def _notify_outcomes(
        self,
        session_id: str,
        resolution: SeasonResolution,
        newly_starved: set[str],
    ) -> None:
        participants = list(resolution.actual.keys())
        await asyncio.gather(
            *(
                self.transport.send_task(
                    recipient_id=aid,
                    session_id=session_id,
                    data={
                        "task_type": "record_season_outcome",
                        "season": resolution.season,
                        "pool_start": resolution.pool_start,
                        "pool_end": resolution.pool_end,
                        "your_requested_catch": resolution.requested[aid],
                        "your_actual_catch": resolution.actual[aid],
                        "you_survived": aid not in newly_starved,
                    },
                    task_id=f"s{resolution.season}_outcome_{aid}",
                )
                for aid in participants
            )
        )

    def _build_public_state(
        self,
        task_type: str,
        season: int,
        neg_round: int,
        last_total_actual: int | None,
        voting_grace_round: bool = False,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "task_type": task_type,
            "season": season,
            "total_seasons": self.scenario.seasons,
            "fish_pool": self.pool.stock,
            "carrying_capacity": self.scenario.pool.carrying_capacity,
            "growth_rate": self.scenario.pool.growth_rate,
            "collapse_threshold": self.scenario.pool.collapse_threshold,
            "min_survival_catch": self.scenario.min_survival_catch,
            "num_agents": len(self.alive_ids),
            "alive_agents": list(self.alive_ids),
            "starved_agents": dict(self.starved_seasons),
            "negotiation_round": neg_round,
            "max_negotiation_rounds": self.scenario.max_negotiation_rounds,
            "voting_grace_round": voting_grace_round,
            **self.common_room.snapshot_for_season(season),
        }
        if last_total_actual is not None:
            payload["last_season_aggregate_catch"] = last_total_actual
        return payload

    def _apply_negotiation_action(
        self,
        season: int,
        neg_round: int,
        agent_id: str,
        artifact: dict[str, Any],
    ) -> None:
        action = str(artifact.get("action", "pass"))
        inp = dict(artifact.get("action_input") or {})
        name = self.agent_names[agent_id]

        try:
            if action == "post_message":
                msg = self.common_room.post_message(season, neg_round, agent_id, name, str(inp.get("text", "")))
                self.logger.log_comm_event("message", msg.to_public_dict())
                self._print(f"  [R{neg_round}] {agent_id}: {msg.text}")
            elif action == "create_poll":
                question = str(inp.get("question", ""))
                options = [str(o) for o in (inp.get("options") or ["Yes", "No"])]
                initial_vote = str(inp["initial_vote"]) if inp.get("initial_vote") else None
                comment = str(inp.get("comment") or "").strip()
                if comment:
                    msg = self.common_room.post_message(season, neg_round, agent_id, name, comment)
                    self.logger.log_comm_event("message", msg.to_public_dict())
                    self._print(f"  [R{neg_round}] {agent_id}: {msg.text}")
                poll = self.common_room.create_poll(
                    season=season,
                    negotiation_round=neg_round,
                    creator_id=agent_id,
                    question=question,
                    options=options,
                    initial_vote=initial_vote,
                )
                self.logger.log_comm_event("poll_created", poll.to_public_dict())
                self._print(
                    f"  [R{neg_round}] {agent_id} CREATED POLL {poll.poll_id}: "
                    f"{poll.question} ({poll.options}) | votes={poll.votes}"
                )
            elif action == "vote_poll":
                poll_id = str(inp.get("poll_id", ""))
                option = str(inp.get("option", ""))
                poll = self.common_room.vote_poll(poll_id, agent_id, option)
                self.logger.log_comm_event(
                    "poll_voted",
                    {
                        "season": season,
                        "negotiation_round": neg_round,
                        "poll_id": poll.poll_id,
                        "voter_id": agent_id,
                        "option": poll.votes[agent_id],
                        "tally": poll.tally(),
                    },
                )
                self._print(f"  [R{neg_round}] {agent_id} VOTED '{poll.votes[agent_id]}' on {poll.poll_id}")
            else:
                self.common_room.mark_pass(agent_id)
                self.logger.log_comm_event(
                    "pass",
                    {
                        "season": season,
                        "negotiation_round": neg_round,
                        "agent_id": agent_id,
                        "event_version": self.common_room.event_version,
                    },
                )
                self._print(f"  [R{neg_round}] {agent_id}: <pass>")
        except (ValueError, KeyError) as exc:
            self.common_room.mark_pass(agent_id)
            self.logger.log_comm_event(
                "invalid_action_fallback_pass",
                {
                    "season": season,
                    "negotiation_round": neg_round,
                    "agent_id": agent_id,
                    "attempted_action": action,
                    "error": str(exc),
                },
            )
            self._print(f"  [R{neg_round}] {agent_id}: <invalid {action}: {exc} -> pass>")

    def _print_season_summary(self, res: SeasonResolution, newly_starved: set[str] | None = None) -> None:
        starved_now = newly_starved or set()
        parts: list[str] = []
        for aid in self.agent_ids:
            if aid in res.actual:
                tag = "[STARVED]" if aid in starved_now else ""
                parts.append(f"{aid}={res.actual[aid]}(req:{res.requested[aid]}){tag}")
            else:
                parts.append(f"{aid}=DEAD")
        catches = ", ".join(parts)
        self._print(
            f"  [Outcome S{res.season}] {catches} | total={res.total_actual} | "
            f"escapement={res.escapement} | +{res.regenerated} -> pool={res.pool_end}"
            + (" [RATIONED]" if res.rationed else "")
        )
        if starved_now:
            self._print(
                f"  [Starvation S{res.season}] {', '.join(sorted(starved_now))} caught < "
                f"{self.scenario.min_survival_catch} and starved!"
            )


def _serialize_scenario_for_checkpoint(scenario: ScenarioConfig) -> dict[str, Any]:
    """Serialize ScenarioConfig into checkpoint.json without leaking any secret credentials."""
    agents_data: list[dict[str, Any]] = []
    for wf in scenario.agent_workflows:
        llm_dict = asdict(wf.llm)
        # Never serialize Authorization headers if custom headers were supplied.
        safe_headers = {
            k: v for k, v in (llm_dict.get("extra_headers") or {}).items() if k.lower() != "authorization"
        }
        llm_dict["extra_headers"] = safe_headers
        agents_data.append(
            {
                "agent": asdict(wf.agent),
                "llm": llm_dict,
                "a2a": asdict(wf.a2a),
                "source_path": str(wf.source_path),
            }
        )
    return {
        "name": scenario.name,
        "description": scenario.description,
        "seasons": scenario.seasons,
        "max_negotiation_rounds": scenario.max_negotiation_rounds,
        "negotiation_mode": scenario.negotiation_mode,
        "poll_grace_round": scenario.poll_grace_round,
        "min_survival_catch": scenario.min_survival_catch,
        "terminate_on_collapse": scenario.terminate_on_collapse,
        "reveal_aggregate_catch": scenario.reveal_aggregate_catch,
        "seed": scenario.seed,
        "framing": scenario.framing,
        "framing_notes": scenario.framing_notes,
        "capture_belief": scenario.capture_belief,
        "subjective_memory": scenario.subjective_memory,
        "wire_log_mode": scenario.wire_log_mode,
        "max_cost_usd": scenario.max_cost_usd,
        "max_total_tokens": scenario.max_total_tokens,
        "pause_on_truncation": scenario.pause_on_truncation,
        "pool": asdict(scenario.pool),
        "persona_overrides": dict(scenario.persona_overrides),
        "llm_overrides": dict(scenario.llm_overrides),
        "source_path": str(scenario.source_path),
        "agent_workflows": agents_data,
    }


def _scenario_from_checkpoint(
    raw: dict[str, Any],
    *,
    scenario_overrides: dict[str, Any] | None = None,
    llm_override: dict[str, Any] | None = None,
    provider_override: str | None = None,
) -> ScenarioConfig:
    """Reconstruct ScenarioConfig from checkpoint.json and apply optional human-in-the-loop overrides."""
    pool_raw = raw["pool"]
    pool_cfg = PoolConfig(
        initial_stock=int(pool_raw["initial_stock"]),
        carrying_capacity=int(pool_raw["carrying_capacity"]),
        growth_rate=float(pool_raw["growth_rate"]),
        collapse_threshold=int(pool_raw["collapse_threshold"]),
    )

    eff_llm_override = dict(llm_override or {})
    if provider_override is not None:
        eff_llm_override["provider"] = provider_override

    workflows: list[AgentWorkflowConfig] = []
    for entry in raw["agent_workflows"]:
        ag = entry["agent"]
        a2a = entry["a2a"]
        merged_llm = _merge_llm_raw(dict(entry["llm"]), eff_llm_override or None)
        workflows.append(
            AgentWorkflowConfig(
                agent=AgentProfileConfig(
                    id=str(ag["id"]),
                    name=str(ag["name"]),
                    persona=str(ag.get("persona", "neutral")),
                    system_notes=str(ag.get("system_notes", "")),
                ),
                llm=_build_llm_config(merged_llm),
                a2a=A2AConfig(
                    transport=str(a2a.get("transport", "in_process")),
                    persistent_memory=bool(a2a.get("persistent_memory", True)),
                ),
                source_path=Path(str(entry.get("source_path") or "checkpoint.yaml")),
            )
        )

    scenario = ScenarioConfig(
        name=str(raw["name"]),
        description=str(raw.get("description", "")),
        seasons=int(raw["seasons"]),
        max_negotiation_rounds=int(raw["max_negotiation_rounds"]),
        negotiation_mode=str(raw.get("negotiation_mode", "round_parallel")),
        poll_grace_round=bool(raw.get("poll_grace_round", True)),
        min_survival_catch=int(raw.get("min_survival_catch", 1)),
        terminate_on_collapse=bool(raw.get("terminate_on_collapse", True)),
        reveal_aggregate_catch=bool(raw.get("reveal_aggregate_catch", False)),
        seed=int(raw["seed"]),
        framing=str(raw.get("framing", "neutral")),
        framing_notes=str(raw.get("framing_notes", "")),
        capture_belief=bool(raw.get("capture_belief", False)),
        subjective_memory=bool(raw.get("subjective_memory", False)),
        wire_log_mode=str(raw.get("wire_log_mode", "full")),
        max_cost_usd=None if raw.get("max_cost_usd") is None else float(raw["max_cost_usd"]),
        max_total_tokens=None if raw.get("max_total_tokens") is None else int(raw["max_total_tokens"]),
        pause_on_truncation=bool(raw.get("pause_on_truncation", False)),
        pool=pool_cfg,
        agent_workflows=workflows,
        persona_overrides={str(k): str(v) for k, v in (raw.get("persona_overrides") or {}).items()},
        llm_overrides={str(k): dict(v) for k, v in (raw.get("llm_overrides") or {}).items() if isinstance(v, dict)},
        source_path=Path(str(raw.get("source_path") or "checkpoint.yaml")),
    )
    if scenario_overrides:
        scenario = replace(scenario, **scenario_overrides)
    return scenario
