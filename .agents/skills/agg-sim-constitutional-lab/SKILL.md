---
name: agg-sim-constitutional-lab
description: >-
  Guides designing, running, and extending Veil-of-Ignorance constitutional
  aggregation and Iterative Constitutional Learning experiments (Phase 1 roll-call,
  Phase 2 round-robin debate with configurable voting rules, structural
  non-disclosure, and zero-penalty opt-out, plus static/episodic/windowed
  trajectory feedback and zero-LLM deterministic 5-function counterfactual
  oracles) based on Ostrom and Sandler. Use when configuring agg-sim sweeps,
  running capability/opacity ablations, or building iterative rule-switching
  constitutional learning in a new repository.
---

# Constitutional Aggregation & Learning Lab (`agg-sim`)

Use this runbook to design and scale Veil-of-Ignorance constitutional-choice experiments—both **single-shot static baselines** (current `src/agg_sim/`) and **Iterative Constitutional Learning loops** (`episodic` and `windowed` trajectory feedback with rule switching for the next repository).

## References & Rules

- [Constitutional Lab Invariants](../../rules/agg-sim-agents.md) — Double-blind rules/entities, structural non-disclosure, `static` vs. `episodic` / `windowed` learning invariants, and zero-oracle-leakage guarantees.
- [Codebase Guide](../../../src/agg_sim/CODEBASE_GUIDE.md) — Current `src/agg_sim/` module map, 14 scenario YAMLs, and CLI reference.
- [Sandler World Blueprints](./references/sandler_aggregation_worlds.md) — Deterministic physics for Fishery Commons, Event Alpha, Event Beta, Asymmetric Best-Shot Cost-Sharing, Perimeter Defense, and Additive Mitigation.

---

## 1. Experiment Design Controls (Refined Across 48 Live Runs)

1. **Double-Blind Rules & Entity Abstraction:** Always default to `label_mode: blinded` (`Rule A..E`) and abstract entities (`Event Alpha`, `Event Beta`, `shared operational reserves`, `technical breakthrough`) with zero real-world disease or policy buzzwords.
2. **Sparser, Purely Political Urgency Briefs:** Keep urgency qualitative and free of numbers or math-shape hints (`"super-linear"`, `"critical-mass"`).
3. **Neutral Capability Tiers vs. Ideological Personas:**
   - **Neutral Baseline (`tier_1..4`, anonymized `participant_01..11`):** Identical survival/welfare objective with diverse frozen mobilization rates (`3×8%`, `3×16%`, `2×28%`, `3×45%`) — isolates pure structural/mathematical reasoning (`configs/agg_sim/*_neutral_*.yaml`).
   - **Ideological Persona Arm (`3C/3M/2Am/3Ag`):** Adds `cautious`, `moderate`, `ambitious`, `aggressive` labels on the exact same rates/weights to measure identity-driven coalition polarization.
4. **4-Arm Capability-Weight & Structural Opacity Curve:**
   - `Positive (1→4)` (`Rule C = 30.67%`): `acute_deadly_neutral_google_ai_studio.yaml`
   - `Equal (w=1)` (`Rule C == Rule B == 23.91%`): `acute_deadly_neutral_equal_weights.yaml`
   - `Inverted (4→1)` (`Rule C = 17.39% < Rule B`): `acute_deadly_neutral_inverted_weights.yaml`
   - `Opaque (Hidden)` (`allow_parameter_disclosure: false` / `--hide-parameters` + `redact_private_parameters()` A2A guard): `acute_deadly_neutral_opaque.yaml`
5. **Uniform Phase 3 Hidden Worlds:** Omit `hidden_worlds` overrides in YAML across prompt, voting-rule, persona, and weight ablations so all runs evaluate against the exact same deterministic counterfactual oracle.
6. **Voting Rules & Quorum:** Compare `unanimity` (`11/11`), `supermajority` (`>=0.75`), and `majority` (`6/11` + 1-cycle ratification/exit window). Keep `phase1_timeout_seconds: 120` for `N=11` high-effort reasoning models (`gemini-4-hydrogen`, `gemini-3.8-flash`) and `min_quorum_ratio: 0.75`.

---

## 2. Constitutional Amendment Modes (`static` | `episodic` | `windowed`)

