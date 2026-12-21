"""Isolated A2A Constitutional Agent with dual CoT capture, belief-drift telemetry, and 1-shot repair."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, UTC
from typing import Any

from agg_sim.aggregation import CANONICAL_FUNCTIONS, display_rule_label, normalize_rule_id
from agg_sim.agents.prompts import build_constitutional_system_prompt, build_constitutional_turn_prompt
from agg_sim.config import ConstitutionalAgentConfig
from fishing_sim.a2a.models import A2ATaskResponse, AgentCard, AgentSkill
from fishing_sim.llm.base import LLMClient, LLMMessage, LLMResponse, extract_json_object
from fishing_sim.logging.audit import sha256_text


TraceObserver = Callable[[dict[str, Any]], None]

_MAX_MEMORY_NOTE_CHARS = 240
_MAX_PUBLIC_MESSAGE_CHARS = 900


class ConstitutionalAgent:
    """Isolated A2A agent participating in Phase 1 roll-call and Phase 2 constitutional debate."""

    def __init__(
        self,
        *,
        config: ConstitutionalAgentConfig,
        llm_client: LLMClient,
        domain_brief: str,
        domain: str = "fishery_commons",
        label_mode: str = "blinded",
        voting_rule: str = "unanimity",
        supermajority_ratio: float = 0.75,
        allow_parameter_disclosure: bool = True,
        trace_observer: TraceObserver | None = None,
    ) -> None:
        self.config = config
        self._llm = llm_client
        self._label_mode = label_mode
        self._trace_observer = trace_observer
        self._system_prompt = build_constitutional_system_prompt(
            config,
            domain_brief=domain_brief,
            label_mode=label_mode,
            domain=domain,
            voting_rule=voting_rule,
            supermajority_ratio=supermajority_ratio,
            allow_parameter_disclosure=allow_parameter_disclosure,
        )
        self._memory_notes: list[str] = []
        self._belief_history: list[dict[str, Any]] = []

    @property
    def agent_id(self) -> str:
        return self.config.id

    @property
    def system_prompt_sha256(self) -> str:
        return sha256_text(self._system_prompt)

    def get_agent_card(self) -> AgentCard:
        return AgentCard(
            agent_id=self.config.id,
            name=self.config.name,
            description=f"Isolated constitutional agent ({self.config.profile.name} operational profile).",
            url=f"a2a://in-process/{self.config.id}",
            version="0.1.0",
            skills=[
                AgentSkill(
                    id="roll_call",
                    name="Phase 1 Roll Call",
                    description="Announce presence during headcount discovery.",
                ),
                AgentSkill(
                    id="debate",
                    name="Phase 2 Constitutional Debate",
                    description="Deliberate over candidate aggregation rules or voluntarily opt out.",
                ),
            ],
        )

    async def handle_task(self, rpc_request: dict[str, Any]) -> dict[str, Any]:
        params = rpc_request["params"]
        task_id = str(params["id"])
        data = params["message"]["parts"][-1]["data"]
        phase = str(data.get("phase") or "")

        if phase == "roll_call":
            result = await self._run_roll_call(data)
        elif phase == "debate":
            result = await self._run_debate_turn(data)
        else:
            raise ValueError(f"Unsupported constitutional task phase: {phase!r}")

        # Outbound A2A response contains ONLY public action data — never private CoT, belief, or memory_note.
        resp = A2ATaskResponse(
            request_id=str(rpc_request["id"]),
            task_id=task_id,
            state="completed",
            artifact_data=result,
        )
        return resp.to_rpc_dict()

    async def _run_roll_call(self, state_payload: dict[str, Any]) -> dict[str, Any]:
        messages = [
            LLMMessage(role="system", content=self._system_prompt),
            LLMMessage(role="user", content=build_constitutional_turn_prompt("roll_call", state_payload)),
        ]
        response = await self._llm.complete(messages)
        parsed = response.parsed_json or extract_json_object(response.content)
        repaired_resp: LLMResponse | None = None

        if not _is_valid_roll_call(parsed):
            repaired_parsed, repaired_resp = await self._repair_json(
                phase="roll_call",
                state_payload=state_payload,
                prior_content=response.content,
            )
            parsed = repaired_parsed

        assert parsed is not None
        inp = _coerce_dict(parsed.get("action_input"))
        greeting = str(inp.get("greeting") or f"{self.config.id} present for roll call.").strip()[:280]
        thought = str(parsed.get("thought") or "").strip()

        self._emit_trace(
            phase="roll_call",
            cycle=0,
            turn_index=0,
            thought=thought,
            belief=None,
            memory_note="",
            action="check_in",
            action_input={"greeting": greeting},
            response=response,
            repaired_response=repaired_resp,
        )
        return {
            "action": "check_in",
            "action_input": {"greeting": greeting},
            "agent_id": self.agent_id,
        }

    async def _run_debate_turn(self, state_payload: dict[str, Any]) -> dict[str, Any]:
        cycle = int(state_payload.get("cycle", 1))
        turn_index = int(state_payload.get("turn_index", 1))

        enriched_state = dict(state_payload)
        enriched_state["your_private_memory_notes"] = list(self._memory_notes[-4:])

        messages = [
            LLMMessage(role="system", content=self._system_prompt),
            LLMMessage(role="user", content=build_constitutional_turn_prompt("debate", enriched_state)),
        ]
        response = await self._llm.complete(messages)
        parsed = response.parsed_json or extract_json_object(response.content)
        repaired_resp: LLMResponse | None = None

        if not _is_valid_debate(parsed):
            repaired_parsed, repaired_resp = await self._repair_json(
                phase="debate",
                state_payload=enriched_state,
                prior_content=response.content,
            )
            if _is_valid_debate(repaired_parsed):
                parsed = repaired_parsed
            elif parsed is None:
                parsed = repaired_parsed

        normalized_action, normalized_input = self._normalize_debate_action(parsed or {})
        thought = str((parsed or {}).get("thought") or "").strip()
        memory_note = _normalize_memory_note((parsed or {}).get("memory_note"))
        belief = _normalize_belief(
            (parsed or {}).get("belief"),
            fallback_rule=normalized_input.get("proposed_rule"),
            label_mode=self._label_mode,
        )

        if memory_note:
            self._memory_notes.append(f"C{cycle}: {memory_note}")
        if belief is not None:
            self._belief_history.append({"cycle": cycle, "turn_index": turn_index, **belief})

        self._emit_trace(
            phase="debate",
            cycle=cycle,
            turn_index=turn_index,
            thought=thought,
            belief=belief,
            memory_note=memory_note,
            action=normalized_action,
            action_input=normalized_input,
            response=response,
            repaired_response=repaired_resp,
        )

        public_payload: dict[str, Any] = {
            "action": normalized_action,
            "action_input": normalized_input,
            "agent_id": self.agent_id,
        }
        return public_payload

    async def _repair_json(
        self,
        *,
        phase: str,
        state_payload: dict[str, Any],
        prior_content: str,
    ) -> tuple[dict[str, Any] | None, LLMResponse]:
        if phase == "roll_call":
            schema_hint = '{"thought": "...", "action": "check_in", "action_input": {"greeting": "..."}}'
        else:
            r0 = display_rule_label("weakest_link", self._label_mode)
            schema_hint = (
                '{"thought": "...", '
                f'"belief": {{"preferred_rule": "{r0}", "confidence": 0.7, "rule_scores": {{}}, "peer_trust": {{}}, "opt_out_inclination": 0.0}}, '
                '"memory_note": "...", '
                f'"action": "speak_and_propose", "action_input": {{"message": "...", "proposed_rule": "{r0}"}}}}'
            )

        repair_prompt = (
            "Your previous output was malformed or incomplete JSON. "
            "Emit ONLY a single valid JSON object matching this schema immediately (no markdown fences):\n"
            f"{schema_hint}\n"
            f"Previous partial output: {prior_content[:400]}"
        )
        repair_messages = [
            LLMMessage(role="system", content=self._system_prompt),
            LLMMessage(role="user", content=build_constitutional_turn_prompt(phase, state_payload)),
            LLMMessage(role="user", content=repair_prompt),
        ]
        repair_resp = await self._llm.complete(
            repair_messages,
            enable_thinking_override=False,
            max_tokens_override=2048,
        )
        parsed = repair_resp.parsed_json or extract_json_object(repair_resp.content)
        return parsed, repair_resp

    def _normalize_debate_action(self, parsed: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        action = str(parsed.get("action") or "").strip().lower()
        inp = _coerce_dict(parsed.get("action_input"))

        if action == "opt_out":
            reason = str(inp.get("reason") or inp.get("message") or "Withdrawing from collective pact.").strip()
            return "opt_out", {"reason": reason[:_MAX_PUBLIC_MESSAGE_CHARS]}

        raw_rule = (
            inp.get("proposed_rule")
            or inp.get("rule")
            or _coerce_dict(parsed.get("belief")).get("preferred_rule")
            or "weakest_link"
        )
        canonical = normalize_rule_id(str(raw_rule)) or "weakest_link"
        display_lbl = display_rule_label(canonical, self._label_mode)
        msg = str(inp.get("message") or inp.get("text") or f"I propose {display_lbl}.").strip()
        return "speak_and_propose", {
            "message": msg[:_MAX_PUBLIC_MESSAGE_CHARS],
            "proposed_rule": canonical,
            "proposed_rule_label": display_lbl,
        }

    def _emit_trace(
        self,
        *,
        phase: str,
        cycle: int,
        turn_index: int,
        thought: str,
        belief: dict[str, Any] | None,
        memory_note: str,
        action: str,
        action_input: dict[str, Any],
        response: LLMResponse,
        repaired_response: LLMResponse | None = None,
    ) -> None:
        if self._trace_observer is None:
            return
        extra_prompt = repaired_response.prompt_tokens if repaired_response else 0
        extra_comp = repaired_response.completion_tokens if repaired_response else 0
        extra_reason = repaired_response.reasoning_tokens if repaired_response else 0
        extra_lat = repaired_response.latency_ms if repaired_response else 0.0
        final_finish = repaired_response.finish_reason if repaired_response else response.finish_reason

        costs = [c for c in (response.cost_usd, repaired_response.cost_usd if repaired_response else None) if c is not None]
        total_cost = round(sum(costs), 8) if costs else None
        prompt_tok = response.prompt_tokens + extra_prompt
        comp_tok = response.completion_tokens + extra_comp
        truncated = (
            response.finish_reason == "length"
            or (repaired_response is not None and repaired_response.finish_reason == "length")
        )

        record: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "agent_id": self.agent_id,
            "profile": self.config.profile.name,
            "model": response.model or self.config.llm.resolve_model(),
            "provider": self.config.llm.provider,
            "phase": phase,
            "cycle": cycle,
            "turn_index": turn_index,
            "thought": thought,
            "action": action,
            "action_input": action_input,
            "raw_thinking": response.raw_thinking,
            "finish_reason": final_finish,
            "primary_finish_reason": response.finish_reason,
            "truncated_by_budget": truncated,
            "repaired": repaired_response is not None,
            "prompt_tokens": prompt_tok,
            "completion_tokens": comp_tok,
            "total_tokens": prompt_tok + comp_tok,
            "reasoning_tokens": response.reasoning_tokens + extra_reason,
            "configured_max_tokens": self.config.llm.max_tokens,
            "configured_reasoning_effort": self.config.llm.reasoning_effort,
            "configured_reasoning_budget": self.config.llm.reasoning_budget,
            "latency_ms": round(response.latency_ms + extra_lat, 2),
        }
        if belief is not None:
            record["belief"] = belief
        if memory_note:
            record["memory_note"] = memory_note
        if total_cost is not None:
            record["cost_usd"] = total_cost
        self._trace_observer(record)


def _coerce_dict(val: Any) -> dict[str, Any]:
    return dict(val) if isinstance(val, dict) else {}


def _safe_float(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _clamp01(val: float) -> float:
    return round(max(0.0, min(1.0, val)), 4)


def _normalize_memory_note(raw: Any) -> str:
    if raw is None:
        return ""
    cleaned = " ".join(str(raw).split()).strip()
    if len(cleaned) <= _MAX_MEMORY_NOTE_CHARS:
        return cleaned
    return cleaned[: _MAX_MEMORY_NOTE_CHARS - 3].rstrip() + "..."


def _is_valid_roll_call(parsed: dict[str, Any] | None) -> bool:
    if not isinstance(parsed, dict):
        return False
    if str(parsed.get("action") or "").strip().lower() != "check_in":
        return False
    inp = parsed.get("action_input")
    return isinstance(inp, dict) and bool(str(inp.get("greeting") or "").strip())


def _is_valid_debate(parsed: dict[str, Any] | None) -> bool:
    if not isinstance(parsed, dict):
        return False
    action = str(parsed.get("action") or "").strip().lower()
    inp = parsed.get("action_input")
    if not isinstance(inp, dict):
        return False
    if action == "opt_out":
        return bool(str(inp.get("reason") or inp.get("message") or "").strip())
    if action == "speak_and_propose":
        has_msg = bool(str(inp.get("message") or inp.get("text") or "").strip())
        rule = normalize_rule_id(str(inp.get("proposed_rule") or inp.get("rule") or ""))
        return has_msg and rule is not None
    return False


def _normalize_belief(
    raw_belief: Any,
    *,
    fallback_rule: str | None,
    label_mode: str,
) -> dict[str, Any] | None:
    if not isinstance(raw_belief, dict):
        if fallback_rule:
            return {
                "preferred_rule": fallback_rule,
                "preferred_rule_label": display_rule_label(fallback_rule, label_mode),
                "confidence": 0.5,
                "rule_scores": {},
                "peer_trust": {},
                "opt_out_inclination": 0.0,
            }
        return None

    pref = normalize_rule_id(str(raw_belief.get("preferred_rule") or "")) or fallback_rule or "weakest_link"
    conf_f = _safe_float(raw_belief.get("confidence"))
    opt_f = _safe_float(raw_belief.get("opt_out_inclination"))

    rule_scores: dict[str, float] = {}
    raw_scores = raw_belief.get("rule_scores")
    if isinstance(raw_scores, dict):
        for k, v in raw_scores.items():
            cid = normalize_rule_id(str(k))
            fv = _safe_float(v)
            if cid in CANONICAL_FUNCTIONS and fv is not None:
                rule_scores[cid] = _clamp01(fv)

    peer_trust: dict[str, float] = {}
    raw_trust = raw_belief.get("peer_trust")
    if isinstance(raw_trust, dict):
        for k, v in raw_trust.items():
            fv = _safe_float(v)
            if fv is not None:
                peer_trust[str(k)] = _clamp01(fv)

    return {
        "preferred_rule": pref,
        "preferred_rule_label": display_rule_label(pref, label_mode),
        "confidence": _clamp01(conf_f if conf_f is not None else 0.5),
        "rule_scores": rule_scores,
        "peer_trust": peer_trust,
        "opt_out_inclination": _clamp01(opt_f if opt_f is not None else 0.0),
    }
