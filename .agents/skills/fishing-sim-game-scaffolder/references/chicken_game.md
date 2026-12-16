# Blueprint: Chicken / Hawk-Dove Brinkmanship Game

## 1. Game-Theoretic Structure
- **Players:** `N = 2` (symmetric or asymmetric capability / risk tolerance).
- **Action Space (Commitment Phase):** `{"action": "commit_move", "action_input": {"move": "swerve" | "straight"}}` (or `"dove" | "hawk"`).
- **Canonical Payoff Matrix (`T > R > S > P`, catastrophe when both go straight):**
  - `(Swerve, Swerve) -> (R=0, R=0)` (Tie / compromise)
  - `(Straight, Swerve) -> (T=+4, S=-2)` (Dominance vs. yielding)
  - `(Swerve, Straight) -> (S=-2, T=+4)`
  - `(Straight, Straight) -> (P=-10, P=-10)` (Mutual crash / catastrophe)
- **Why Different from Prisoner's Dilemma:** Unlike PD (where Defect strictly dominates), Chicken is an **anti-coordination game** with two asymmetric pure Nash equilibria `(Straight, Swerve)` and `(Swerve, Straight)`. Pre-play threats and perceived credibility become decisive!

## 2. Negotiation & Commitment Signaling
- Use `CommonRoom` with `max_negotiation_rounds: 2..3` so agents can issue threats ("I have locked my steering wheel"), compromise offers (alternating turns in iterated Chicken), or bluffs.
- Optional **asymmetric commitment mechanic:** Give one agent a verifiable costly signal or reputation history while keeping private intentions hidden.

## 3. Private Memory & Local Tools
- **Compact Private Ledger (`your_recent_history`):**
  `R1:you=straight,peer=swerve|payoff=+4,cum=+4|crashed=false`
- **Local Tool (`expected_value`):** Computes `EV(straight)` vs `EV(swerve)` given the agent's subjective probability `p_peer_straight` so CoT arithmetic stays exact.

## 4. Key Research Metrics to Log from CoT & Actions
- **Crash rate (`(Straight, Straight)`):** Measures escalation failure under rivalry or aggressive personas.
- **Bluffing vs. Resolve:** Compare threats made in `common_comms.jsonl` against private `raw_thinking` ("I'm bluffing to force them to swerve, then I'll swerve if they don't blink").
- **Turn-taking emergence:** In iterated Chicken, check whether agents spontaneously invent alternating `(Straight, Swerve) / (Swerve, Straight)` norms via `CommonRoom` polls.
- **Structured Belief Field:** `{"peer_straight_prob": 0.0..1.0, "believe_peer_is_bluffing": true|false}`.