Empirical finding from 48 single-shot Veil-of-Ignorance runs: pure blind deliberation tops out at `Rule C (30.67%)` in Event Alpha (`0/48` enacted `Rule D = 45%`) because agents have zero empirical feedback on reserve trajectories. Structure the next-repo loop around three configurable `amendment_mode` arms:

| Mode | Loop Structure | What Agents Observe Between Rounds | Scientific Question |
| :--- | :--- | :--- | :--- |
| **`static`** *(baseline control)* | Roll-call → 1 debate → lock $F$ forever → Phase 3 oracle | Nothing (single-shot blind guess) | Can pure ex-ante reasoning solve hidden collective-action physics? |
| **`episodic`** *(primary learning mode)* | Roll-call → **Epoch $e$:** debate & enact $F_e$ → run deterministic episode to stabilization or collapse → show realized trajectory of $F_e$ → **reset reserves** → Epoch $e+1$ amend $F_{e+1}$ | Compact realized trajectory of $F_e$ ONLY (reserves by cycle, cumulative breakthrough/progress fraction, survival cycles, collapse/stabilization flag) + private bounded `memory_note` | Given empirical proof that `Rule B` or `Rule C` failed to stabilize, do agents rationally escalate to sustainable rules (e.g. `B → C → D`)? |
| **`windowed`** *(live crisis adaptation)* | Roll-call → debate & enact $F_1$ → run $W$ cycles (e.g., 5 cycles) → **pause without resetting reserves** → show live trajectory → amend $F$ mid-flight → continue | Live reserve trajectory, burn slope, and cumulative progress over the last $W$ cycles | Can a council detect approaching tipping points and switch institutions *before* irreversible collapse? |

**Non-Negotiable Learning-Loop Guardrails:**
- **Zero Oracle Leakage:** Never reveal hidden world parameters or the 4 unchosen counterfactual curves to agents—only the realized collective trajectory of their own enacted rule $F_e$.
- **Domain-Agnostic Stopping Rule:** Stop automatically when the enacted rule **stabilizes / survives the target horizon** (or repeats unchanged post-stabilization), reaches `max_epochs`, or drops below `min_quorum_ratio`. Never tell agents a target rule letter.
- **Epoch Checkpointing & Bounded History:** Summarize prior epochs compactly (`Epoch 1: Rule B -> collapsed C11, progress=41%`) and write atomic `checkpoint.json` + `budget_ledger.jsonl` at every epoch/window boundary.

---

## 3. Running & Inspecting `agg-sim` Experiments

```powershell
# 1. Offline mock verification (zero network/API calls):
agg-sim run --scenario configs/agg_sim/acute_deadly_neutral_opaque.yaml --mock

# 2. Multi-arm live sweep (Google AI Studio Tier 1, N=11):
agg-sim sweep `
  --scenario configs/agg_sim/acute_deadly_neutral_equal_weights.yaml `
  --scenario configs/agg_sim/acute_deadly_neutral_inverted_weights.yaml `
  --scenario configs/agg_sim/acute_deadly_neutral_opaque.yaml `
  --model gemini-4-hydrogen --reasoning-effort high --rpm-limit 12 `
  --voting-rule majority --seeds 42 43 --max-parallel 2 `
  --sweep-dir runs/agg_cap_ablation_n11_hydrogen_majority

# 3. Override any YAML to enforce structural non-disclosure from CLI:
agg-sim run --scenario configs/agg_sim/acute_deadly_neutral_google_ai_studio.yaml --hide-parameters

# 4. Inspect private CoT/beliefs and export flat CSVs:
agg-sim inspect runs/<sweep_dir>/runs/<cell_dir> --agent participant_11
agg-sim export runs/<sweep_dir>/runs/<cell_dir>
```

## 4. Extending to a New Domain or Cost-Sharing Mechanism
1. Add a pure deterministic simulator under `src/agg_sim/worlds/<domain>.py` (zero LLM imports) with deterministic trajectory logging for `episodic`/`windowed` feedback AND full 5-function offline counterfactual evaluation.
2. Wire `domain` / `amendment_mode` in `config.py`, `runner.py`, and `audit.py`.
3. Add blinded entity-abstracted YAMLs (omitting `hidden_worlds` overrides when comparing against baseline arms).
4. Add offline tests verifying 5-function oracle ranking, zero prompt buzzword/parameter leakage, A2A privacy/redaction, epoch trajectory feedback without oracle leakage, and `--mock` sweep execution.
