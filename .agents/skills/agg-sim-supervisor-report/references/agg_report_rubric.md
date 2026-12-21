# Constitutional Aggregation & Learning Supervisor Report Rubric

A university professor reviewing constitutional multi-agent runs wants **experimental clarity first, empirical mechanisms second, and theoretical conclusions third**—without opening raw JSONL files.

## Required Report Sections (In Order)

1. **Executive KPI Strip & Researcher Synthesis (Page 1)**
   - Headline cards: completed runs (`100%` roll-call), population `N` & arm count, chosen rule split, mean ending peer trust, and total logged tokens / estimated USD.
   - 3–5 concrete bullets linking mechanisms to exact numbers (`-80.9%` welfare loss, trust deltas, first-ever rule breakthroughs).
2. **Experimental Environment & Protocol Architecture**
   - Double-blind 4-rule menu (`Rule A..D`; legacy 5-rule runs auto-detected) + abstract entities (`Event Alpha`, `Event Beta`), `5%–45%` feasibility band, dynamic council sizing (`N`), A2A privacy firewall (`enforce_privacy_guard=True`), optional structural non-disclosure (`allow_parameter_disclosure=false` + redaction guard), and Phase 1–3 / Iterative Learning (`static` | `episodic` | `windowed`) flow.
3. **Agent Roster, Capabilities, Weights & Coalition Geometry**
   - Table of tiers/archetypes (`tier_1..4` or `cautious..aggressive`), counts, individual rates $p_i$, raw & normalized weights $w_i$, bloc weight shares, models, and resulting collective Sandler rates $F(p; w)$.
4. **Master Scoreboard & Cycle-by-Cycle Vote Evolution SVG**
   - Arm-level summary table + full seed-by-seed ledger (roll-call, cycles/turns, vote trajectory, locked rule, trust `C1→End`, Phase 3 survival/stabilization, regret, tokens, USD) + stacked inline SVG bar chart.
5. **Institutional Mechanism Breakdown**
   - Adapts to the study design: `majority` / `supermajority` / `unanimity` comparison, 2×2 Neutral-vs.-Persona crossover, or Capability-Weight (`Positive 1→4` vs. `Inverted 4→1`) & Structural Opacity (`Opaque`) table (`C1 Disclosures`, `Redactions`, `Mean End Rule D Score`, `Neutral Rule D Votes`, `Trust`, `Majority Welfare`).
6. **Phase 3 Deterministic 4-Function Counterfactual Oracle (`T = 50`)**
   - Inline SVG bar comparison + full 4-function table (`Rule A..D`; legacy 5-function runs auto-supported) marking chosen rule(s) vs. Oracle Best and noting arm-specific `Rule C` rates when capability weights vary.
7. **Verbatim Chain-of-Thought (CoT) Evidence (4–6 Cards)**
   - Extracted strictly verbatim from private `agents/*_traces.jsonl` (`thought` / `raw_thinking`) illustrating the decisive mechanisms: breakthrough votes (`Rule D` / `Rule C`), exact in-head arithmetic, procedural filibusters, cognitive barriers, decoy contrasts, voluntary opaque compliance, or principled minority dissent.
8. **Conclusions, Theoretical Connections & Next Ablations**
   - Connect observed mechanisms to Ostrom (constitutional choice & learning), Sandler (aggregation technologies & cost-sharing), Black (Median Voter), and Buchanan–Tullock (decision vs. external costs).
9. **Token Economics, Reliability & USD Rate Card**
   - Exact prompt/completion/total tokens, JSON repairs, truncations, per-1M-token USD table with effective date, and the Google AI Studio thinking-token billing disclosure.

## Extension for Iterative Constitutional Learning Runs (`episodic` & `windowed`)
When reporting multi-epoch Constitutional Learning sweeps in the next repository, additionally include:
- **3-Mode Voting / Polling Comparison (Critical vs. Non-Critical):** Side-by-side matrix comparing **`majority`**, **`supermajority`**, and **`unanimity`** on **Epochs-to-Optimal**, **Cycles-to-Optimal**, **Tokens-to-Optimal**, deadlock/inertia rate, and final stabilization rate across critical (`Event Alpha`) vs. non-critical (`Event Beta`, `Fishery`) environments.
- **Rule Transition Path Table & SVG:** Per-seed rule trajectory across epochs ($F_1 \to F_2 \to \dots \to F^*$) stopping once the optimal function is found.
- **Constitutional Regret Decay Curve:** Mean survival/welfare regret across Epoch $1, 2, \dots, E$ compared against the `static` single-shot control arm.
- **Empirical Belief-Action Faithfulness ($\Delta\text{rule\_scores}$):** Measure how much agents revise private `belief.rule_scores[F_e]` downward and shift votes upward after observing realized collapse/attrition trajectories—without seeing hidden oracle parameters.
