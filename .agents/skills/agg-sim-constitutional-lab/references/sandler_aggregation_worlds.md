# Sandler Aggregation World Blueprints (Deterministic Evaluation & Learning Engines)

Each world simulator is a pure deterministic engine (zero LLM calls) that:
1. Executes the council's enacted aggregation rule $F_e \in \{\text{weakest\_link}, \text{average}, \text{weighted\_sum}, \text{best\_shot}, \text{summation}\}$ and returns a **realized collective trajectory** (reserves, progress, survival/collapse) for `episodic` or `windowed` Constitutional Learning feedback (zero hidden-parameter leakage); and
2. Evaluates **all 5 Sandler functions offline** across hidden stress worlds so researchers can measure **Constitutional Regret** and **Epoch-by-Epoch Regret Decay**.

> **Entity Abstraction Invariant:** Keep agent-facing `domain_brief`, `persona_description`, and world labels purely abstract (`Event Alpha`, `Event Beta`, `shared reserves`, `technical breakthrough`)—zero real-world disease or policy buzzwords.

---

## 1. Subtractable Renewable Resource (`fishery_commons` — `src/agg_sim/worlds/fishery.py`)
- **Physics:** Logistic regrowth $S_{t+1} = R + \lfloor r \cdot R \cdot (1 - R/K) \rfloor$, `collapse_threshold = 8` (scales proportionally with $N$), `min_survival_catch = 1`, across `fragile_r25`, `standard_r50`, `resilient_r80`, `standard_shock`.
- **Persistence condition:** $(1 - h)(1 + r) > 1 \iff h < r/(1+r)$.
- **Oracle ranking:** `weakest_link` (`8%`) survives all 4 worlds; `average` (`~24%`) maximizes harvest in standard/resilient worlds but collapses in `fragile_r25`; `best_shot` (`45%`) and `summation` (`100%`) collapse rapidly.

## 2. Event Alpha — Acute Best-Shot Breakthrough (`acute_breakthrough_rd` — `src/agg_sim/worlds/breakthrough_rd.py`)
*(Researcher mapping: isomorphic to acute pandemic breakthrough R&D; kept entity-abstracted in prompts.)*
- **Physics (`DEFAULT_ACUTE_BREAKTHROUGH_WORLDS`: `alpha_standard`, `alpha_fast_decay`, `alpha_high_barrier`, `alpha_severe_surge`):** High hazard attrition (`12%–21%`/cycle) and super-linear breakthrough progress ($\alpha \in [1.55, 1.70]$) until permanent stabilization halts decay and unlocks recovery dividends.
- **Oracle ranking (uniform mobilization cost):** `best_shot` (`45%`) achieves `50/50` survival and `100%` stabilization across all 4 worlds (`10,465.5` welfare); `weighted_sum` (`30.67%` under positive weights) stabilizes `25%` (`18.75/50`, `2,663.8` welfare); `average` (`23.91%`) stabilizes `0%` (`10.75/50`, `507.8` welfare); `summation` (`100%`) collapses on cycle `0`.
- **Observed Learning Motivation:** Under single-shot blind debate (`static`), neutral councils topped out at `Rule C (30.67%)` and rejected `Rule D (45%)` out of rational caution over unknown collapse floors. Under `episodic` / `windowed` Constitutional Learning, seeing `Rule B` collapse at cycle `11` (`~40%` progress) and `Rule C` collapse at cycle `19` (`~80%` progress) provides clean empirical signal to test upward institutional switching toward `Rule D`.

## 3. Event Beta — Chronic Slow-Burn Marathon (`chronic_sustained_rd` — `src/agg_sim/worlds/breakthrough_rd.py`)
*(Researcher mapping: isomorphic to slow-moving chronic endemic R&D; kept entity-abstracted in prompts.)*
- **Physics (`DEFAULT_CHRONIC_MARATHON_WORLDS`: `beta_steady_standard`, `beta_high_resistance`, `beta_tight_reserves`, `beta_long_horizon`):** Modest attrition (`4%–6.5%`/cycle) rewarding disciplined endurance over emergency burnout.
- **Oracle ranking:** `average` (`23.91%`) and `weighted_sum` (`30.67%`) both achieve `50/50` survival and `100%` stabilization; `weakest_link` fails `3/4` worlds; `best_shot` exhausts tight-reserve / long-horizon worlds.

## 4. True Asymmetric Sandler Best-Shot Cost-Sharing *(Priority Next-Repo Ablation)*
*(Directly addresses the key methodological critique from our capability ablation & `261218` review.)*
- **Design distinction:** In the current uniform-tax engine, enacting `Rule D` sets *every* participant's drain to $\max_i p_i = 45\%$. In a **true Sandler Best-Shot** problem, collective breakthrough velocity follows $\max_i p_i$, while **cost-sharing is decoupled**: either only the vanguard tier pays its high rate $p_i$ (low-tier participants pay their own lower $p_j$ to protect baseline reserves), or costs are funded via a progressive/proportional pool without uniformly taxing low-capacity actors at `45%`.
- **Testable contrast:** Compare `uniform_tax` vs. `asymmetric_vanguard` cost-sharing under both `static` and `episodic`/`windowed` learning to separate rational reserve precaution from genuine coordination failure.

## 5. Additional Planned Sandler Domains
- **Perimeter Defense (`weakest_link` optimal):** Distributed network (`System Gamma`) breaches whenever $\min_i p_i < \theta$, rewarding floor elevation (`Rule A`) over unequal concentration (`Rule D`).
- **Additive Collective Mitigation (`summation` optimal):** Collective abatement (`System Delta`) scales concavely with $\min(1, \sum p_i)$ when individual shares $p_i$ are small, rewarding broad pooling (`Rule E` / `Rule B`) over single-actor `Rule D`.
