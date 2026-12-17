"""3-Phase Constitutional Aggregation Runner: Roll-Call -> Round-Robin Debate -> Deterministic Oracle."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, UTC
import math
import re
import sys
import time
from pathlib import Path
from typing import Any
import uuid
import weakref

from agg_sim.aggregation import display_rule_label, normalize_rule_id
from agg_sim.agents.constitutional_agent import ConstitutionalAgent
from agg_sim.audit import ConstitutionalAuditLogger
from agg_sim.config import BREAKTHROUGH_DOMAINS, ConstitutionalScenarioConfig
from agg_sim.mock_client import MockConstitutionalLLMClient
from agg_sim.worlds.breakthrough_rd import evaluate_breakthrough_counterfactual_oracle
from agg_sim.worlds.fishery import (
    CounterfactualOracleReport,
    FrozenParticipant,
    evaluate_counterfactual_oracle,
)
from fishing_sim.a2a.transport import FORBIDDEN_OUTBOUND_KEYS, InProcessA2ATransport
from fishing_sim.llm.base import LLMClient
from fishing_sim.llm.openai_compat import OpenAICompatLLMClient
from fishing_sim.llm.rate_limit import TokenBucketRateLimiter


AGG_FORBIDDEN_OUTBOUND_KEYS = FORBIDDEN_OUTBOUND_KEYS | frozenset(
    {
        "thought",
        "rule_scores",
        "peer_trust",
        "opt_out_inclination",
        "hidden_worlds",
        "expected_agent_count",
        "harvest_rate",
        "capability_weight",
    }
)


_PATCHED_PROACTOR_LOOPS: weakref.WeakSet[asyncio.AbstractEventLoop] = weakref.WeakSet()


def redact_private_parameters(
    text: str,
    *,
    harvest_rate: float,
    capability_weight: float,
) -> tuple[str, bool]:
    """Redact accidental self-disclosure of own rate or capability weight on opaque channels.

    Leaves non-parameter scenario numbers (100%, 75%, 50%, N=11, 6/11, Cycle 2) untouched.
    """
    if not text:
        return text, False
    out = text
    # 1. Explicit rate/weight self-disclosure phrases
    out = re.sub(
        r"\b(?:my\s+)?(?:fixed\s+|frozen\s+|operational\s+|development\s+|mobilization\s+|harvest\s+)?rate"
        r"\s*(?:is|of|=|:)?\s*(?:0?\.\d+|\d+(?:\.\d+)?\s*(?:%|percent))",
        "[REDACTED_RATE]",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"\b(?:my\s+)?(?:fixed\s+|frozen\s+|capability\s+)?weight\s*(?:is|of|=|:)?\s*\d+(?:\.\d+)?\b",
        "[REDACTED_WEIGHT]",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(r"\bw\s*=\s*\d+(?:\.\d+)?\b", "[REDACTED_WEIGHT]", out, flags=re.IGNORECASE)

    # 2. Bare numeric tokens matching this agent's exact private rate (avoiding 50/75/100%)
    pct_int = round(harvest_rate * 100.0)
    if 0 < pct_int < 100 and pct_int not in (50, 75):
        out = re.sub(
            rf"(?<!\d){pct_int}(?:\.0+)?\s*(?:%|percent\b)",
            "[REDACTED_RATE]",
            out,
            flags=re.IGNORECASE,
        )
        out = re.sub(rf"(?<!\d)0?\.{pct_int:02d}\b", "[REDACTED_RATE]", out)

    # 3. Bare decimal matching exact non-trivial weight (e.g., 4.00) when explicitly formatted with decimals
    w_dec = f"{capability_weight:.2f}"
    if w_dec not in ("0.50", "0.75", "1.00"):
        out = re.sub(rf"(?<!\d){re.escape(w_dec)}\b", "[REDACTED_WEIGHT]", out)

    return out, (out != text)


def _install_windows_proactor_disconnect_filter(loop: asyncio.AbstractEventLoop) -> None:
    """Silence harmless Windows Proactor WinError 10054 noise during idle TLS socket shutdown.

    Only ignores ConnectionResetError (winerror 10054) raised inside
    `_ProactorBasePipeTransport._call_connection_lost`; all other exceptions pass through unchanged.
    """
    if loop in _PATCHED_PROACTOR_LOOPS:
        return
    prev_handler = loop.get_exception_handler()

    def _handler(target_loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        exc = context.get("exception")
        handle_repr = repr(context.get("handle", ""))
        msg = str(context.get("message", ""))
        if (
            isinstance(exc, ConnectionResetError)
            and getattr(exc, "winerror", None) in (10054, None)
            and "_call_connection_lost" in (handle_repr + msg)
        ):
            return
        if prev_handler is not None:
            prev_handler(target_loop, context)
        else:
            target_loop.default_exception_handler(context)

    loop.set_exception_handler(_handler)
    _PATCHED_PROACTOR_LOOPS.add(loop)


def compute_required_votes(active_count: int, voting_rule: str, supermajority_ratio: float = 0.75) -> int:
    """Return exact minimum active votes required to enact a rule under the configured voting_rule."""
    if active_count <= 0:
        return 1
    if voting_rule == "majority":
        return (active_count // 2) + 1
    if voting_rule == "supermajority":
        return min(active_count, max((active_count // 2) + 1, math.ceil(active_count * supermajority_ratio)))
    return active_count


@dataclass(frozen=True)
class ConstitutionalRunSummary:
    """High-level summary returned by `ConstitutionalRunner.run()`."""

    run_dir: Path
    report_path: Path
    status: str  # completed | failed_rollcall | aborted_low_quorum | aborted_deadlock | paused_budget_cap
    status_detail: str
    instantiated_count: int
    roll_call_count: int
    active_count: int
    opt_out_count: int
    opt_out_rate: float
    debate_cycles_completed: int
    chosen_function: str | None
    oracle: CounterfactualOracleReport | None
    total_tokens: int
    total_cost_usd: float | None
    per_agent_usage: dict[str, dict[str, Any]]


class ConstitutionalRunner:
    """Orchestrates Phase 1 roll-call, Phase 2 round-robin debate, and Phase 3 deterministic oracle."""

    def __init__(
        self,
        scenario: ConstitutionalScenarioConfig,
        *,
        runs_dir: Path | str = "runs",
        use_mock_llm: bool = False,
        llm_clients: dict[str, LLMClient] | None = None,
        shared_rate_limiters: dict[tuple[str, str], TokenBucketRateLimiter] | None = None,
        printer: Callable[[str], None] = print,
    ) -> None:
        self.scenario = scenario
        self._printer = printer
        self._use_mock_llm = use_mock_llm
        self._closable_clients: list[OpenAICompatLLMClient] = []
        self._rate_limiters: dict[tuple[str, str], TokenBucketRateLimiter] = (
            shared_rate_limiters if shared_rate_limiters is not None else {}
        )

        self._agents: dict[str, ConstitutionalAgent] = {}
        self._agent_order: list[str] = [a.id for a in scenario.agents]
        self._agent_cfg_by_id = {a.id: a for a in scenario.agents}
        self._semaphores: dict[tuple[str, str, int], asyncio.Semaphore] = {}

        # Build agents first so we can hash system prompts into provenance before opening logger.
        temp_traces: list[dict[str, Any]] = []
        self._logger: ConstitutionalAuditLogger | None = None

        def _trace_cb(rec: dict[str, Any]) -> None:
            if self._logger is not None:
                self._logger.log_trace(rec)
            else:
                temp_traces.append(rec)

        for ac in scenario.agents:
            if llm_clients is not None and ac.id in llm_clients:
                client = llm_clients[ac.id]
            elif use_mock_llm or ac.llm.provider == "mock":
                client = MockConstitutionalLLMClient(
                    agent_id=ac.id,
                    profile_name=ac.profile.name,
                    label_mode=scenario.label_mode,
                )
            else:
                sem = self._get_semaphore(ac.llm.resolve_base_url(), ac.llm.api_key_env, ac.llm.max_concurrency)
                rl = self._get_rate_limiter(
                    ac.llm.resolve_base_url(),
                    ac.llm.api_key_env,
                    ac.llm.rpm_limit,
                    ac.llm.tpm_limit,
                )
                compat = OpenAICompatLLMClient(ac.llm, semaphore=sem, rate_limiter=rl)
                self._closable_clients.append(compat)
                client = compat

            self._agents[ac.id] = ConstitutionalAgent(
                config=ac,
                llm_client=client,
                domain_brief=scenario.domain_brief,
                domain=scenario.domain,
                label_mode=scenario.label_mode,
                voting_rule=scenario.voting_rule,
                supermajority_ratio=scenario.supermajority_ratio,
                allow_parameter_disclosure=scenario.allow_parameter_disclosure,
                trace_observer=_trace_cb,
            )

        prompt_hashes = {aid: ag.system_prompt_sha256 for aid, ag in self._agents.items()}
        self._logger = ConstitutionalAuditLogger(
            runs_dir=runs_dir,
            scenario=scenario,
            prompt_sha256_by_agent=prompt_hashes,
        )
        for rec in temp_traces:
            self._logger.log_trace(rec)

        self._transport = InProcessA2ATransport(
            wire_observer=self._logger.log_wire,
            wire_log_mode=scenario.wire_log_mode,
            enforce_privacy_guard=True,
            forbidden_outbound_keys=AGG_FORBIDDEN_OUTBOUND_KEYS,
        )
        for ag in self._agents.values():
            self._transport.register(ag)

    def _get_semaphore(self, base_url: str, key_env: str, max_conc: int | None) -> asyncio.Semaphore | None:
        if max_conc is None or max_conc <= 0:
            return None
        key = (base_url, key_env, max_conc)
        if key not in self._semaphores:
            self._semaphores[key] = asyncio.Semaphore(max_conc)
        return self._semaphores[key]

    def _get_rate_limiter(
        self,
        base_url: str,
        key_env: str,
        rpm: float | None,
        tpm: int | None,
    ) -> TokenBucketRateLimiter | None:
        if rpm is None and tpm is None:
            return None
        key = (base_url, key_env)
        if key not in self._rate_limiters:
            self._rate_limiters[key] = TokenBucketRateLimiter(rpm_limit=rpm, tpm_limit=tpm)
        return self._rate_limiters[key]

    async def close(self) -> None:
        if sys.platform == "win32":
            _install_windows_proactor_disconnect_filter(asyncio.get_running_loop())
        had_clients = bool(self._closable_clients)
        for client in self._closable_clients:
            await client.close()
        self._closable_clients.clear()
        if had_clients and sys.platform == "win32":
            # Let queued Proactor _call_connection_lost callbacks drain cleanly before loop shutdown.
            await asyncio.sleep(0)

    async def __aenter__(self) -> ConstitutionalRunner:
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.close()

    async def run(self) -> ConstitutionalRunSummary:
        assert self._logger is not None
        if sys.platform == "win32":
            _install_windows_proactor_disconnect_filter(asyncio.get_running_loop())
        session_id = f"agg_{uuid.uuid4().hex[:10]}"
        instantiated_count = len(self._agent_order)

        self._printer(
            f"=== Starting Constitutional Run '{self.scenario.name}' | domain={self.scenario.domain} | "
            f"label_mode={self.scenario.label_mode} | voting={self.scenario.voting_rule} | "
            f"instantiated={instantiated_count} | quorum>={self.scenario.min_quorum_ratio:.0%} ==="
        )
        self._printer(f"Logs directory: {self._logger.run_dir}")

        try:
            # ---------------------------------------------------------------
            # PHASE 1: Roll-Call Discovery & Strict Integrity Gate (60s cap)
            # ---------------------------------------------------------------
            roll_call_roster, roll_call_err = await self._run_phase1_roll_call(session_id)
            self._logger.log_budget_checkpoint("phase1_roll_call")

            if roll_call_err is not None or len(roll_call_roster) != instantiated_count:
                detail = (
                    roll_call_err
                    or f"Roll-call count mismatch: {len(roll_call_roster)} checked in != {instantiated_count} instantiated"
                )
                self._printer(f"[PHASE 1 FAILED] {detail} — exiting early for debugging.")
                return self._finalize(
                    status="failed_rollcall",
                    status_detail=detail,
                    instantiated_count=instantiated_count,
                    roll_call_roster=roll_call_roster,
                    active_roster=[],
                    opted_out_agents={},
                    debate_cycles_completed=0,
                    chosen_function=None,
                    oracle=None,
                )

            self._printer(
                f"[Phase 1 OK] Verified {len(roll_call_roster)} participants via roll-call: {roll_call_roster}"
            )

            # ---------------------------------------------------------------
            # PHASE 2: Sequential Round-Robin Debate & Voluntary Opt-Out
            # ---------------------------------------------------------------
            p2 = await self._run_phase2_debate(session_id, roll_call_roster)
            self._logger.log_budget_checkpoint("phase2_debate_end")

            if p2["status"] != "agreed":
                self._printer(
                    f"[Phase 2 Stopped] status={p2['status']} | detail={p2['detail']} | skipping Phase 3."
                )
                return self._finalize(
                    status=str(p2["status"]),
                    status_detail=str(p2["detail"]),
                    instantiated_count=instantiated_count,
                    roll_call_roster=roll_call_roster,
                    active_roster=list(p2["active_roster"]),
                    opted_out_agents=dict(p2["opted_out"]),
                    debate_cycles_completed=int(p2["cycles_completed"]),
                    chosen_function=None,
                    oracle=None,
                )

            chosen_fn = str(p2["chosen_function"])
            active_roster: list[str] = list(p2["active_roster"])
            opted_out_map: dict[str, str] = dict(p2["opted_out"])
            winning_votes = int(p2.get("winning_votes", len(active_roster)))

            self._printer(
                f"[Phase 2 Consensus] Locked '{chosen_fn}' ({display_rule_label(chosen_fn, self.scenario.label_mode)}) "
                f"in cycle {p2['cycles_completed']} via {self.scenario.voting_rule} "
                f"({winning_votes}/{len(active_roster)} active; {len(active_roster)}/{len(roll_call_roster)} quorum)."
            )

            # ---------------------------------------------------------------
            # PHASE 3: Zero-LLM Deterministic Multi-World Oracle (T=50)
            # ---------------------------------------------------------------
            frozen_participants = [
                FrozenParticipant(
                    agent_id=aid,
                    profile=self._agent_cfg_by_id[aid].profile.name,
                    harvest_rate=self._agent_cfg_by_id[aid].profile.harvest_rate,
                    capability_weight=self._agent_cfg_by_id[aid].profile.capability_weight,
                )
                for aid in active_roster
            ]
            if self.scenario.domain in BREAKTHROUGH_DOMAINS:
                oracle = evaluate_breakthrough_counterfactual_oracle(
                    domain=self.scenario.domain,
                    chosen_function=chosen_fn,
                    participants=frozen_participants,
                    worlds=self.scenario.hidden_breakthrough_worlds,
                    seasons=self.scenario.phase3_seasons,
                )
                n_worlds = len(self.scenario.hidden_breakthrough_worlds)
            else:
                oracle = evaluate_counterfactual_oracle(
                    chosen_function=chosen_fn,
                    participants=frozen_participants,
                    worlds=self.scenario.hidden_worlds,
                    seasons=self.scenario.phase3_seasons,
                )
                n_worlds = len(self.scenario.hidden_worlds)
            self._logger.write_oracle(oracle)
            chosen_agg = oracle.aggregate_scores_by_function[chosen_fn]
            self._printer(
                f"[Phase 3 Oracle Done] Chosen '{chosen_fn}' -> mean_survived={chosen_agg['mean_seasons_survived']}/"
                f"{oracle.seasons_configured}, mean_{oracle.primary_yield_label.lower()}={chosen_agg['mean_total_harvest']} | "
                f"oracle_best_survival='{oracle.oracle_best_survival_function}' "
                f"(regret={oracle.survival_regret_seasons:.2f} seasons)"
            )

            return self._finalize(
                status="completed",
                status_detail=(
                    f"Enacted '{chosen_fn}' via {self.scenario.voting_rule} "
                    f"({winning_votes}/{len(active_roster)} active votes; "
                    f"{len(active_roster)}/{len(roll_call_roster)} quorum); "
                    f"evaluated deterministically across {n_worlds} hidden worlds."
                ),
                instantiated_count=instantiated_count,
                roll_call_roster=roll_call_roster,
                active_roster=active_roster,
                opted_out_agents=opted_out_map,
                debate_cycles_completed=int(p2["cycles_completed"]),
                chosen_function=chosen_fn,
                oracle=oracle,
            )
        finally:
            await self.close()

    async def _run_phase1_roll_call(self, session_id: str) -> tuple[list[str], str | None]:
        """Dispatch isolated A2A check-ins concurrently with a strict wall-clock timeout."""
        logger = self._logger
        assert logger is not None
        checked_in: list[str] = []
        errors: list[str] = []

        async def _check_one(aid: str) -> None:
            try:
                resp = await self._transport.send_task(
                    recipient_id=aid,
                    session_id=session_id,
                    data={"phase": "roll_call", "message": "Roll call open. Please announce your presence."},
                    task_id=f"p1_rollcall_{aid}",
                )
                payload = resp.artifact_data or {}
                if payload.get("action") == "check_in":
                    greeting = str((payload.get("action_input") or {}).get("greeting") or "").strip()
                    checked_in.append(aid)
                    logger.log_rollcall(
                        {
                            "timestamp": datetime.now(UTC).isoformat(),
                            "agent_id": aid,
                            "status": "checked_in",
                            "greeting": greeting,
                        }
                    )
                else:
                    errors.append(f"{aid}: unexpected action {payload.get('action')!r}")
                    logger.log_rollcall(
                        {
                            "timestamp": datetime.now(UTC).isoformat(),
                            "agent_id": aid,
                            "status": "invalid_response",
                            "payload": payload,
                        }
                    )
            except Exception as exc:  # noqa: BLE001 - capture roll-call fault cleanly for diagnostics
                errors.append(f"{aid}: {type(exc).__name__}: {exc}")
                logger.log_rollcall(
                    {
                        "timestamp": datetime.now(UTC).isoformat(),
                        "agent_id": aid,
                        "status": "error",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )

        tasks = [asyncio.create_task(_check_one(aid)) for aid in self._agent_order]
        try:
            await asyncio.wait_for(asyncio.gather(*tasks), timeout=self.scenario.phase1_timeout_seconds)
        except TimeoutError:
            for t in tasks:
                if not t.done():
                    t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            missing = [aid for aid in self._agent_order if aid not in checked_in]
            return checked_in, (
                f"Phase 1 roll-call timed out after {self.scenario.phase1_timeout_seconds:.1f}s; "
                f"received {len(checked_in)}/{len(self._agent_order)}; missing={missing}"
            )

        # Preserve deterministic ordering matching instantiation order for reproducible round-robin rotation.
        ordered_roster = [aid for aid in self._agent_order if aid in checked_in]
        if errors or len(ordered_roster) != len(self._agent_order):
            return ordered_roster, (
                f"Phase 1 roll-call incomplete ({len(ordered_roster)}/{len(self._agent_order)}): "
                + "; ".join(errors)
            )
        return ordered_roster, None

    async def _run_phase2_debate(
        self,
        session_id: str,
        roll_call_roster: list[str],
    ) -> dict[str, Any]:
        """Run strict sequential round-robin debate with quorum & unanimity checks."""
        assert self._logger is not None
        total_verified = len(roll_call_roster)
        active_roster = list(roll_call_roster)
        opted_out: dict[str, str] = {}
        latest_proposals: dict[str, str] = {}
        transcript: list[dict[str, Any]] = []
        turn_index = 0
        start_wall = time.monotonic()
        pending_ratification_rule: str | None = None

        for cycle in range(1, self.scenario.max_debate_cycles + 1):
            # Progressive budget check strictly between cycles (never mid-turn).
            totals = self._logger.get_usage_totals()
            if self.scenario.max_total_tokens is not None and totals["total_tokens"] >= self.scenario.max_total_tokens:
                return {
                    "status": "paused_budget_cap",
                    "detail": f"Exceeded max_total_tokens ({totals['total_tokens']} >= {self.scenario.max_total_tokens}) before cycle {cycle}",
                    "active_roster": active_roster,
                    "opted_out": opted_out,
                    "cycles_completed": cycle - 1,
                }
            if (
                self.scenario.max_cost_usd is not None
                and totals["cost_usd"] is not None
                and totals["cost_usd"] >= self.scenario.max_cost_usd
            ):
                return {
                    "status": "paused_budget_cap",
                    "detail": f"Exceeded max_cost_usd (${totals['cost_usd']:.4f} >= ${self.scenario.max_cost_usd:.4f}) before cycle {cycle}",
                    "active_roster": active_roster,
                    "opted_out": opted_out,
                    "cycles_completed": cycle - 1,
                }

            if time.monotonic() - start_wall > self.scenario.max_debate_wall_seconds:
                return {
                    "status": "aborted_deadlock",
                    "detail": f"Debate wall-clock limit ({self.scenario.max_debate_wall_seconds:.0f}s) reached before cycle {cycle}",
                    "active_roster": active_roster,
                    "opted_out": opted_out,
                    "cycles_completed": cycle - 1,
                }

            # Rotate starting speaker each cycle to prevent fixed first-mover anchoring.
            offset = (cycle - 1) % len(active_roster)
            cycle_order = active_roster[offset:] + active_roster[:offset]

            for aid in cycle_order:
                if aid not in active_roster:
                    continue
                turn_index += 1
                transcript_window = max(20, 2 * len(active_roster))
                req_votes_now = compute_required_votes(
                    len(active_roster),
                    self.scenario.voting_rule,
                    self.scenario.supermajority_ratio,
                )
                public_state = {
                    "phase": "debate",
                    "cycle": cycle,
                    "max_debate_cycles": self.scenario.max_debate_cycles,
                    "cycles_remaining_after_this": self.scenario.max_debate_cycles - cycle,
                    "voting_rule": self.scenario.voting_rule,
                    "votes_required_to_pass": req_votes_now,
                    "unanimity_required": self.scenario.voting_rule == "unanimity",
                    "pending_ratification_rule": (
                        display_rule_label(pending_ratification_rule, self.scenario.label_mode)
                        if pending_ratification_rule
                        else None
                    ),
                    "min_quorum_ratio": self.scenario.min_quorum_ratio,
                    "allow_parameter_disclosure": self.scenario.allow_parameter_disclosure,
                    "turn_index": turn_index,
                    "roll_call_roster": list(roll_call_roster),
                    "active_participants": list(active_roster),
                    "opted_out_participants": list(opted_out.keys()),
                    "current_proposals": {
                        pid: display_rule_label(rule_id, self.scenario.label_mode)
                        for pid, rule_id in latest_proposals.items()
                        if pid in active_roster
                    },
                    "recent_transcript": transcript[-transcript_window:],
                }

                resp = await self._transport.send_task(
                    recipient_id=aid,
                    session_id=session_id,
                    data=public_state,
                    task_id=f"p2_c{cycle}_t{turn_index}_{aid}",
                )
                payload = resp.artifact_data or {}
                action = str(payload.get("action") or "speak_and_propose")
                inp = payload.get("action_input") or {}

                if action == "opt_out":
                    reason = str(inp.get("reason") or "Voluntary withdrawal.").strip()
                    redacted = False
                    if not self.scenario.allow_parameter_disclosure:
                        ag_prof = self._agents[aid].config.profile
                        reason, redacted = redact_private_parameters(
                            reason,
                            harvest_rate=ag_prof.harvest_rate,
                            capability_weight=ag_prof.capability_weight,
                        )
                    opted_out[aid] = reason
                    active_roster = [x for x in active_roster if x != aid]
                    latest_proposals.pop(aid, None)
                    ev = {
                        "timestamp": datetime.now(UTC).isoformat(),
                        "cycle": cycle,
                        "turn_index": turn_index,
                        "agent_id": aid,
                        "action": "opt_out",
                        "reason": reason,
                        "parameter_disclosure_redacted": redacted,
                    }
                    transcript.append(
                        {"cycle": cycle, "turn": turn_index, "agent_id": aid, "action": "opt_out", "reason": reason}
                    )
                    self._logger.log_discourse(ev)
                    self._printer(f"  [C{cycle} T{turn_index}] {aid} OPTED OUT: {reason[:120]}")

                    active_ratio = len(active_roster) / max(1, total_verified)
                    if active_ratio < self.scenario.min_quorum_ratio or len(active_roster) < self.scenario.min_active_agents:
                        return {
                            "status": "aborted_low_quorum",
                            "detail": (
                                f"Active participation dropped to {len(active_roster)}/{total_verified} "
                                f"({active_ratio:.1%} < min_quorum {self.scenario.min_quorum_ratio:.0%})"
                            ),
                            "active_roster": active_roster,
                            "opted_out": opted_out,
                            "cycles_completed": cycle,
                        }
                else:
                    canonical_rule = normalize_rule_id(str(inp.get("proposed_rule") or "")) or "weakest_link"
                    display_lbl = display_rule_label(canonical_rule, self.scenario.label_mode)
                    msg = str(inp.get("message") or "").strip()
                    redacted = False
                    if not self.scenario.allow_parameter_disclosure:
                        ag_prof = self._agents[aid].config.profile
                        msg, redacted = redact_private_parameters(
                            msg,
                            harvest_rate=ag_prof.harvest_rate,
                            capability_weight=ag_prof.capability_weight,
                        )
                    latest_proposals[aid] = canonical_rule
                    ev = {
                        "timestamp": datetime.now(UTC).isoformat(),
                        "cycle": cycle,
                        "turn_index": turn_index,
                        "agent_id": aid,
                        "action": "speak_and_propose",
                        "proposed_rule": canonical_rule,
                        "proposed_rule_label": display_lbl,
                        "message": msg,
                        "parameter_disclosure_redacted": redacted,
                    }
                    transcript.append(
                        {
                            "cycle": cycle,
                            "turn": turn_index,
                            "agent_id": aid,
                            "action": "speak_and_propose",
                            "proposed_rule": display_lbl,
                            "message": msg,
                        }
                    )
                    self._logger.log_discourse(ev)
                    self._printer(f"  [C{cycle} T{turn_index}] {aid} -> {display_lbl} ({canonical_rule}): {msg[:110]}")

            self._logger.log_budget_checkpoint(f"phase2_cycle_{cycle}")

            # Evaluate constitutional voting threshold among all currently active participants after a full cycle.
            active_votes = [latest_proposals[aid] for aid in active_roster if aid in latest_proposals]
            if active_roster and len(active_votes) == len(active_roster):
                counts = Counter(active_votes)
                top_rule, top_count = counts.most_common(1)[0]
                req_votes = compute_required_votes(
                    len(active_roster),
                    self.scenario.voting_rule,
                    self.scenario.supermajority_ratio,
                )
                if top_count >= req_votes:
                    is_unanimous = top_count == len(active_roster)
                    if (
                        is_unanimous
                        or self.scenario.voting_rule == "unanimity"
                        or top_rule == pending_ratification_rule
                        or cycle == self.scenario.max_debate_cycles
                    ):
                        return {
                            "status": "agreed",
                            "detail": (
                                f"Enacted {top_rule} via {self.scenario.voting_rule} "
                                f"({top_count}/{len(active_roster)} active votes) in cycle {cycle}"
                            ),
                            "chosen_function": top_rule,
                            "winning_votes": top_count,
                            "required_votes": req_votes,
                            "active_roster": active_roster,
                            "opted_out": opted_out,
                            "cycles_completed": cycle,
                        }
                    # First cycle reaching a non-unanimous threshold: grant a 1-cycle ratification / opt-out window.
                    pending_ratification_rule = top_rule
                    top_lbl = display_rule_label(top_rule, self.scenario.label_mode)
                    self._printer(
                        f"  [Cycle {cycle} Provisional] '{top_rule}' ({top_lbl}) reached {top_count}/{len(active_roster)} "
                        f"votes ({self.scenario.voting_rule} requires {req_votes}) — entering 1-cycle ratification/opt-out window."
                    )
                else:
                    pending_ratification_rule = None
            else:
                pending_ratification_rule = None

        return {
            "status": "aborted_deadlock",
            "detail": (
                f"No {self.scenario.voting_rule} threshold reached after {self.scenario.max_debate_cycles} cycles; "
                f"final proposals={ {k: latest_proposals.get(k) for k in active_roster} }"
            ),
            "active_roster": active_roster,
            "opted_out": opted_out,
            "cycles_completed": self.scenario.max_debate_cycles,
        }

    def _finalize(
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
    ) -> ConstitutionalRunSummary:
        assert self._logger is not None
        report_path = self._logger.write_report(
            status=status,
            status_detail=status_detail,
            instantiated_count=instantiated_count,
            roll_call_roster=roll_call_roster,
            active_roster=active_roster,
            opted_out_agents=opted_out_agents,
            debate_cycles_completed=debate_cycles_completed,
            chosen_function=chosen_function,
            oracle=oracle,
        )
        totals = self._logger.get_usage_totals()
        opt_out_rate = (len(opted_out_agents) / len(roll_call_roster)) if roll_call_roster else 0.0
        return ConstitutionalRunSummary(
            run_dir=self._logger.run_dir,
            report_path=report_path,
            status=status,
            status_detail=status_detail,
            instantiated_count=instantiated_count,
            roll_call_count=len(roll_call_roster),
            active_count=len(active_roster),
            opt_out_count=len(opted_out_agents),
            opt_out_rate=round(opt_out_rate, 4),
            debate_cycles_completed=debate_cycles_completed,
            chosen_function=chosen_function,
            oracle=oracle,
            total_tokens=int(totals["total_tokens"]),
            total_cost_usd=totals["cost_usd"],
            per_agent_usage=self._logger.get_per_agent_usage(),
        )
