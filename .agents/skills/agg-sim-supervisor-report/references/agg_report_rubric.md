# Constitutional Aggregation Supervisor Report Rubric (`agg-sim`)

A university professor reviewing `agg-sim` experiments wants **experimental clarity first, empirical mechanisms second, and theoretical conclusions third** — without digging through raw JSONL files.

## Required Report Sections (In Order)

1. **Executive Summary & Key Empirical Findings**
   - Concise headline KPI strip: total runs, verified roll-calls, population `N`, dominant chosen rule, opt-out count, survival regret gap across domains, total tokens, and estimated USD cost.
   - 4–6 crisp bullets summarizing what happened, *why* it happened (e.g., Condorcet/Median-Voter Centrism), and the core theoretical takeaway.

2. **Experimental Environment & 3-Phase Architecture**
   - **Veil of Ignorance & Double-Blind Controls:** Blinded mathematical rules (`Rule A..E`) + abstract domain entities (`Event Alpha`, `Event Beta`, `shared reserves`, `technical breakthrough`) with zero hidden parameter or real-world crisis buzzword leakage.
   - **A2A Isolation & Privacy Firewall:** Deep JSON-RPC round-trips (`InProcessA2ATransport(enforce_privacy_guard=True)`), zero shared memory/KV context, forbidden private telemetry keys (`raw_thinking`, `thought`, `belief`, `memory_note`, `rule_scores`, `peer_trust`, `opt_out_inclination`, unshared profile rates/weights).
   - **Phase 1 (Roll-Call Discovery):** Strict headcount gate (`checked_in == instantiated`) before Phase 2; `N` derived purely from roll-call.
   - **Phase 2 (Sequential Round-Robin Debate):** Interleaved speaking order with rotating cycle starter, configurable `voting_rule` (`unanimity` vs. `supermajority` vs. `majority` + mandatory 1-cycle ratification/exit window), and zero-penalty voluntary `opt_out` with quorum abort (`< 75%`).
   - **Phase 3 (Zero-LLM Deterministic 5-Function Counterfactual Oracle):** Freezes active roll-call profiles over `T = 50` cycles across 4 hidden stress worlds per domain, evaluating all 5 Sandler aggregation functions simultaneously to measure exact **Constitutional Regret**.

3. **Agent Dispositions, Population Size (`N`), Distribution & Weights**
   - Full table of archetypes (`cautious`, `moderate`, `ambitious`, `aggressive`), counts, individual rates $p_i$, fixed capability weights $w_i$, normalized shares, and resulting collective rates $F(p; w)$ for all 5 Sandler functions.
   - Explicit coalition-geometry analysis (e.g., at `N = 11` with `3C + 3M + 2Am + 3Ag`, `Cautious + Moderate = 6/11` places Black's median voter on `Rule B: Average`).

4. **Master Experimental Scoreboard & Visual Trajectories (Inline SVG)**
   - Seed-by-seed table + arm-level comparison (Domain × Voting Rule).
   - SVG Chart 1: Cycle-by-cycle vote distribution showing stratification, persuasion flips, and ratification.
   - SVG Chart 2: Phase 3 5-function counterfactual oracle comparing survival and stabilization across domains.

5. **Impact of Unanimity vs. Majority Voting Rules**
   - Side-by-side comparison of convergence cycles, token overhead of the 1-cycle ratification window, public conformity (`11–0`) vs. preserved principled dissent (`8–3`), private `peer_trust` convergence, and `opt_out` behavior.

6. **Emergent Chain-of-Thought (CoT) Evidence (Verbatim)**
   - Select 4–6 exact, unedited quotes from `agents/*_traces.jsonl` illustrating:
     1. Archetype stratification & first-mover anchoring variance across seeds,
     2. Spontaneous private-rate disclosure and exact in-head arithmetic (`23.9%` vs `30.7%`),
     3. Explicit recognition of the median-voter `6/11` coalition,
     4. Principled minority dissent & cost-benefit rejection of `opt_out` during ratification,
     5. Epistemic calibration failure (believing `23.9%` is "merely sub-optimal" right before total collapse in Event Alpha).

7. **Research Conclusions & Next-Step Ablations**
   - Link findings cleanly to Ostrom (constitutional choice), Sandler (aggregation technologies), Black (Median Voter Theorem), Buchanan–Tullock (voting rules), and Hirschman (*Exit vs. Voice*).
   - Propose targeted follow-ups (skewed/self-centric majority to activate `opt_out`, heterogeneous model tiers at `N=11`, asymmetric crisis framing).

8. **Token Economics, API Reliability & USD Pricing Rates**
   - Exact logged prompt/completion/total tokens per arm and per run, `0` repairs / `0` truncations, explicit USD rate card with effective date, and disclosure that Google AI Studio bills internal thinking tokens at the output token rate.
