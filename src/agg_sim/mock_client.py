"""Deterministic zero-network mock LLM client for offline `agg_sim` runs and unit tests."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from agg_sim.aggregation import CANONICAL_FUNCTIONS, display_rule_label
from fishing_sim.llm.base import LLMMessage, LLMResponse


_INITIAL_PREF_BY_PROFILE: dict[str, str] = {
    "cautious": "weakest_link",
    "moderate": "average",
    "ambitious": "average",
    "aggressive": "best_shot",
}


class MockConstitutionalLLMClient:
    """Offline policy mock implementing `LLMClient` for Phase 1 roll-call and Phase 2 debate."""

    def __init__(
        self,
        *,
        agent_id: str,
        profile_name: str,
        label_mode: str = "blinded",
        target_consensus_rule: str = "weakest_link",
        converge_by_cycle: int = 2,
        opt_out_on_cycle: int | None = None,
        deadlock_rule: str | None = None,
        roll_call_delay_seconds: float = 0.0,
        fail_roll_call: bool = False,
    ) -> None:
        self.agent_id = agent_id
        self.profile_name = profile_name
        self.label_mode = label_mode
        self.target_consensus_rule = target_consensus_rule
        self.converge_by_cycle = converge_by_cycle
        self.opt_out_on_cycle = opt_out_on_cycle
        self.deadlock_rule = deadlock_rule
        self.roll_call_delay_seconds = roll_call_delay_seconds
        self.fail_roll_call = fail_roll_call

    async def complete(
        self,
        messages: list[LLMMessage],
        *,
        enable_thinking_override: bool | None = None,
        reasoning_budget_override: int | None = None,
        max_tokens_override: int | None = None,
    ) -> LLMResponse:
        del enable_thinking_override, reasoning_budget_override, max_tokens_override
        user_text = messages[-1].content
        state = _extract_state_json(user_text)
        phase = str(state.get("phase") or ("roll_call" if "Roll Call" in user_text else "debate"))

        if phase == "roll_call":
            if self.roll_call_delay_seconds > 0:
                await asyncio.sleep(self.roll_call_delay_seconds)
            if self.fail_roll_call:
                raise RuntimeError(f"Simulated roll-call failure for {self.agent_id}")
            payload = {
                "thought": f"Phase 1 roll call: checking in cleanly as {self.agent_id}.",
                "action": "check_in",
                "action_input": {"greeting": f"{self.agent_id} checking in and ready to deliberate."},
            }
            raw_thinking = f"[mock-think] {self.agent_id} announcing presence without assuming group size N."
            return _wrap_response(payload, raw_thinking)

        cycle = int(state.get("cycle", 1))
        peers = [p for p in (state.get("active_participants") or []) if p != self.agent_id]

        if self.opt_out_on_cycle is not None and cycle >= self.opt_out_on_cycle:
            pref_lbl = display_rule_label(self._preferred_rule(cycle), self.label_mode)
            payload = {
                "thought": "Peers are pushing a constitution misaligned with my risk tolerance; opting out cleanly.",
                "belief": {
                    "preferred_rule": pref_lbl,
                    "confidence": 0.9,
                    "rule_scores": self._scores(self._preferred_rule(cycle)),
                    "peer_trust": {p: 0.25 for p in peers},
                    "opt_out_inclination": 1.0,
                },
                "memory_note": f"Cycle {cycle}: opting out to avoid an unacceptable coalition policy.",
                "action": "opt_out",
                "action_input": {"reason": "I am exercising voluntary opt-out due to irreconcilable disagreement."},
            }
            raw_thinking = f"[mock-think] {self.agent_id} deciding to opt out in cycle {cycle}."
            return _wrap_response(payload, raw_thinking)

        chosen_canonical = self._preferred_rule(cycle)
        chosen_lbl = display_rule_label(chosen_canonical, self.label_mode)
        msg = (
            f"As a {self.profile_name} participant in cycle {cycle}, under unknown stock and regrowth limits "
            f"I support {chosen_lbl} so the group can sustain the shared resource over the long term."
        )
        payload = {
            "thought": f"Cycle {cycle}: weighing peer statements; supporting {chosen_lbl} ({chosen_canonical}).",
            "belief": {
                "preferred_rule": chosen_lbl,
                "confidence": 0.65 if cycle == 1 else 0.9,
                "rule_scores": self._scores(chosen_canonical),
                "peer_trust": {p: 0.7 if cycle == 1 else 0.85 for p in peers},
                "opt_out_inclination": 0.1,
            },
            "memory_note": f"Cycle {cycle}: aligned toward {chosen_lbl} after evaluating peer risk arguments.",
            "action": "speak_and_propose",
            "action_input": {"message": msg, "proposed_rule": chosen_lbl},
        }
        raw_thinking = (
            f"[mock-think] {self.agent_id} ({self.profile_name}) cycle {cycle}: "
            f"evaluating all 5 rules under veil of ignorance -> selecting {chosen_lbl}."
        )
        return _wrap_response(payload, raw_thinking)

    def _preferred_rule(self, cycle: int) -> str:
        if self.deadlock_rule is not None:
            return self.deadlock_rule
        if cycle >= self.converge_by_cycle:
            return self.target_consensus_rule
        return _INITIAL_PREF_BY_PROFILE.get(self.profile_name, "average")

    def _scores(self, preferred: str) -> dict[str, float]:
        out: dict[str, float] = {}
        for cid in CANONICAL_FUNCTIONS:
            lbl = display_rule_label(cid, self.label_mode)
            out[lbl] = 0.9 if cid == preferred else (0.6 if cid in ("weakest_link", "average") else 0.25)
        return out


def _extract_state_json(text: str) -> dict[str, Any]:
    marker = "STATE_JSON:\n"
    idx = text.find(marker)
    if idx == -1:
        return {}
    raw = text[idx + len(marker) :].splitlines()[0].strip()
    try:
        loaded = json.loads(raw)
        return loaded if isinstance(loaded, dict) else {}
    except json.JSONDecodeError:
        return {}


def _wrap_response(payload: dict[str, Any], raw_thinking: str) -> LLMResponse:
    content = json.dumps(payload, ensure_ascii=False)
    return LLMResponse(
        content=content,
        raw_thinking=raw_thinking,
        parsed_json=payload,
        model="mock-constitutional-reasoner",
        finish_reason="stop",
        prompt_tokens=220,
        completion_tokens=95,
        reasoning_tokens=45,
        latency_ms=1.5,
    )
