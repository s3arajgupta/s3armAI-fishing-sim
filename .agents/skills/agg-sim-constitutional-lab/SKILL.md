---
name: agg-sim-constitutional-lab
description: >-
  Guides designing, running, and extending Veil-of-Ignorance constitutional
  aggregation and Iterative Constitutional Learning experiments (Phase 1 roll-call,
  Phase 2 round-robin debate with configurable voting rules, dynamic council
  sizing, and structural non-disclosure, plus static/episodic/windowed trajectory
  feedback and zero-LLM deterministic 4-function counterfactual oracles) based on
  Ostrom and Sandler. Use when configuring agg-sim sweeps, running capability/opacity
  ablations, or building iterative rule-switching constitutional learning in a new
  repository.
---

# Constitutional Aggregation & Learning Lab (`agg-sim`)

Use this runbook to design and scale Veil-of-Ignorance constitutional-choice experiments—both **single-shot static baselines** (current `src/agg_sim/`) and **Iterative Constitutional Learning loops** (`episodic` and `windowed` trajectory feedback with rule switching for the next repository).

## References & Rules

- [Constitutional Lab Invariants](../../rules/agg-sim-agents.md) — Double-blind rules/entities, structural non-disclosure, `static` vs. `episodic` / `windowed` learning invariants, and zero-oracle-leakage guarantees.
- [Codebase Guide](../../../src/agg_sim/CODEBASE_GUIDE.md) — Current `src/agg_sim/` module map, 13 scenario YAMLs, and CLI reference.
- [Sandler World Blueprints](./references/sandler_aggregation_worlds.md) — Deterministic physics for Fishery Commons, Event Alpha, Event Beta, Asymmetric Best-Shot Cost-Sharing, Perimeter Defense, and Additive Mitigation.

---

## 1. Experiment Design Controls (Refined Across 48 Live Runs)

1. **Double-Blind 4-Rule Menu, Entity Abstraction & Feasibility Band:** Always default to `label_mode: blinded` (**`Rule A..D`:** `weakest_link`, `average`, `weighted_sum`, `best_shot`; `Rule E / summation` is excluded from rate-based pools because summing rates clips to 100% instant collapse) and abstract entities (`Event Alpha`, `Event Beta`, `shared operational reserves`, `technical breakthrough`) with zero real-world disease or policy buzzwords. Provide the common-knowledge **operational feasibility band (`5% to 45%`, `rate_feasibility_band = (0.05, 0.45)`)** so `Rule D` discovery is realistic rather than blocked by phantom `80%–100%` tail fears, while keeping all hidden world equations concealed.
2. **Sparser, Purely Political Urgency Briefs:** Keep urgency qualitative and free of numbers or math-shape hints (`"super-linear"`, `"critical-mass"`).
3. **Neutral Capability Tiers vs. Ideological Personas & Dynamic Council Sizing (`--num-agents N`):**
   - **Neutral Baseline (`tier_1..4`, anonymized `participant_01..N`):** Identical survival/welfare objective with pragmatic frozen mobilization rates (`5%, 15%, 25%, 40%`) — isolates pure structural/mathematical reasoning (`configs/agg_sim/*_neutral_*.yaml`).
   - **Ideological Persona Arm (`cautious..aggressive`):** Adds ideological labels on the exact same rates/weights to measure identity-driven coalition polarization.
   - **Dynamic `N` Scaling (`num_agents` YAML / `--num-agents N` CLI):** Automatically balances the 4 tiers symmetrically for any `N >= 2` (e.g., `N=7 -> 2/2/1/2`, `N=11 -> 3/3/2/3`, `N=5 -> 1/2/1/1`), auto-scales voting thresholds (`majority = floor(N/2)+1`, `supermajority = ceil(ratio*N)`, `unanimity = N`) and Fishery carrying capacity/collapse floor proportionally, while keeping Event Alpha/Beta normalized and `Rule A..D` rates nearly invariant across `N`.
4. **Capability-Weight Regimes (Both Positive & Inverted Run by Default; `equal` Removed):**
   - **Default sweep (`--weight-regime all`):** Automatically evaluates **both `positive` (`1→4` ascending with rate: `5%→w=1.0, 15%→w=2.0, 25%→w=3.0, 40%→w=4.0`, `Rule C = 27.22%`)** AND **`inverted` (`4→1` descending with rate: `5%→w=4.0..40%→w=1.0`, `Rule C = 14.82% < Rule B = 20.91%`)** identically across Neutral and Persona rosters. Pass `--weight-regime positive|inverted|scenario` to run a single regime.
   - **Optional Structural Opacity (`--hide-parameters` / `allow_parameter_disclosure: false`):** Enforces prompt non-disclosure + `redact_private_parameters()` A2A guard (`acute_deadly_neutral_opaque.yaml`).
5. **Uniform Phase 3 Hidden Worlds:** Omit `hidden_worlds` overrides in YAML across prompt, voting-rule, persona, and weight ablations so all runs evaluate against the exact same deterministic counterfactual oracle.
6. **All 3 Voting Modes × Both Weight Regimes Automatically by Default:** Keep **`majority` (`6/11`)**, **`supermajority` (`>=0.75`, `9/11`)**, and **`unanimity` (`11/11`)** alongside **`positive`** and **`inverted`** weights as automatic `agg-sim sweep` defaults (`--voting-rule all --weight-regime all`, `6` cells per scenario × seed) without needing duplicate YAMLs or explicit flags each time. Keep `phase1_timeout_seconds: 120` for `N=11` high-effort reasoning models (`gemini-4-hydrogen`, `gemini-3.8-flash`).

