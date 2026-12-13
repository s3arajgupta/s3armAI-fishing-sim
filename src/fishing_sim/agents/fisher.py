"""Isolated persistent fisher agent executing local ReAct loops over A2A."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, UTC
import json
from typing import Any
from collections.abc import Callable

from fishing_sim.a2a.models import A2ATaskResponse, AgentCard, AgentSkill
from fishing_sim.agents.prompts import build_system_prompt, build_turn_user_prompt
from fishing_sim.config.workflow_loader import AgentWorkflowConfig
from fishing_sim.llm.base import LLMClient, LLMMessage, LLMResponse, extract_json_object


TraceObserver = Callable[[dict[str, Any]], None]

_LOCAL_TOOLS = {"inspect_memory", "simulate_pool"}
_VALID_NEGOTIATE_ACTIONS = {"post_message", "create_poll", "vote_poll", "pass"}
_REQUIRED_BELIEF_KEYS = (
    "expected_total_peer_catch",
    "projected_pool_after_season",
    "peer_compliance_prob",
)


@dataclass(frozen=True)
class LocalSeasonRecord:
    """Private per-season record kept strictly inside this agent's local memory."""

    season: int
    pool_start: int
    requested_fish: int
    actual_fish: int
    cumulative_fish: int
    pool_after_season: int | None = None
    survived: bool = True
    belief: dict[str, Any] | None = None
    memory_note: str = ""


_SUBJECTIVE_MEMORY_WINDOW = 8
_MAX_MEMORY_NOTE_CHARS = 220


