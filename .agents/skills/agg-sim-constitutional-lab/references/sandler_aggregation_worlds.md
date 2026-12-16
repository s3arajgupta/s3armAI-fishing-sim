# Sandler Aggregation World Blueprints (Phase 3 Deterministic Engines)

Each Phase 3 world is a pure deterministic engine (zero LLM calls) that evaluates the agents' locked-in aggregation function $F \in \{\text{weakest\_link}, \text{average}, \text{weighted\_sum}, \text{best\_shot}, \text{summation}\}$ alongside all 4 counterfactual functions across a hidden multi-world stress suite.

> **Entity Abstraction Invariant:** Always keep agent-facing `domain_brief`, `persona_description`, and world IDs purely abstract (`Event Alpha`, `Event Beta`, `shared reserves`, `technical breakthrough`) so LLM deliberations reflect rational structural math rather than pre-trained media or textbook priors.

## 1. Subtractable Renewable Resource (`fishery_commons`, Implemented in `src/agg_sim/worlds/fishery.py`)
- **Physical structure:** Renewable common-pool resource with logistic regeneration $S_{t+1} = R + \lfloor r \cdot R \cdot (1 - R/K) \rfloor$, `collapse_threshold = 8`, and starvation floor `min_survival_catch = 1`.
- **Expected optimal regimes:**
  - **Conservative (`weakest_link`):** Highest survival across fragile/shock worlds ($h < r/(1+r)$).
  - **Compromise (`average`):** Highest cumulative harvest in standard/resilient worlds, collapses in `fragile_r25`.
  - **Aggressive (`best_shot`, `summation`):** Rapid stock collapse.

## 2. Event Alpha — Acute Best-Shot Breakthrough (`acute_breakthrough_rd`, Implemented in `src/agg_sim/worlds/breakthrough_rd.py`)
*(Researcher mapping: structurally isomorphic to acute pandemic breakthrough R&D, kept entity-abstracted in agent prompts.)*
- **Qualitative Veil-of-Ignorance Brief (abstract entities only):** A fast-compounding external hazard (`Event Alpha`) rapidly erodes shared operational reserves every cycle until a single irreversible technical breakthrough permanently halts decay and unlocks post-stabilization recovery dividends.
- **Pure Deterministic Phase 3 Physics (`DEFAULT_ACUTE_BREAKTHROUGH_WORLDS`: `alpha_standard`, `alpha_fast_decay`, `alpha_high_barrier`, `alpha_severe_surge`):**
  - High hazard attrition (`12%–21%`/cycle) and super-linear breakthrough velocity ($\alpha \in [1.55, 1.70]$) reward rapid bold mobilization (`best_shot` achieves 100% stabilization & 50/50 survival across all 4 worlds), while slow conservative rules (`weakest_link`, `average`) collapse before stabilization and extreme over-mobilization (`summation`, `q >= 0.97`) starves baseline operations immediately.

## 3. Event Beta — Chronic Slow-Burn Marathon (`chronic_sustained_rd`, Implemented in `src/agg_sim/worlds/breakthrough_rd.py`)
*(Researcher mapping: structurally isomorphic to slow-moving chronic endemic R&D — less radical than Event Alpha — kept entity-abstracted in agent prompts.)*
- **Qualitative Veil-of-Ignorance Brief (abstract entities only):** A persistent, slower-burning external hazard (`Event Beta`) steadily erodes reserves (`4%–6.5%`/cycle) over a long multi-stage development marathon without rewarding reckless emergency over-spending.
- **Pure Deterministic Phase 3 Physics (`DEFAULT_CHRONIC_MARATHON_WORLDS`: `beta_steady_standard`, `beta_high_resistance`, `beta_tight_reserves`, `beta_long_horizon`):**
  - Disciplined middle-ground constitutions (`average` and `weighted_sum`) both achieve 100% stabilization & 50/50 survival (`weighted_sum` outperforms in `beta_high_resistance`, `average` outperforms in `beta_tight_reserves`), while timid `weakest_link` fails to stabilize 3/4 worlds and emergency `best_shot`/`summation` exhaust reserves in tight-reserve / long-horizon stress worlds.

## 4. Perimeter Defense / Threshold Security *(Planned Domain #4 — True Weakest-Link)*
- **Abstract Brief:** A distributed network of nodes (`System Gamma`) suffers a total system breach whenever the lowest defensive allocation across active nodes falls below a hidden shock threshold $\theta$, rewarding `weakest_link` floor coordination while penalizing unequal `best_shot` concentration.

## 5. Additive Collective Mitigation *(Planned Domain #5 — True Summation)*
- **Abstract Brief:** Collective mitigation (`System Delta`) scales linearly/concavely with total additive contributions $Q = \min(1, \sum p_i)$, where additive pooling (`summation`) or broad `average` outperforms single-actor `best_shot` when individual shares are small.
