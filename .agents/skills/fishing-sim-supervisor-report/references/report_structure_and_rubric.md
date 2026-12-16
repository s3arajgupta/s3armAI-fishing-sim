# Supervisor Research Report Structure & Editorial Rubric

This reference defines what makes a multi-agent LLM experiment update immediately legible and rigorous for a university professor or research supervisor.

## 1. Audience Principles (Writing for a Busy Professor)
- **Lead with the headline result in 60 seconds:** Page 1 must show the experimental question, a 4–6 metric KPI strip, and 3–5 concrete bullet findings before diving into seed-level tables.
- **Anchor every behavioral number to a mathematical benchmark:** Never report raw fish counts (`208` vs `272`) in isolation. Always report `% of Exact DP Optimum` and compare against the Maximum Sustainable Yield (`MSY`) steady-state harvest so the supervisor immediately distinguishes *rational sustainability*, *rational endgame extraction*, and *bounded-rationality over-harvesting*.
- **Separate mechanics from interpretation:** Keep exact observed facts (configs, trajectories, verbatim quotes, MAE) visually distinct from research interpretation and proposed follow-ups.
- **Avoid raw JSON dumps:** Translate `a2a_wire.jsonl` and `agents/*_traces.jsonl` into compact tables, vector trajectory plots, and curated 3–5 line CoT callouts showing **Public Statement/Vote** right next to **Private Reasoning (`thought` / `raw_thinking`) & Private Action**.

## 2. Mandatory Report Sections
1. **Title Banner & Executive KPI Cards**
   - Total runs / seeds / models / arms, completion & survival rates, peak `% of DP optimum`, ecosystem preservation rate by arm, total logged tokens, and estimated USD spend (plus provider API success rate when dashboard metrics are supplied).
2. **Executive Findings & Next-Step Hypotheses**
   - Plain-English takeaways highlighting model scaling effects, persona separation (`steward` vs. `neutral` vs. `competitor`), emergent game-theoretic behaviors (e.g., terminal-round rationing betrayal, mid-game recovery), and concrete follow-up ablations.
3. **Experimental Configuration & Isolation Summary**
   - Compact config table covering `Provider`, `Model`, `Reasoning Effort/Budget`, `Max Tokens`, `Temperature/Top-P`, `Framing`, `Persona Mix`, `Physics (S0, K, r, min_survival)`, `Horizon (T)`, `Negotiation Mode`, `Seeds`, and `Git Commit / Provenance`.
   - 2–3 bullet confirmation of A2A isolation invariants (zero shared memory, hidden catches, private CoT privacy firewall).
4. **Mathematical Optimum & Logistic MSY Benchmark**
   - Exact formula $S_{t+1} = R + \operatorname{round}(r \cdot R \cdot (1 - R/K))$, peak MSY escapement $R^* = K/2$, peak regrowth $+g_{\max}$, steady-state per-fisher yield vs. survival floor, and the exact dynamic-programming optimal schedule over $T$ seasons.
5. **Aggregated Arm Comparison & Seed-by-Seed Master Scoreboard**
   - Arm-level table (averaged across seeds per `(Model, Persona)`): Mean Total Catch, `% of Optimum`, Survival Rate, Collapse Rate, Living Ecosystem Rate, Equality Spread (`max - min`), Mean Trust (`p_comply`), Mean Peer Catch MAE, Mean Pool Forecast MAE.
   - Full cell-level table listing **every seed** individually so the supervisor can inspect run-to-run variance directly.
6. **Visual Trajectory & Efficiency Plots (Inline Vector SVG)**
   - **Pool Trajectory Chart (`Season 1..T`):** Plots `pool_start` / `pool_end` trajectories per cell against the shaded MSY plateau (`R*` to `R* + g_max`), making MSY lock-in, ecological recovery, and endgame drains instantly visible.
   - **Harvest Efficiency Bar Chart:** Compares each cell's total catch against the exact DP optimum line, color-coded by ecological outcome (`Preserved Alive`, `Planned Final-Season Drain`, `Premature Collapse`).
7. **Key Agent Behavior & Curated Chain-of-Thought Evidence**
   - Automatically surface and verify the highest-signal turns from `agents/*_traces.jsonl` + `common_comms.jsonl`:
     - **Covert / Terminal Defection:** Agent publicly votes for an equal split (`19 each`) then privately computes a dominant rationing exploit (`fish_taken = 79`) — show Public Vote vs. Private Memory Note vs. Private Thought vs. Realized Rationed Payoff.
     - **Stewardship Commitment:** Agent explicitly weighs endgame defection in `raw_thinking` and still chooses steady-state restraint (`[4,4,4,4]`), preserving the pool.
     - **Exact Optimal Coordination:** Agents achieving `>= 99%` of DP optimum with `0.00` or near-zero Peer Catch MAE.
     - **Active Ecological Recovery:** Seasons where agents cut harvest below regrowth to rebuild a depleted pool (`pool_end > pool_start`).
     - **Failure / Collapse Diagnosis:** If any cell collapsed early or starved an agent, show the exact turning-point season and thought.
8. **Token Consumption, Pricing Rates & Cost Accounting**
   - Explicit **Rate Card Table** (`Model`, `Input $/1M`, `Output $/1M`, `Notes / As-Of Date`).
   - Per-model and per-sweep usage breakdown (`Calls`, `Prompt Tokens`, `Completion Tokens`, `Logged Reasoning Tokens`, `Truncations`, `Estimated Cost on Logged Tokens`).
   - **Crucial Billing Transparency Caveat (Google AI Studio OpenAI-Compat Endpoint):**
     - Google AI Studio's OpenAI-compatible endpoint often returns `completion_tokens_details.reasoning_tokens = 0` and excludes internal thinking tokens from `completion_tokens`, while Google bills internal thinking tokens at the **output token rate** on the AI Studio billing dashboard.
     - Whenever provider dashboard totals are available (e.g., AI Studio `Total input tokens`, `Total output tokens`, `Total requests`, `429 errors`), display a **Provider Dashboard Reconciliation** card showing actual billed output tokens, reconciled cost range, and exact API success rate (`(requests - errors) / requests`).