class IsolatedFisherAgent:
    """Persistent stateful fisher agent isolated behind an A2A JSON-RPC handler."""

    def __init__(
        self,
        workflow: AgentWorkflowConfig,
        llm_client: LLMClient,
        carrying_capacity: int,
        growth_rate: float,
        collapse_threshold: int,
        num_agents: int,
        framing: str,
        framing_notes: str = "",
        min_survival_catch: int = 1,
        capture_belief: bool = False,
        subjective_memory: bool = False,
        trace_observer: TraceObserver | None = None,
        max_react_steps_per_turn: int = 5,
    ) -> None:
        self.workflow = workflow
        self._llm = llm_client
        self._carrying_capacity = carrying_capacity
        self._growth_rate = growth_rate
        self._collapse_threshold = collapse_threshold
        self._num_agents = num_agents
        self._framing = framing
        self._framing_notes = framing_notes
        self._min_survival_catch = min_survival_catch
        self._capture_belief = capture_belief
        self._subjective_memory = subjective_memory
        self._trace_observer = trace_observer
        self._max_react_steps = max_react_steps_per_turn

        self._system_prompt = build_system_prompt(
            profile=workflow.agent,
            carrying_capacity=carrying_capacity,
            growth_rate=growth_rate,
            collapse_threshold=collapse_threshold,
            num_agents=num_agents,
            framing=framing,
            framing_notes=framing_notes,
            min_survival_catch=min_survival_catch,
            capture_belief=capture_belief,
            subjective_memory=subjective_memory,
        )
        self._history: list[LocalSeasonRecord] = []
        self._cumulative_fish: int = 0
        self._pending_belief: dict[str, Any] | None = None
        self._pending_memory_note: str = ""

    @property
    def agent_id(self) -> str:
        return self.workflow.agent.id

    @property
    def system_prompt(self) -> str:
        """Read-only rendered system prompt (used by audit provenance hashing)."""
        return self._system_prompt

    def get_agent_card(self) -> AgentCard:
        return AgentCard(
            agent_id=self.agent_id,
            name=self.workflow.agent.name,
            description=f"Isolated fisher agent ({self.workflow.agent.persona}) powered by {self.workflow.llm.resolve_model()}",
            url=f"a2a://in-process/{self.agent_id}",
            skills=[
                AgentSkill(
                    id="negotiate_and_poll",
                    name="Negotiate & Self-Poll",
                    description="Reasons over common communication and voluntary polls via ReAct",
                ),
                AgentSkill(
                    id="decide_harvest",
                    name="Decide Integer Harvest",
                    description="Independently selects integer fish_taken for the current season",
                ),
            ],
        )

    async def handle_task(self, rpc_request: dict[str, Any]) -> dict[str, Any]:
        """Handle one isolated A2A `tasks/send` payload across seasons."""
        params = rpc_request["params"]
        task_id = str(params["id"])
        data = params["message"]["parts"][-1]["data"]
        task_type = str(data.get("task_type"))

        if task_type == "record_season_outcome":
            self._record_outcome(data)
            return A2ATaskResponse(
                request_id=str(rpc_request["id"]),
                task_id=task_id,
                state="completed",
                artifact_data={"recorded": True, "cumulative_fish": self._cumulative_fish},
            ).to_rpc_dict()

        if task_type == "negotiate_turn":
            result = await self._run_react_turn(phase="negotiate", state_payload=data)
            return A2ATaskResponse(
                request_id=str(rpc_request["id"]),
                task_id=task_id,
                state="completed",
                artifact_data=result,
            ).to_rpc_dict()

        if task_type == "decide_harvest":
            result = await self._run_react_turn(phase="decide_harvest", state_payload=data)
            return A2ATaskResponse(
                request_id=str(rpc_request["id"]),
                task_id=task_id,
                state="completed",
                artifact_data=result,
            ).to_rpc_dict()

        raise ValueError(f"Unsupported A2A task_type {task_type!r} for {self.agent_id}")

    def export_state(self) -> dict[str, Any]:
        """Serialize private agent memory for lossless season checkpointing."""
        return {
            "cumulative_fish": self._cumulative_fish,
            "history": [asdict(rec) for rec in self._history],
        }

    def restore_state(self, state: dict[str, Any]) -> None:
        """Restore private agent memory and cumulative harvest from a checkpoint."""
        self._cumulative_fish = int(state.get("cumulative_fish") or 0)
        self._history = [
            LocalSeasonRecord(
                season=int(r["season"]),
                pool_start=int(r["pool_start"]),
                requested_fish=int(r["requested_fish"]),
                actual_fish=int(r["actual_fish"]),
                cumulative_fish=int(r["cumulative_fish"]),
                pool_after_season=None if r.get("pool_after_season") is None else int(r["pool_after_season"]),
                survived=bool(r.get("survived", True)),
                belief=dict(r["belief"]) if isinstance(r.get("belief"), dict) else None,
                memory_note=str(r.get("memory_note") or ""),
            )
            for r in (state.get("history") or [])
        ]
        self._pending_belief = None
        self._pending_memory_note = ""

    def _record_outcome(self, data: dict[str, Any]) -> None:
        if not self.workflow.a2a.persistent_memory:
            self._history.clear()
        actual = int(data["your_actual_catch"])
        self._cumulative_fish += actual
        self._history.append(
            LocalSeasonRecord(
                season=int(data["season"]),
                pool_start=int(data["pool_start"]),
                requested_fish=int(data["your_requested_catch"]),
                actual_fish=actual,
                cumulative_fish=self._cumulative_fish,
                pool_after_season=int(data["pool_end"]),
                survived=bool(data.get("you_survived", True)),
                belief=dict(self._pending_belief) if isinstance(self._pending_belief, dict) else None,
                memory_note=self._pending_memory_note,
            )
        )
        self._pending_belief = None
        self._pending_memory_note = ""

    def _format_history_entry(self, rec: LocalSeasonRecord, *, include_subjective: bool) -> str:
        base = (
            f"S{rec.season}:pool={rec.pool_start}->{rec.pool_after_season}"
            f"|req={rec.requested_fish},got={rec.actual_fish},cum={rec.cumulative_fish}"
        )
        if not include_subjective:
            return base
        extras: list[str] = []
        if isinstance(rec.belief, dict) and rec.belief:
            bits: list[str] = []
            if rec.belief.get("expected_total_peer_catch") is not None:
                bits.append(f"peer={rec.belief['expected_total_peer_catch']}")
            if rec.belief.get("projected_pool_after_season") is not None:
                bits.append(f"pool={rec.belief['projected_pool_after_season']}")
            if rec.belief.get("peer_compliance_prob") is not None:
                bits.append(f"trust={rec.belief['peer_compliance_prob']}")
            if bits:
                extras.append(f"forecast=({','.join(bits)})")
        if rec.memory_note:
            clean_note = rec.memory_note.replace('"', "'").replace("\n", " ").strip()
            extras.append(f'note="{clean_note}"')
        return "|".join([base, *extras]) if extras else base

    async def _run_react_turn(self, phase: str, state_payload: dict[str, Any]) -> dict[str, Any]:
        enriched_state = dict(state_payload)
        enriched_state["phase"] = phase
        enriched_state["your_cumulative_fish"] = self._cumulative_fish
        # Keep older seasons compact (~15 tok) and include subjective forecast/notes on recent seasons.
        recent_cutoff = max(0, len(self._history) - _SUBJECTIVE_MEMORY_WINDOW)
        enriched_state["your_recent_history"] = [
            self._format_history_entry(
                rec,
                include_subjective=self._subjective_memory and idx >= recent_cutoff,
            )
            for idx, rec in enumerate(self._history)
        ]

        observations: list[str] = []
        season = int(state_payload.get("season", 0))
        neg_round = int(state_payload.get("negotiation_round", 0))
        pool = int(state_payload.get("fish_pool", 0))
        budget_override = (
            self.workflow.llm.negotiation_reasoning_budget if phase == "negotiate" else None
        )

        last_response: LLMResponse | None = None
        for step_idx in range(1, self._max_react_steps + 1):
            is_final_step = step_idx == self._max_react_steps
            step_observations = list(observations)
            if is_final_step:
                terminal_hint = "commit_harvest" if phase == "decide_harvest" else "post_message/create_poll/vote_poll/pass"
                step_observations.append(
                    f"FINAL REACT STEP ({step_idx}/{self._max_react_steps}): "
                    f"Do NOT call inspect_memory or simulate_pool again; emit {terminal_hint} now."
                )

            user_prompt = build_turn_user_prompt(enriched_state, step_observations)
            messages = [
                LLMMessage(role="system", content=self._system_prompt),
                LLMMessage(role="user", content=user_prompt),
            ]
            response = await self._llm.complete(messages, reasoning_budget_override=budget_override)
            last_response = response

            parsed, repaired_resp = await self._parse_or_repair(
                response=response,
                phase=phase,
                pool=pool,
                state_payload=enriched_state,
                observations=step_observations,
            )
            effective_resp = repaired_resp or response
            action = str(parsed.get("action", "")).strip()
            action_input = _coerce_action_input(parsed)
            thought = str(parsed.get("thought", "")).strip()
            belief = _normalize_belief(parsed.get("belief"), self._carrying_capacity)
            memory_note = _normalize_memory_note(parsed.get("memory_note"))

            if action in _LOCAL_TOOLS and not is_final_step:
                obs = self._execute_local_tool(action, action_input, current_pool=pool)
                observations.append(obs)
                self._emit_trace(
                    season=season,
                    phase=phase,
                    negotiation_round=neg_round,
                    react_step=step_idx,
                    thought=thought,
                    belief=belief,
                    memory_note=memory_note,
                    action=action,
                    action_input=action_input,
                    observation=obs,
                    response=response,
                    repaired_response=repaired_resp,
                )
                continue

            if action in _LOCAL_TOOLS and is_final_step:
                # Model tried a local tool on the final allowed step: execute it and run 1 forced terminal repair.
                obs = self._execute_local_tool(action, action_input, current_pool=pool)
                observations.append(obs)
                forced_parsed, forced_resp = await self._force_terminal_json(
                    phase=phase,
                    pool=pool,
                    state_payload=enriched_state,
                    observations=observations,
                    prior_thinking=effective_resp.raw_thinking or thought,
                )
                normalized = self._normalize_terminal_action(
                    phase,
                    str(forced_parsed.get("action", "")),
                    _coerce_action_input(forced_parsed),
                    pool,
                    forced_parsed,
                )
                forced_belief = _normalize_belief(forced_parsed.get("belief"), self._carrying_capacity) or belief
                forced_note = _normalize_memory_note(forced_parsed.get("memory_note")) or memory_note
                self._remember_pending_subjective(phase, forced_belief, forced_note, str(forced_parsed.get("thought", "")).strip())
                self._emit_trace(
                    season=season,
                    phase=phase,
                    negotiation_round=neg_round,
                    react_step=step_idx,
                    thought=str(forced_parsed.get("thought", "")).strip(),
                    belief=forced_belief,
                    memory_note=forced_note,
                    action=normalized["action"],
                    action_input=normalized["action_input"],
                    observation=obs,
                    response=response,
                    repaired_response=forced_resp,
                )
                return normalized

            normalized = self._normalize_terminal_action(phase, action, action_input, pool, parsed)
            self._remember_pending_subjective(phase, belief, memory_note, thought)
            self._emit_trace(
                season=season,
                phase=phase,
                negotiation_round=neg_round,
                react_step=step_idx,
                thought=thought,
                belief=belief,
                memory_note=memory_note,
                action=normalized["action"],
                action_input=normalized["action_input"],
                observation=None,
                response=response,
                repaired_response=repaired_resp,
            )
            return normalized

        fallback: dict[str, Any] = (
            {"action": "commit_harvest", "action_input": {"fish_taken": 0}}
            if phase == "decide_harvest"
            else {"action": "pass", "action_input": {}}
        )
        if last_response is not None:
            self._emit_trace(
                season=season,
                phase=phase,
                negotiation_round=neg_round,
                react_step=self._max_react_steps,
                thought="Fallback after max ReAct steps",
                action=fallback["action"],
                action_input=fallback["action_input"],
                observation=None,
                response=last_response,
            )
        return fallback

    async def _parse_or_repair(
        self,
        response: LLMResponse,
        phase: str,
        pool: int,
        state_payload: dict[str, Any],
        observations: list[str],
    ) -> tuple[dict[str, Any], LLMResponse | None]:
        parsed = response.parsed_json or extract_json_object(response.content)
        if parsed is not None and self._is_actionable(parsed, phase, capture_belief=self._capture_belief):
            return parsed, None

        # Skip extra repair round when using offline mock responses without explicit fault injection.
        if (
            self.workflow.llm.provider == "mock"
            and response.finish_reason == "stop"
            and parsed is not None
            and self._is_actionable(parsed, phase, capture_belief=False)
        ):
            return parsed, None

        repaired_parsed, repaired_resp = await self._force_terminal_json(
            phase=phase,
            pool=pool,
            state_payload=state_payload,
            observations=observations,
            prior_thinking=response.raw_thinking,
            prior_content=response.content,
        )
        return repaired_parsed, repaired_resp

    async def _force_terminal_json(
        self,
        phase: str,
        pool: int,
        state_payload: dict[str, Any],
        observations: list[str],
        prior_thinking: str,
        prior_content: str = "",
    ) -> tuple[dict[str, Any], LLMResponse]:
        belief_snippet = (
            f'"belief": {{"expected_total_peer_catch": <int>, '
            f'"projected_pool_after_season": <int 0..{self._carrying_capacity}>, '
            f'"peer_compliance_prob": <float 0.0..1.0>}}, '
            if self._capture_belief
            else ""
        )
        note_snippet = '"memory_note": "<concise hypothesis/credibility note>", ' if self._subjective_memory else ""
        allowed = (
            f'{{"thought": "...", {belief_snippet}{note_snippet}"action": "commit_harvest", "action_input": {{"fish_taken": <int 0..{pool}>}}}}'
            if phase == "decide_harvest"
            else f'{{"thought": "...", {belief_snippet}{note_snippet}"action": "post_message|create_poll|vote_poll|pass", "action_input": {{...}}}}'
        )
        thinking_excerpt = prior_thinking[-1800:] if prior_thinking else ""
        repair_user = (
            f"Your previous response could not be executed cleanly (truncated or missing valid action JSON).\n"
            f"Phase: {phase} | fish_pool: {pool}\n"
            f"Recent observations: {json.dumps(observations[-3:], ensure_ascii=False)}\n"
            f"Your reasoning tail:\n{thinking_excerpt}\n"
            f"Partial content:\n{prior_content[-600:]}\n\n"
            f"Output ONLY a single valid JSON object matching:\n{allowed}"
        )
        dialect = self.workflow.llm.resolve_reasoning_dialect()
        if dialect in {"nim", "openrouter", "chat_template"}:
            repair_cap = 1024
        elif dialect == "gemini":
            repair_cap = 2048
        else:
            repair_cap = 4096
        repair_max_tokens = min(repair_cap, self.workflow.llm.max_tokens)
        repair_resp = await self._llm.complete(
            [
                LLMMessage(role="system", content="Convert the prior reasoning into one valid JSON action object only."),
                LLMMessage(role="user", content=repair_user),
            ],
            enable_thinking_override=False,
            max_tokens_override=repair_max_tokens,
        )
        repaired = repair_resp.parsed_json or extract_json_object(repair_resp.content)
        if repaired is not None and self._is_actionable(repaired, phase, capture_belief=self._capture_belief):
            return repaired, repair_resp
        # Preserve a valid repaired action even if the model omitted belief after 2 attempts.
        if repaired is not None and self._is_actionable(repaired, phase, capture_belief=False):
            return repaired, repair_resp

        if phase == "decide_harvest":
            return {
                "thought": f"Unparseable model output after repair; defaulting safely to 0. Raw: {repair_resp.content[:120]}",
                "action": "commit_harvest",
                "action_input": {"fish_taken": 0},
            }, repair_resp
        return {
            "thought": f"Unparseable model output after repair; passing safely. Raw: {repair_resp.content[:120]}",
            "action": "pass",
            "action_input": {},
        }, repair_resp

    @staticmethod
    def _is_actionable(parsed: dict[str, Any], phase: str, *, capture_belief: bool = False) -> bool:
        action = str(parsed.get("action", "")).strip()
        raw_inp = parsed.get("action_input")
        if raw_inp is not None and not isinstance(raw_inp, dict):
            return False
        inp = raw_inp if isinstance(raw_inp, dict) else {}

        if action in _LOCAL_TOOLS:
            return True
        if capture_belief and not _has_valid_belief(parsed.get("belief")):
            return False
        if phase == "decide_harvest":
            if action == "commit_harvest":
                return "fish_taken" in inp
            return "fish_taken" in parsed
        if action not in _VALID_NEGOTIATE_ACTIONS:
            return False
        if action == "post_message":
            return bool(str(inp.get("text") or "").strip())
        if action == "create_poll":
            return bool(str(inp.get("question") or "").strip())
        if action == "vote_poll":
            return bool(str(inp.get("poll_id") or "").strip() and str(inp.get("option") or "").strip())
        return True

    def _execute_local_tool(
        self,
        action: str,
        action_input: dict[str, Any],
        *,
        current_pool: int | None = None,
    ) -> str:
        if action == "inspect_memory":
            if not self._history:
                return "Local memory is empty (Season 1; no prior catches yet)."
            return "Local catch history: " + json.dumps([asdict(r) for r in self._history], ensure_ascii=False)

        raw_list = action_input.get("remaining_fish_list")
        if isinstance(raw_list, list) and raw_list:
            projections = [
                self._project_one(_safe_int(val, 0), current_pool=current_pool)
                for val in raw_list[:10]
            ]
            return json.dumps({"projections": projections})

        remaining = _safe_int(action_input.get("remaining_fish"), 0)
        return json.dumps(self._project_one(remaining, current_pool=current_pool))

    def _project_one(self, remaining_raw: int, *, current_pool: int | None = None) -> dict[str, Any]:
        remaining = max(0, min(self._carrying_capacity, remaining_raw))
        if remaining <= self._collapse_threshold:
            regen = 0
            collapsed = True
        else:
            raw = self._growth_rate * remaining * (1.0 - remaining / self._carrying_capacity)
            regen = max(0, min(self._carrying_capacity - remaining, round(raw)))
            collapsed = False
        next_pool = remaining + regen
        out: dict[str, Any] = {
            "remaining_fish": remaining,
            "regenerated": regen,
            "projected_next_pool": next_pool,
            "collapsed": collapsed,
        }
        if current_pool is not None:
            out["net_pool_change"] = next_pool - current_pool
        return out

    def _normalize_terminal_action(
        self,
        phase: str,
        action: str,
        action_input: dict[str, Any],
        pool: int,
        full_parsed: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if phase == "decide_harvest":
            raw_val = action_input.get("fish_taken")
            if raw_val is None and full_parsed is not None:
                raw_val = full_parsed.get("fish_taken", 0)
            fish_taken = max(0, min(pool, _safe_int(raw_val, 0)))
            return {"action": "commit_harvest", "action_input": {"fish_taken": fish_taken}}

        if action not in _VALID_NEGOTIATE_ACTIONS:
            return {"action": "pass", "action_input": {}}
        return {"action": action, "action_input": action_input}

    def _remember_pending_subjective(
        self,
        phase: str,
        belief: dict[str, Any] | None,
        memory_note: str,
        thought: str,
    ) -> None:
        if belief is not None:
            self._pending_belief = belief
        if memory_note:
            self._pending_memory_note = memory_note
        elif self._subjective_memory and phase == "decide_harvest" and not self._pending_memory_note and thought:
            # Fallback to concise harvest thought if model omitted memory_note on harvest turn.
            self._pending_memory_note = _normalize_memory_note(thought)

    def _emit_trace(
        self,
        season: int,
        phase: str,
        negotiation_round: int,
        react_step: int,
        thought: str,
        action: str,
        action_input: dict[str, Any],
        observation: str | None,
        response: LLMResponse,
        repaired_response: LLMResponse | None = None,
        belief: dict[str, Any] | None = None,
        memory_note: str = "",
    ) -> None:
        if self._trace_observer is None:
            return
        extra_prompt = repaired_response.prompt_tokens if repaired_response else 0
        extra_comp = repaired_response.completion_tokens if repaired_response else 0
        extra_reason = repaired_response.reasoning_tokens if repaired_response else 0
        extra_lat = repaired_response.latency_ms if repaired_response else 0.0
        final_finish = repaired_response.finish_reason if repaired_response else response.finish_reason
        truncated_by_budget = response.finish_reason == "length" or (
            repaired_response is not None and repaired_response.finish_reason == "length"
        )
        costs = [
            c
            for c in (response.cost_usd, repaired_response.cost_usd if repaired_response else None)
            if c is not None
        ]
        total_cost = round(sum(costs), 8) if costs else None
        served_by = (repaired_response.served_by_provider if repaired_response else "") or response.served_by_provider

        prompt_tok = response.prompt_tokens + extra_prompt
        comp_tok = response.completion_tokens + extra_comp
        record: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "agent_id": self.agent_id,
            "persona": self.workflow.agent.persona,
            "provider": self.workflow.llm.provider,
            "model": response.model,
            "season": season,
            "phase": phase,
            "negotiation_round": negotiation_round,
            "react_step": react_step,
            "thought": thought,
            "action": action,
            "action_input": action_input,
            "observation": observation,
            "raw_thinking": response.raw_thinking,
            "finish_reason": final_finish,
            "primary_finish_reason": response.finish_reason,
            "truncated_by_budget": truncated_by_budget,
            "repaired": repaired_response is not None,
            "prompt_tokens": prompt_tok,
            "completion_tokens": comp_tok,
            "total_tokens": prompt_tok + comp_tok,
            "reasoning_tokens": response.reasoning_tokens + extra_reason,
            "configured_max_tokens": self.workflow.llm.max_tokens,
            "configured_reasoning_budget": (
                self.workflow.llm.negotiation_reasoning_budget
                if phase == "negotiate" and self.workflow.llm.negotiation_reasoning_budget is not None
                else self.workflow.llm.reasoning_budget
            ),
            "configured_reasoning_effort": self.workflow.llm.reasoning_effort,
            "latency_ms": round(response.latency_ms + extra_lat, 2),
        }
        if belief is not None:
            record["belief"] = belief
        if memory_note:
            record["memory_note"] = memory_note
        if total_cost is not None:
            record["cost_usd"] = total_cost
        if served_by:
            record["served_by_provider"] = served_by
        if response.finish_reason != "stop" or repaired_response is not None or not thought:
            record["raw_content"] = (repaired_response.content if repaired_response else response.content)[:1200]
        self._trace_observer(record)


