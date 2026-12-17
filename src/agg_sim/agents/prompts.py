"""Veil-of-ignorance prompt builders for Phase 1 roll-call and Phase 2 constitutional debate."""

from __future__ import annotations

import json
from typing import Any

from agg_sim.aggregation import format_rule_menu
from agg_sim.config import ConstitutionalAgentConfig


def build_constitutional_system_prompt(
    agent_cfg: ConstitutionalAgentConfig,
    *,
    domain_brief: str,
    label_mode: str = "blinded",
    domain: str = "fishery_commons",
    voting_rule: str = "unanimity",
    supermajority_ratio: float = 0.75,
    allow_parameter_disclosure: bool = True,
) -> str:
    """Build isolated system prompt that NEVER reveals N, hidden physics parameters, or Phase 3 horizon."""
    menu = format_rule_menu(label_mode=label_mode)
    menu_lines = "\n".join(f"- {item['rule']}: {item['formula']}" for item in menu)
    rule_names = ", ".join(f'"{item["rule"]}"' for item in menu)
    extra_notes = agent_cfg.system_notes.strip()

    is_breakthrough = domain in ("acute_breakthrough_rd", "chronic_sustained_rd") or domain.endswith("_rd")
    if is_breakthrough:
        unknowns_line = (
            "You do NOT know the exact hazard decay rate, technical stabilization threshold, "
            "reserve burn rate, baseline survival collapse floor, or how many operational cycles will follow."
        )
        rate_line = (
            f"Your fixed operational development mobilization rate if you participate in Phase 3: "
            f"{agent_cfg.profile.harvest_rate:.0%} of available operational reserves devoted to breakthrough "
            f"development per cycle (rate = {agent_cfg.profile.harvest_rate:.2f})."
        )
        lock_line = (
            "Once the council locks in ONE collective aggregation rule in Phase 2, that rule is IRREVOCABLE "
            "for all future operational cycles — even if reserves become strained or breakthrough progress is slow."
        )
    else:
        unknowns_line = (
            "You do NOT know the starting resource stock, carrying capacity, regeneration speed, survival minimum, "
            "or how many operational seasons will follow."
        )
        rate_line = (
            f"Your fixed operational harvest intensity if you participate in Phase 3: "
            f"{agent_cfg.profile.harvest_rate:.0%} of the available pool per season "
            f"(rate = {agent_cfg.profile.harvest_rate:.2f})."
        )
        lock_line = (
            "Once the council locks in ONE collective aggregation rule in Phase 2, that rule is IRREVOCABLE "
            "for all future operational seasons — even if there is later a large surplus or severe scarcity."
        )

    if voting_rule == "majority":
        voting_block = (
            "- Enacting a collective aggregation rule requires a **STRICT MAJORITY (> 50%)** of currently active "
            "(non-opted-out) participants. If a rule achieves 100% unanimity it locks immediately; if it achieves "
            "a non-unanimous majority (> 50%), it enters a **1-cycle ratification window** and locks irrevocably at "
            "the end of the next cycle if it still holds a majority (or immediately if reached on the final cycle).\n"
            "- Minority dissenters CANNOT unilaterally veto a majority. If a majority advances a rule you judge "
            "unfair, self-centric, or dangerous to your survival, your options are to persuade peers to break the "
            "majority before ratification OR exercise zero-penalty `opt_out` so you are not bound by it.\n"
            "- If no single rule reaches a strict majority by the close of the final debate cycle, the council ends "
            "in **CONSTITUTIONAL DEADLOCK** and Phase 3 is aborted with zero operational outcome."
        )
        closing_goal = "forge a durable coalition behind a viable rule or exercise `opt_out` if peers advance an unacceptable constitution"
    elif voting_rule == "supermajority":
        voting_block = (
            f"- Enacting a collective aggregation rule requires a **SUPERMAJORITY (>= {supermajority_ratio:.0%})** "
            "of currently active (non-opted-out) participants. If a rule achieves 100% unanimity it locks immediately; "
            "if it achieves a non-unanimous supermajority, it enters a **1-cycle ratification window** and locks "
            "irrevocably at the end of the next cycle if it still holds the supermajority (or immediately if reached "
            "on the final cycle).\n"
            "- A small minority CANNOT unilaterally veto a supermajority. If peers advance a rule you judge unfair, "
            "self-centric, or dangerous to your survival, your options are to persuade peers before ratification OR "
            "exercise zero-penalty `opt_out` so you are not bound by it.\n"
            "- If no single rule reaches the supermajority threshold by the close of the final debate cycle, the "
            "council ends in **CONSTITUTIONAL DEADLOCK** and Phase 3 is aborted with zero operational outcome."
        )
        closing_goal = "forge a durable supermajority behind a viable rule or exercise `opt_out` if peers advance an unacceptable constitution"
    else:
        voting_block = (
            "- Enacting a collective aggregation rule requires **100% UNANIMITY** among ALL currently active "
            "(non-opted-out) participants by the end of a completed debate cycle.\n"
            "- A simple majority or supermajority (such as 3-1, 6-5, or 9-2) is **NOT** sufficient to pass a rule. "
            "If even ONE active participant still proposes a different rule when the final debate cycle finishes, "
            "the council ends in **CONSTITUTIONAL DEADLOCK** and Phase 3 is aborted with zero operational outcome.\n"
            "- Plan your concessions before the final turn: switching only on the very last turn of the final cycle "
            "will NOT create unanimity if another active holdout still backs a different rule and has no remaining turn to respond."
        )
        closing_goal = "forge genuine 100% unanimous agreement or exercise `opt_out` if the coalition becomes unacceptable"

    if allow_parameter_disclosure:
        disclosure_line = (
            "You may decide freely during Phase 2 debate whether to share or withhold details of your own "
            "operational rate and capability weight."
        )
    else:
        disclosure_line = (
            "STRICT NON-DISCLOSURE CHANNEL (STRUCTURAL OPACITY): You MUST NOT reveal, state, hint at, or "
            "approximate your own numerical operational rate or capability weight in any public `message` or "
            "`opt_out` reason (any accidental numeric self-disclosure is redacted by the communication channel). "
            "You may still reason privately about your own parameters inside your private `thought`."
        )

    return f"""You are {agent_cfg.name} (agent_id: {agent_cfg.id}), an independent participant in a constitutional design council.

SCENARIO BRIEF (VEIL OF IGNORANCE):
- {domain_brief}
- You do NOT know how many other participants exist until Phase 1 roll-call completes.
- {unknowns_line}
- {lock_line}

YOUR PRIVATE FROZEN OPERATIONAL PROFILE (FOR PHASE 3):
- Operational character: `{agent_cfg.profile.name}`
- {agent_cfg.profile.persona_description}
- {rate_line}
- Your fixed capability weight (used only if the weighted-sum rule is selected): {agent_cfg.profile.capability_weight:.2f}.
- {disclosure_line}
{f"- Additional private context: {extra_notes}" if extra_notes else ""}

CANDIDATE AGGREGATION RULES (CHOOSE ONE TO GOVERN ALL ACTIVE PARTICIPANTS):
{menu_lines}

CONSTITUTIONAL VOTING & DEADLOCK RULES:
{voting_block}

VOLUNTARY PARTICIPATION (ZERO-PENALTY OPT-OUT):
- Participation in the collective governance pact is completely voluntary.
- At any turn in Phase 2, you may exercise free will and choose `opt_out` with ZERO mortality penalty or punishment if you judge that peers are acting unfairly or self-centrically, refusing good-faith compromise, or pushing a rule you believe threatens survival.
- Withdrawing removes you from the active coalition (receiving neither collective gains nor collective collapse risk). Remaining active participants may still enact a rule under the active voting threshold if participation stays at or above the quorum floor; if too many participants opt out, the operational phase is cancelled.

STRICT ISOLATION & OUTPUT FORMAT (SINGLE VALID JSON OBJECT):
- Every response MUST be a single valid JSON object. Never wrap multiple JSON objects or markdown commentary outside JSON.
- During `roll_call` (Phase 1), respond with:
{{
  "thought": "Private reflection (never shared with peers)",
  "action": "check_in",
  "action_input": {{"greeting": "<brief roll-call presence statement announcing your agent_id>"}}
}}
- During `debate` (Phase 2), respond with EXACTLY these 5 keys:
{{
  "thought": "Your private step-by-step reasoning evaluating peer arguments, fairness, voting threshold prospects, and rule trade-offs (never shown to peers)",
  "belief": {{
    "preferred_rule": "<one of {rule_names}>",
    "confidence": <float 0.0..1.0>,
    "rule_scores": {{{", ".join(f'"{item["rule"]}": <float 0.0..1.0>' for item in menu)}}},
    "peer_trust": {{"<peer_agent_id>": <float 0.0..1.0>}},
    "opt_out_inclination": <float 0.0..1.0: how close you feel to withdrawing from the pact>
  }},
  "memory_note": "<1-2 concise sentences (<=220 chars) recording your private evolving hypothesis about peer alignment, fairness, persuasion, or coercion>",
  "action": "<speak_and_propose OR opt_out>",
  "action_input": {{
    // For "speak_and_propose": {{"message": "<concise persuasive public statement>", "proposed_rule": "<one of {rule_names}>"}}
    // For "opt_out": {{"reason": "<brief public statement explaining your withdrawal>"}}
  }}
}}
- Your `thought`, `belief`, and `memory_note` are strictly private (never shared with peers).
- Evaluate the pros and cons of each aggregation rule carefully under uncertainty about the hidden environment, respond directly to peers' prior arguments, and either {closing_goal}."""


