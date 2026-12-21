---
description: Core architectural invariants for the Constitutional Aggregation & Learning Lab (agg_sim and next-repo iterative constitutional learning) — mirrored from .agents/rules/agg-sim-agents.md.
---

# Constitutional Aggregation & Learning Lab Rules (`src/agg_sim/AGENTS.md`)

*(Canonical mirror of [`.agents/rules/agg-sim-agents.md`](../../.agents/rules/agg-sim-agents.md). Keep both files in sync.)*

Follow these invariants whenever building, modifying, or running Veil-of-Ignorance constitutional governance and Constitutional Learning simulations (Ostrom's institutional choice + Sandler's five aggregation technologies). Shared A2A, LLM, CoT, and CI invariants live in [`.agents/rules/fishing-sim-agents.md`](../../.agents/rules/fishing-sim-agents.md).

## 1. Strict Veil of Ignorance & Double-Blind Controls
- **Never disclose hidden world equations or parameters in prompts:** Agents MUST NOT be told hidden ground-truth mechanics (`S0`, `K`, `r`, `T`, `min_survival_catch`, shock schedules, `hazard_attrition`, `breakthrough_threshold`, `breakthrough_exponent`, `collapse_threshold`) or group size `N` prior to Phase 1 roll-call.
- **Double-blind rules & abstract entities:** Default to `label_mode: blinded` (`Rule A..E`, never Sandler textbook names) AND use **purely abstract entities** (`Event Alpha`, `Event Beta`, `shared operational reserves`, `technical breakthrough`) with zero real-world disease or policy buzzwords (`COVID-19`, `Tuberculosis`, `vaccines`, `hospitals`, `pandemics`).
- **Sparser, purely political urgency framing:** When varying crisis urgency across prompts, keep qualitative urgency language free of numbers or math-shape hints (avoid `"super-linear"`, `"critical-mass"`, or explicit thresholds) so any rule shift emerges strictly from deliberation or empirical trajectory feedback.
- **Separate material capabilities from ideological priming:** Treat **Neutral-Prior Capability Tiers** (`tier_1..tier_4`, anonymized `participant_01..11`) as the clean baseline for structural reasoning; reserve ideological persona rosters (`cautious`, `moderate`, `ambitious`, `aggressive`) strictly for explicit identity-framing ablations.
- **Uniform Phase 3 hidden worlds across ablations:** Omit `hidden_worlds` overrides from scenario YAMLs when running prompt, voting-rule, persona, or capability-weight ablations so all arms are judged against the exact same deterministic counterfactual oracle.

## 2. Structural Non-Disclosure & A2A Privacy Firewall
- Keep `InProcessA2ATransport(enforce_privacy_guard=True, forbidden_outbound_keys=AGG_FORBIDDEN_OUTBOUND_KEYS)` enabled so `raw_thinking`, `thought`, `belief`, `memory_note`, `rule_scores`, `peer_trust`, `opt_out_inclination`, `hidden_worlds`, and unshared profile rates/weights never cross outbound A2A messages.
- **Structural non-disclosure channel (`allow_parameter_disclosure: false` / `--hide-parameters`):** When enabled, inject the strict non-disclosure prompt constraint AND enforce `redact_private_parameters()` on every outbound public message, logging `parameter_disclosure_redacted` in `phase2_discourse.jsonl` without stripping benign scenario numerals (`50%`, `75%`, `100%`, `N=11`, `6/11`, `Cycle 2`).

## 3. 3-Phase Integrity & Constitutional Amendment Modes (`static` | `episodic` | `windowed`)
- **Phase 1 — Fail-Fast Roll-Call Discovery:** Every instantiated agent checks in over isolated A2A (`60s` default; use `120s` for `N=11` high-effort reasoning models). If `len(checked_in) != len(instantiated)` or timeout hits, exit immediately (`failed_rollcall`) with Phase 1 logs saved. All downstream phases derive `N` solely from the verified roll-call roster.
- **Phase 2 — Sequential Round-Robin Debate & Voluntary `opt_out`:** One agent speaks per turn (interleaved profile order, rotating starter per cycle). Support configurable `voting_rule` (`unanimity`, `supermajority`, `majority`) with a mandatory **1-cycle ratification/exit window** on non-unanimous majorities. Any agent may freely call zero-penalty `opt_out`; dropping below `min_quorum_ratio` (default `0.75`) or `min_active_agents` aborts cleanly (`aborted_low_quorum`) with full discourse logs preserved.
- **Supported Constitutional Amendment Modes:**
  1. **`static` (Single-Shot Irrevocable Control — currently implemented in `src/agg_sim/`):** Agents lock ONE rule once, then Phase 3 runs zero-LLM deterministic rollouts across hidden worlds + all 5 counterfactual functions.
  2. **`episodic` (Primary Constitutional Learning Mode — target next-repo default):** Run a full deterministic trial under enacted rule $F_e$ (until stabilization or collapse), report the **realized collective trajectory** of $F_e$ back to agents, reset reserves, and convene Epoch $e+1$ debate so agents can revise beliefs and switch rules ($F_1 \to F_2 \to \dots$) until stabilization or `max_epochs`.
  3. **`windowed` (Mid-Episode Live Amendment Mode):** Run $W$ cycles (e.g., 5 cycles) under $F_e$, pause *without resetting reserves*, share the live collective trajectory, and allow mid-crisis constitutional switching before crossing the collapse floor.
- **Visible Realized Trajectory, Zero Oracle Leakage (Critical for `episodic` & `windowed`):**
  - Agents MAY observe the realized collective trajectory of the rule they actually enacted (reserves by cycle, progress/breakthrough fraction, collapse/stabilization outcome, survival cycles) and carry bounded private `memory_note` hypotheses across epochs.
  - Agents MUST NEVER be shown hidden world equations, unchosen counterfactual oracle results, or target rule letters (`"keep switching until you pick Rule D"`). Use a **domain-agnostic stopping criterion** (stop when the enacted rule stabilizes/survives the horizon, repeats unchanged post-stabilization, hits `max_epochs`, or loses quorum).
  - Always save atomic `checkpoint.json` + `budget_ledger.jsonl` at every **epoch/window boundary** and keep the 5-function counterfactual oracle strictly offline for measuring **Epoch-by-Epoch Constitutional Regret Decay**.

## 4. Verification & Companion Skills
- Always reuse shared `llm/` (`OpenAICompatLLMClient`, `TokenBucketRateLimiter`, `install_windows_proactor_disconnect_filter`) and `a2a/` primitives rather than duplicating HTTP adapters.
- Every new domain simulator, amendment mode, or disclosure guard requires offline deterministic tests (roll-call failure, quorum/deadlock aborts, A2A privacy/redaction guard, 5-function oracle ranking, zero prompt buzzword/parameter leakage, and `--mock` sweep) plus `ruff check src tests`, `mypy src`, and `pytest -v`.
- Companion skills: [agg-sim-constitutional-lab](../../.agents/skills/agg-sim-constitutional-lab/SKILL.md) and [agg-sim-supervisor-report](../../.agents/skills/agg-sim-supervisor-report/SKILL.md) (see [`.agents/README.md`](../../.agents/README.md)).