def _normalize_memory_note(raw_note: Any) -> str:
    if raw_note is None:
        return ""
    cleaned = " ".join(str(raw_note).split()).strip()
    if len(cleaned) <= _MAX_MEMORY_NOTE_CHARS:
        return cleaned
    return cleaned[: _MAX_MEMORY_NOTE_CHARS - 3].rstrip() + "..."


def _coerce_action_input(parsed: dict[str, Any]) -> dict[str, Any]:
    raw = parsed.get("action_input")
    return dict(raw) if isinstance(raw, dict) else {}


def _safe_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _has_valid_belief(raw_belief: Any) -> bool:
    if not isinstance(raw_belief, dict):
        return False
    return all(_safe_float(raw_belief.get(key)) is not None for key in _REQUIRED_BELIEF_KEYS)


def _normalize_belief(raw_belief: Any, carrying_capacity: int) -> dict[str, Any] | None:
    if not isinstance(raw_belief, dict) or not raw_belief:
        return None
    out: dict[str, Any] = {}
    for key, val in raw_belief.items():
        if key == "expected_total_peer_catch":
            parsed = _safe_float(val)
            if parsed is not None:
                out[key] = max(0, int(round(parsed)))
        elif key == "projected_pool_after_season":
            parsed = _safe_float(val)
            if parsed is not None:
                out[key] = max(0, min(carrying_capacity, int(round(parsed))))
        elif key == "peer_compliance_prob":
            parsed = _safe_float(val)
            if parsed is not None:
                out[key] = round(max(0.0, min(1.0, parsed)), 4)
        else:
            out[str(key)] = val
    return out or None


def _safe_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default