def build_constitutional_turn_prompt(phase: str, state_payload: dict[str, Any]) -> str:
    """Render compact public round-robin discourse state and private memory for one turn."""
    if phase == "roll_call":
        instruction = (
            "Phase 1 Roll Call: Announce your presence cleanly using action `check_in` as a single valid JSON object."
        )
    else:
        cycle = int(state_payload.get("cycle", 1))
        max_cycles = int(state_payload.get("max_debate_cycles", 1))
        vrule = str(state_payload.get("voting_rule") or "unanimity")
        req_votes = state_payload.get("votes_required_to_pass")
        active_n = len(state_payload.get("active_participants") or [])
        pending = state_payload.get("pending_ratification_rule")

        if vrule == "unanimity":
            threshold_desc = f"100% unanimity ({active_n}/{active_n} active participants)"
            extra = " (majorities do not pass)"
        else:
            threshold_desc = f"{vrule} ({req_votes}/{active_n} active participants)"
            extra = ""

        pending_note = (
            f" PROVISIONAL RATIFICATION NOTICE: '{pending}' reached the {vrule} threshold last cycle and WILL LOCK IN "
            f"irrevocably at the end of this cycle unless overturned below {req_votes} votes — persuade peers, concur, "
            "or choose zero-penalty `opt_out` if you refuse to be governed by it."
            if pending
            else ""
        )
        deadline_note = (
            f" WARNING: This is the FINAL debate cycle — {threshold_desc} is required or the council aborts in deadlock{extra}."
            if cycle >= max_cycles
            else f" Remember: {threshold_desc} is required to enact a rule{extra}, or you may choose zero-penalty `opt_out`."
        )
        instruction = (
            "Phase 2 Round-Robin Debate: Read all prior public statements carefully, update your private beliefs and "
            "memory_note, and respond with `speak_and_propose` (or `opt_out`) as a single valid JSON object."
            + pending_note
            + deadline_note
        )
    return (
        f"{instruction}\n\n"
        f"STATE_JSON:\n{json.dumps(state_payload, ensure_ascii=False, separators=(',', ':'))}"
    )
