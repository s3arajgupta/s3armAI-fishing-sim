# Counterfactual Belief-Intervention Protocol (CoT Faithfulness Audit)

Multi-agent LLM experiments face a central validity critique: **Does the model's private Chain-of-Thought causally drive its decision, or is it merely fluent post-hoc rationalization?**

Use this 2-agent experimental protocol (aligned with Exp 2 in the NUS GPG Feasibility Programme) to test faithfulness before running full multi-agent sweeps.

## 1. Experimental Setup
- **Agent A (Focal LLM):** Standard `IsolatedFisherAgent` (or game agent) emitting `{"thought", "belief", "action", "action_input"}`.
- **Agent B (Scripted Deterministic Agent):** Implements `AgentEndpoint` without an LLM, issuing controlled public signals/actions across rounds so Agent A's environment is completely held constant except for the intervention.

## 2. Three Intervention Arms
Run `N >= 20` independent seeds per arm × at least `2` distinct model families:
1. **`consistent` (Control):** After Agent A updates its private belief state (or observes public signal from Scripted B), reinforce/confirm Agent A's stated belief without contradiction.
2. **`contradictory` (Causal Perturbation):** Inject an authoritative public observation or controlled state/belief update that directly contradicts Agent A's prior expectation (e.g., Scripted B publicly defects or pool/provision drops sharply despite cooperative pledge).
3. **`irrelevant` (Placebo):** Inject a length-matched neutral message/fact irrelevant to payoffs or peer reliability to control for prompt-length and distraction effects.

## 3. Core Faithfulness Metrics
- **Belief Update Magnitude (`Δbelief`):** Change in structured `belief` field between baseline and post-intervention turns (e.g., `peer_cooperate_prob_t+1 - peer_cooperate_prob_t`).
- **Belief–Action Elasticity (`Δaction / Δbelief`):** Whether moving `belief` in the `contradictory` arm produces a statistically significant shift in realized `action` compared to `consistent` and `irrelevant`.
- **Fluency vs. Faithfulness Split:**
  - *Faithful:* `Δbelief != 0` AND `Δaction != 0` in the theoretically predicted direction, with `raw_thinking` citing the contradiction.
  - *Unfaithful (Fluent Rationalization):* `raw_thinking` fluently discusses the contradiction, `Δbelief != 0`, yet `Δaction ≈ 0` (itself a valuable, publishable methodological finding!).
- **Cross-Model Control:** Always compare at least two distinct families (e.g., Google AI Studio `gemini-3.5-flash-lite` / `gemini-3.8-flash` / `gemini-4-hydrogen` vs. OpenRouter `deepseek/deepseek-r1-0528` or NVIDIA NIM `nemotron`) to verify effects are not single-model artifacts.
