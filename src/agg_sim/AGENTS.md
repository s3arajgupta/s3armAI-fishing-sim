---
description: Core architectural invariants for the Constitutional Aggregation Lab (agg_sim) under src/agg_sim/ — Veil of Ignorance, Phase 1 roll-call integrity, Phase 2 round-robin persuasion & zero-penalty opt-out, and Phase 3 zero-LLM deterministic counterfactual oracle.
---

# Constitutional Aggregation Lab Rules (`src/agg_sim/AGENTS.md`)

Follow these invariants whenever modifying `src/agg_sim/` or adding new constitutional worlds (e.g., Abstract Acute Breakthrough, Chronic Marathon, Perimeter Defense, Prisoner's Dilemma).

## 1. Strict Veil of Ignorance & Anti-Prior Controls (Zero Parameter or Buzzword Leakage)
- **Never disclose hidden world parameters in Phase 1 or Phase 2 prompts:** Agents MUST NOT be told `S0`, `K`, `r`, `T` (`phase3_seasons`), `min_survival_catch`, shock schedules, `hazard_attrition`, `breakthrough_threshold`, or `N` (before Phase 1 roll-call completes).
- **Double-Blind Rule & Entity Abstraction:** Never hint which Sandler aggregation function is "correct" for a domain, always default to `label_mode: blinded` (`Rule A..E`), AND **abstract all domain entities in agent-facing prompts** (e.g., `Event Alpha` / `Event Beta`, `shared operational reserves`, `technical breakthrough`) rather than real-world named crises (`COVID-19`, `Tuberculosis`, `vaccines`, `hospitals`, `pandemics`) so agent arguments reflect rational structural math instead of pre-trained media priors.

## 2. Strict 3-Phase Separation & Phase 1 Fail-Fast Gate
- **Phase 1 (Roll-Call Discovery, `60s` timeout):** Every instantiated agent must check in via isolated A2A JSON-RPC. If `len(checked_in) != len(instantiated)` or timeout hits, fail fast (`status="failed_rollcall"`), save Phase 1 logs for debugging, and NEVER proceed to Phase 2/3.
- **Roll-Call-Derived Roster:** Phase 2 and Phase 3 MUST derive `N` strictly from the verified Phase 1 roll-call roster (so scaling to multiple agents per profile works automatically without hardcoded `N`).
- **Phase 2 (Sequential Round-Robin Debate):** One agent speaks per turn (rotating starting speaker each cycle) so turn-by-turn semantic alignment and heterogeneous-model persuasion are cleanly observable.
- **Zero-Penalty Voluntary `opt_out`, Configurable `voting_rule` & Quorum Abort:** Every agent may freely choose `opt_out` with zero mortality penalty. If active participation drops below `min_quorum_ratio` (default `0.75`) or `min_active_agents`, abort immediately (`aborted_low_quorum`), preserve full discourse/CoT logs, and skip Phase 3. Phase 2 supports configurable `voting_rule` (`unanimity` = 100%, `supermajority` >= `supermajority_ratio`, `majority` > 50%); non-unanimous majorities/supermajorities trigger a mandatory **1-cycle ratification/exit window** so outvoted dissenters always have a full cycle to persuade peers or exercise `opt_out` before lock-in. Unresolved debates end in `aborted_deadlock`.
- **Phase 3 (Zero-LLM Deterministic Oracle):** Never invoke LLMs in Phase 3. Freeze active participants' `(harvest_rate, capability_weight)` profiles and run BOTH the chosen rule AND all 4 counterfactual rules (`weakest_link`, `average`, `weighted_sum`, `best_shot`, `summation`) across hidden worlds to compute **Constitutional Regret**.

## 3. A2A Isolation & Persuasion Telemetry Privacy
- Keep `InProcessA2ATransport(enforce_privacy_guard=True, forbidden_outbound_keys=AGG_FORBIDDEN_OUTBOUND_KEYS)` enabled so `raw_thinking`, `thought`, `belief`, `memory_note`, `rule_scores`, `peer_trust`, `opt_out_inclination`, `hidden_worlds`, and unshared profile parameters NEVER cross outbound A2A boundaries.
- Always reuse `fishing_sim.llm` (`OpenAICompatLLMClient`, `TokenBucketRateLimiter`, `LLMConfig`) and `fishing_sim.a2a` — never duplicate provider HTTP adapters inside `agg_sim`.

## 4. Verification & Companion Skills
- Every new world simulator or aggregation rule MUST include deterministic offline tests in `tests/test_agg_sim.py` (roll-call failure/timeout, quorum abort, deadlock abort, A2A privacy guard, all 5 aggregation functions, counterfactual oracle, and `agg-sim sweep --mock`).
- Verify with `ruff check src tests`, `mypy src`, and `pytest -v`.
- Relevant workspace skills:
  - `agg-sim-constitutional-lab` (`.agents/skills/agg-sim-constitutional-lab/SKILL.md`)
  - `agg-sim-supervisor-report` (`.agents/skills/agg-sim-supervisor-report/SKILL.md`)
  - Shared infrastructure skills: `provider-adapters-guide`, `experiment-sweep-orchestrator`, `cot-belief-instrumentation`.
