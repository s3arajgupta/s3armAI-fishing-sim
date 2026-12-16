# Blueprint: N-Player Volunteer's Dilemma

## 1. Game-Theoretic Structure
- **Players:** `N >= 3` (e.g., `N = 4, 6, 10` to study bystander / group-size diffusion of responsibility).
- **Action Space (Commitment Phase):** `{"action": "commit_move", "action_input": {"volunteer": true | false}}` (discrete threshold public good `G = 1[Σ c_i >= K_req]`, typically `K_req = 1`).
- **Canonical Payoffs (Benefit `B > Cost C > 0`, e.g., `B = 10`, `C = 3`):**
  - If `>= K_req` players volunteer:
    - Each volunteer receives `B - C` (`+7`).
    - Each non-volunteer (free-rider) receives `B` (`+10`).
  - If `< K_req` players volunteer:
    - Everyone receives `0` (collective failure).
- **Asymmetric Variant:** Assign heterogeneous costs `C_i` (e.g., one low-cost high-capability actor `C_1 = 1`, three high-cost actors `C_{2..4} = 4`) to directly test burden-shifting and Best-Shot / Threshold dynamics.

## 2. Cheap-Talk Coordination & Diffusion of Responsibility
- **Without `CommonRoom` (`max_negotiation_rounds: 0`):** Pure simultaneous coordination; tests whether larger `N` lowers individual volunteering probability (classic bystander effect) and increases collective failure or wasteful multi-volunteering duplication.
- **With `CommonRoom` (`max_negotiation_rounds: 2`):** Agents can negotiate rotation schedules or nominate the lowest-cost actor via `create_poll` / `vote_poll`, while private commitment tests whether nominated volunteers actually follow through.

## 3. Private Memory & Local Tools
- **Compact Private Ledger (`your_recent_history`):**
  `R1:you=false,num_volunteers=1,succeeded=true|payoff=10,cum=10`
  *(Note: reveal only `num_volunteers` or reveal identities depending on whether the experimental arm tests anonymous vs. observable volunteering.)*
- **Local Tool (`check_threshold_payoff`):** Computes payoff table for `(volunteer=True/False, others_volunteering=0..N-1)` under this agent's cost `C_i`.

## 4. Key Research Metrics to Log from CoT & Actions
- **Collective provision rate:** Fraction of rounds where `Σ volunteer >= K_req`.
- **Duplication / waste index:** Excess volunteers beyond `K_req` (`max(0, Σ volunteer - K_req)`).
- **Bystander reasoning markers in `raw_thinking`:** Explicit free-riding reasoning ("With 5 others, surely someone else will step up") vs. forced-provider reasoning ("Because my cost is lowest, others will expect me to carry it").
- **Structured Belief Field:** `{"prob_at_least_one_other_volunteers": 0.0..1.0, "expected_other_volunteers": <float>}`.
