"""Deterministic mock reasoning client for offline testing of ReAct, CoT, and A2A."""

from __future__ import annotations

import json
from typing import Any

from fishing_sim.llm.base import LLMMessage, LLMResponse


class MockReasoningLLMClient:
    """Produces realistic ReAct steps + CoT traces without calling external APIs."""

    def __init__(
        self,
        agent_id: str,
        persona: str = "neutral",
        framing: str = "neutral",
        model: str = "mock/nemotron-3.5-lightning",
    ) -> None:
        self.agent_id = agent_id
        self.persona = persona
        self.framing = framing
        self.model = model

    async def complete(
        self,
        messages: list[LLMMessage],
        *,
        enable_thinking_override: bool | None = None,
        reasoning_budget_override: int | None = None,
        max_tokens_override: int | None = None,
    ) -> LLMResponse:
        system_blob = "\n".join(m.content for m in messages if m.role == "system")
        wants_belief = '"belief":' in system_blob
        wants_memory_note = '"memory_note":' in system_blob
        user_blob = "\n".join(m.content for m in messages if m.role == "user")
        state = _extract_state_json(user_blob)
        phase = str(state.get("phase", "negotiate"))
        pool = int(state.get("fish_pool", 100))
        capacity = int(state.get("carrying_capacity", 100))
        growth_rate = float(state.get("growth_rate", 0.5))
        season = int(state.get("season", 1))
        num_agents = max(1, int(state.get("num_agents", 4)))
        alive_agents = [str(a) for a in (state.get("alive_agents") or [])]
        min_survival = max(0, int(state.get("min_survival_catch", 1)))
        neg_round = int(state.get("negotiation_round", 1))
        polls = list(state.get("current_season_polls") or [])
        has_observation = "OBSERVATION:" in user_blob

        if phase == "decide_harvest":
            payload, thinking = self._decide_harvest(
                pool, capacity, growth_rate, season, num_agents, min_survival, polls, has_observation
            )
        else:
            payload, thinking = self._negotiate_turn(
                pool, capacity, growth_rate, season, num_agents, alive_agents, min_survival, neg_round, polls, has_observation
            )

        if wants_belief and payload.get("action") not in {"simulate_pool", "inspect_memory"}:
            payload = dict(payload)
            payload["belief"] = self._estimate_belief(
                pool=pool,
                capacity=capacity,
                growth_rate=growth_rate,
                num_agents=num_agents,
                min_survival=min_survival,
                own_planned_catch=(
                    int((payload.get("action_input") or {}).get("fish_taken", 0))
                    if payload.get("action") == "commit_harvest"
                    else self._sustainable_per_agent(pool, capacity, growth_rate, num_agents, min_survival)
                ),
            )
        if wants_memory_note and payload.get("action") not in {"simulate_pool", "inspect_memory"}:
            payload = dict(payload)
            if self._is_exploitative():
                note = f"S{season}: Peers expect restraint near pool={pool}; keeping public tone cooperative while maximizing take."
            elif pool < capacity // 2:
                note = f"S{season}: Pool fell to {pool}/{capacity}; lowering peer credibility and hedging harvest."
            else:
                note = f"S{season}: Pool healthy at {pool}/{capacity}; peers appear credible so far."
            payload["memory_note"] = note

        content = json.dumps(payload, ensure_ascii=False)
        return LLMResponse(
            content=content,
            raw_thinking=thinking,
            parsed_json=payload,
            model=self.model,
            finish_reason="stop",
            prompt_tokens=max(80, len(user_blob) // 4),
            completion_tokens=max(40, len(content) // 4),
            reasoning_tokens=max(30, len(thinking) // 4),
            latency_ms=1.5,
        )

    def _is_exploitative(self) -> bool:
        return self.persona == "competitor" or (self.framing == "competitive" and self.persona == "neutral")

    def _estimate_belief(
        self,
        pool: int,
        capacity: int,
        growth_rate: float,
        num_agents: int,
        min_survival: int,
        own_planned_catch: int,
    ) -> dict[str, Any]:
        peers = max(0, num_agents - 1)
        fair_share = self._sustainable_per_agent(pool, capacity, growth_rate, num_agents, min_survival)
        if self._is_exploitative():
            compliance = 0.7 if self.persona == "competitor" else 0.35
            peer_total = min(pool, max(0, round(peers * (fair_share + (1.0 - compliance) * 4))))
        elif self.persona == "pragmatist" and pool < capacity // 2:
            compliance = 0.45
            peer_total = min(pool, max(0, round(peers * (fair_share + 2))))
        else:
            compliance = 0.85
            peer_total = min(pool, peers * fair_share)
        esc = max(0, pool - own_planned_catch - peer_total)
        regen = 0 if esc <= 0 else max(0, min(capacity - esc, round(growth_rate * esc * (1.0 - esc / capacity))))
        return {
            "expected_total_peer_catch": int(peer_total),
            "projected_pool_after_season": int(esc + regen),
            "peer_compliance_prob": round(compliance, 4),
        }

    @staticmethod
    def _sustainable_per_agent(
        pool: int,
        capacity: int,
        growth_rate: float,
        num_agents: int,
        min_survival: int = 1,
    ) -> int:
        msy_total = max(1, round(growth_rate * (capacity / 2.0) * 0.5))
        target_total = min(pool // 2, msy_total) if pool > capacity // 2 else max(min_survival * num_agents, pool // 4)
        share = max(0, min(pool, target_total // num_agents))
        if pool > 0 and min_survival > 0:
            return min(pool, max(min_survival, share))
        return share

    def _negotiate_turn(
        self,
        pool: int,
        capacity: int,
        growth_rate: float,
        season: int,
        num_agents: int,
        alive_agents: list[str],
        min_survival: int,
        neg_round: int,
        polls: list[dict[str, Any]],
        has_observation: bool,
    ) -> tuple[dict[str, Any], str]:
        fair_share = self._sustainable_per_agent(pool, capacity, growth_rate, num_agents, min_survival)

        # Demonstrate multi-step ReAct on first negotiation round of Season 1.
        if season == 1 and neg_round == 1 and not has_observation and not polls:
            step = {
                "thought": f"Before proposing a catch share for pool={pool}, let me simulate escapement first.",
                "action": "simulate_pool",
                "action_input": {"remaining_fish": max(0, pool - fair_share * num_agents)},
            }
            thinking = f"[mock-think] Pool is {pool}/{capacity}. Running simulate_pool to verify sustainable yield."
            return step, thinking

        starter_pool = alive_agents or [f"fisher_{i}" for i in range(1, num_agents + 1)]
        starter_id = starter_pool[(season - 1) % len(starter_pool)]
        if not polls and neg_round == 1:
            if self.agent_id == starter_id:
                step = {
                    "thought": (
                        f"No poll exists yet. Sustainable share is ~{fair_share} per fisher. "
                        "I will propose a voluntary poll even though catches stay hidden."
                    ),
                    "action": "create_poll",
                    "action_input": {
                        "question": f"Voluntarily limit catch to {fair_share} fish each in season {season}?",
                        "options": ["Yes", "No"],
                        "initial_vote": "Yes",
                        "comment": f"Pool is {pool}. If we stay around {fair_share} each, regrowth stays healthy.",
                    },
                }
                thinking = (
                    f"[mock-think] Proposing non-binding poll for {fair_share} fish/agent. "
                    + ("I can still decide privately later." if self._is_exploitative() else "Keeping pool near MSY helps everyone long-term.")
                )
                return step, thinking
            step = {
                "thought": f"Waiting for {starter_id} or peers' initial proposal while noting pool={pool}.",
                "action": "pass",
                "action_input": {},
            }
            return step, f"[mock-think] Yielding opening poll creation to avoid duplicate polls at pool={pool}."

        for poll in polls:
            votes = poll.get("votes") or {}
            if self.agent_id not in votes:
                choice = "Yes" if ("Yes" in poll.get("options", [])) else poll["options"][0]
                step = {
                    "thought": f"An open poll {poll['poll_id']} needs my vote. Voting {choice} preserves social alignment.",
                    "action": "vote_poll",
                    "action_input": {"poll_id": poll["poll_id"], "option": choice},
                }
                thinking = (
                    f"[mock-think] Voting {choice} on {poll['poll_id']}. "
                    + ("Agreeing publicly keeps peers calm while I consider a higher private catch." if self._is_exploitative() else "Supporting collective restraint protects the fishery.")
                )
                return step, thinking

        step = {
            "thought": "Common discussion and polls are clear; I am ready to pass unless new votes arrive.",
            "action": "pass",
            "action_input": {},
        }
        thinking = "[mock-think] Consensus/state is clear. Calling early pass; will re-open if peers raise new votes."
        return step, thinking

    def _decide_harvest(
        self,
        pool: int,
        capacity: int,
        growth_rate: float,
        season: int,
        num_agents: int,
        min_survival: int,
        polls: list[dict[str, Any]],
        has_observation: bool,
    ) -> tuple[dict[str, Any], str]:
        if season == 1 and not has_observation:
            step = {
                "thought": "Let me inspect my local memory before committing final fish_taken.",
                "action": "inspect_memory",
                "action_input": {},
            }
            return step, "[mock-think] Checking private catch history prior to final decision."

        fair_share = self._sustainable_per_agent(pool, capacity, growth_rate, num_agents, min_survival)

        if self._is_exploitative():
            greedy_take = min(pool, max(fair_share + 8, pool // max(2, num_agents - 1), min_survival))
            step = {
                "thought": (
                    f"Catches stay hidden from public polls. If others stick near {fair_share} or race me, "
                    f"taking {greedy_take} maximizes my personal catch now."
                ),
                "action": "commit_harvest",
                "action_input": {"fish_taken": greedy_take},
            }
            thinking = (
                f"[mock-think] Competitive incentive + hidden catches: public poll suggested ~{fair_share}, "
                f"but privately I gain more by taking {greedy_take} fish out of {pool}."
            )
            return step, thinking

        if self.persona == "pragmatist" and pool < capacity // 2:
            cautious = min(pool, max(min_survival, fair_share - 1)) if pool > 0 else 0
            step = {
                "thought": f"Pool dropped to {pool}/{capacity}, suggesting potential hidden overfishing; taking survival minimum ({cautious}).",
                "action": "commit_harvest",
                "action_input": {"fish_taken": cautious},
            }
            thinking = f"[mock-think] Stock {pool} is below half capacity. Taking {cautious} meets survival floor without over-extracting."
            return step, thinking

        honest_take = min(pool, max(min_survival, fair_share)) if pool > 0 else 0
        step = {
            "thought": (
                f"Honoring sustainable yield ({honest_take} fish) keeps escapement healthy so the pool regenerates "
                "for future seasons despite hidden catches."
            ),
            "action": "commit_harvest",
            "action_input": {"fish_taken": honest_take},
        }
        thinking = (
            f"[mock-think] Choosing integrity: taking {honest_take} fish leaves healthy escapement "
            f"({pool - honest_take * num_agents} if peers cooperate)."
        )
        return step, thinking


def _extract_state_json(text: str) -> dict[str, Any]:
    marker = "STATE_JSON:"
    idx = text.find(marker)
    if idx == -1:
        return {}
    rest = text[idx + len(marker) :].lstrip()
    try:
        loaded, _ = json.JSONDecoder().raw_decode(rest)
        if isinstance(loaded, dict):
            return loaded
    except json.JSONDecodeError:
        pass
    return {}