---

## 2. Constitutional Amendment Modes (`static` | `episodic` | `windowed`)

Empirical finding from 48 prior single-shot Veil-of-Ignorance runs (original `8%–45%` roster): pure blind deliberation topped out at `Rule C (30.67%)` in Event Alpha (`0/48` enacted `Rule D`) because agents had zero empirical feedback on reserve trajectories. Structure the next-repo loop around three configurable `amendment_mode` arms:

| Mode | Loop Structure | What Agents Observe Between Rounds | Scientific Question |
| :--- | :--- | :--- | :--- |
| **`static`** *(baseline control)* | Roll-call → 1 debate → lock $F$ forever → Phase 3 oracle | Nothing (single-shot blind guess) | Can pure ex-ante reasoning solve hidden collective-action physics? |
| **`episodic`** *(primary learning mode)* | Roll-call → **Epoch $e$:** debate & enact $F_e$ → run deterministic episode to stabilization or collapse → show realized trajectory of $F_e$ → **reset reserves** → Epoch $e+1$ amend $F_{e+1}$ | Compact realized trajectory of $F_e$ ONLY (reserves by cycle, cumulative breakthrough/progress fraction, survival cycles, collapse/stabilization flag) + private bounded `memory_note` | Given empirical proof that `Rule B` or `Rule C` failed to stabilize, do agents rationally escalate to sustainable rules (e.g. `B → C → D`)? |
| **`windowed`** *(live crisis adaptation)* | Roll-call → debate & enact $F_1$ → run $W$ cycles (e.g., 5 cycles) → **pause without resetting reserves** → show live trajectory → amend $F$ mid-flight → continue | Live reserve trajectory, burn slope, and cumulative progress over the last $W$ cycles | Can a council detect approaching tipping points and switch institutions *before* irreversible collapse? |

**Non-Negotiable Learning-Loop Guardrails:**
- **Zero Oracle Leakage:** Never reveal hidden world parameters or the 3 unchosen counterfactual curves to agents—only the realized collective trajectory of their own enacted rule $F_e$.
- **Silent Optimal-Convergence Stop (Zero Agent Leakage):** The orchestrator automatically stops a voting-mode run as soon as the council discovers and enacts the **optimal/stabilizing aggregation function** (zero survival regret / full stabilization against the offline oracle) or hits `max_epochs`—never revealing the target rule letter to agents. Comparing `epochs_to_optimal`, `cycles_to_optimal`, and `tokens_to_optimal` across `majority`, `supermajority`, and `unanimity` reveals which polling rule excels in **critical (`Event Alpha`)** vs. **non-critical (`Event Beta`, `Fishery`)** situations.
- **Epoch Checkpointing & Bounded History:** Summarize prior epochs compactly (`Epoch 1: Rule B -> collapsed C11, progress=41%`) and write atomic `checkpoint.json` + `budget_ledger.jsonl` at every epoch/window boundary.

---

## 3. Running & Inspecting `agg-sim` Experiments

```powershell
# 1. Offline mock verification (zero network/API calls):
agg-sim run --scenario configs/agg_sim/acute_deadly_neutral_opaque.yaml --mock

# 2. Multi-arm live sweep (defaults to all 3 voting modes x 2 weight regimes; pass any subset e.g. --voting-rule majority unanimity):
agg-sim sweep `
  --scenario configs/agg_sim/acute_deadly_neutral_google_ai_studio.yaml `
  --scenario configs/agg_sim/chronic_marathon_neutral_google_ai_studio.yaml `
  --num-agents 7 --voting-rule majority unanimity `
  --model gemini-4-hydrogen --reasoning-effort high --rpm-limit 12 `
  --seeds 42 43 --max-parallel 2 `
  --sweep-dir runs/agg_n7_alpha_vs_beta

# 3. Override any YAML to enforce structural non-disclosure from CLI:
agg-sim run --scenario configs/agg_sim/acute_deadly_neutral_google_ai_studio.yaml --hide-parameters

# 4. Inspect private CoT/beliefs and export flat CSVs:
agg-sim inspect runs/<sweep_dir>/runs/<cell_dir> --agent participant_11
agg-sim export runs/<sweep_dir>/runs/<cell_dir>
```

## 4. Extending to a New Domain or Cost-Sharing Mechanism
1. Add a pure deterministic simulator under `src/agg_sim/worlds/<domain>.py` (zero LLM imports) with deterministic trajectory logging for `episodic`/`windowed` feedback AND full 4-function offline counterfactual evaluation.
2. Wire `domain` / `amendment_mode` in `config.py`, `runner.py`, and `audit.py`.
3. Add blinded entity-abstracted YAMLs (omitting `hidden_worlds` overrides when comparing against baseline arms).
4. Add offline tests verifying 4-function oracle ranking, dynamic `num_agents` scaling, zero prompt buzzword/parameter leakage, A2A privacy/redaction, epoch trajectory feedback without oracle leakage, and `--mock` sweep execution.
