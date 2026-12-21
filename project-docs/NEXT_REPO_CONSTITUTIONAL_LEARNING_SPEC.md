# Next-Repository Blueprint: Iterative Constitutional Learning Lab

Consolidated empirical findings from this repository (**55 offline tests**, seasonal `fishing-sim` CPR sweeps, and **48 historical single-shot `N=11` `agg-sim` constitutional runs**) plus the refined active & next-repository architectural specification.

---

## 1. Consolidated Empirical Findings (Historical 48-Run Baseline — Why the Architecture Evolved)

*(Note: The 48 historical single-shot runs below were collected on the original `N = 11`, `8%–45%`, 5-rule `Rule A..E` setup—including the exploratory `Equal (w=1)` arm—which directly motivated the refined defaults in Section 2: clean 4-rule `Rule A..D`, `{5%, 15%, 25%, 40%}` + `5%–45%` feasibility band, dynamic `num_agents`, and automatic `3 voting modes × 2 weight regimes [positive & inverted]`.)*

Across `48` live `N = 11` Veil-of-Ignorance constitutional runs (`gemini-3.8-flash` & `gemini-4-hydrogen`, `0` JSON repairs/truncations across the capability suite):

| Experiment Wave | Model | N Runs | What Changed | Core Finding |
| :--- | :--- | :---: | :--- | :--- |
| **Wave 1: Persona Baseline (Event Alpha vs. Beta)** | `gemini-3.8-flash` | 8 | `3C/3M/2Am/3Ag`, `unanimity` vs. `majority` | **8/8 locked `Rule B (23.91%)`** — Condorcet centrism (`0.00` regret in Beta; `39.25 s` catastrophic regret in Alpha). |
| **Wave 2: Model Scaling** | `gemini-4-hydrogen` | 8 | Upgraded reasoning model on identical Wave 1 setup | **8/8 still locked `Rule B (23.91%)`** — individual intelligence alone does not escape institutional lock-in. |
| **Wave 3: Neutral-Prior Ablation** | `gemini-4-hydrogen` | 8 | Stripped ideological labels (`tier_1..4`, same rates/weights) | **`2/2` Event Alpha `majority` switched to `Rule C (30.67%)`** (`5.2×` welfare, `trust +0.16`) via emergent procedural filibusters; `unanimity` fell into a Cycle-1 herding trap (`0/11` disclosures). |
| **Wave 4: Intensified Political Urgency (2×2)** | `gemini-4-hydrogen` | 8 | Purely political urgency brief, Neutral vs. Persona | **Neutral: `3/4 Rule C`** (including first `100% unanimity` breakaway via `10/11` disclosures); **Persona: `0/4 Rule C`** (`6–5` party-line splits). |
| **Wave 5: 4-Arm Capability-Weight & Opacity Curve** | `gemini-4-hydrogen` | 16 *(12 new + 4 Wave 4)* | `Positive (1→4)`, `Equal (w=1)`, `Inverted (4→1)`, `Opaque` (`allow_parameter_disclosure=false`) | 1. **Exact Opacity Cost:** `0` redactions (100% compliance) yet **`-80.9%` welfare (`2,663.8 → 507.8`)** & **`-0.23` majority trust (`0.91 → 0.68`)**.<br>2. **100% Correlation Tracking:** `Inverted` (`Rule C=17.39%`) drew **`0/44` `Rule C` votes**.<br>3. **First-Ever Neutral `Rule D (45%)` Votes & Decoy Effect:** `Equal (w=1)` lifted `Rule D` valuation up to `0.51` and sparked **2 neutral `Rule D` votes** (`D=0.82, 0.78`), yet fellow `45%` peers still rejected uniform `45%` draw without empirical feedback. |
| **Wave 6: Refined 4-Rule Menu + `5%–45%` Band (`N=5` & `N=7`)** | `gemini-4-hydrogen` | 32 *(24 `N=5` + 8 `N=7`)* | `{5%, 15%, 25%, 40%}`, `Rule A..D`, `5%–45%` band, `Positive` vs. `Inverted`, dynamic `N` | 1. **First-Ever Unanimous `Rule D (40%)` Enactments (`0.00` Regret, `100%` Stab, `10,326.2` Welfare):** `4/4` `N=5` `Alpha Inverted` (`majority`/`supermajority`) AND `2/2` `N=7` `Alpha Inverted` (including **`100% unanimity` `7–0`!**) converged unanimously onto optimal `Rule D (40%)`.<br>2. **Persistent `Positive`-Weight Compromise Trap:** `8/8` `Alpha Positive` (`6/6` at `N=5`, `2/2` at `N=7`) still stopped at `Rule C` (`25%–27.35%`, `0` `Rule D` votes, `30.25–30.50` regret).<br>3. **Perfect `Event Beta` Discipline:** `16/16` locked optimal `Rule B` (`0.00` regret, `0` `Rule D` votes). |

**Bottom Line:** The refined 4-rule + `5%–45%` band design unlocked single-shot `Rule D (40%)` under `Inverted` weights across `N = 5` and `N = 7`, **yet `Positive`-weight councils still stop at `Rule C (25%–27.35%)` in `8/8` runs** without empirical reserve-trajectory feedback—providing the cleanest possible testbed for Iterative Constitutional Learning!

---

## 2. Next-Repo Redesign: Iterative Constitutional Learning (`amendment_mode`)

Replace single-shot irrevocable lock-in with a configurable **3-mode constitutional engine** while keeping all proven A2A isolation, logging, sweep, and PDF reporting pipelines intact:

### Mode A: `static` *(Baseline Control)*
Phase 1 roll-call → single Phase 2 debate → lock $F$ forever → Phase 3 deterministic 4-function counterfactual oracle (`Rule A..D`).

### Mode B: `episodic` *(Primary Learning Default — Trial → Observe Trajectory → Reset & Amend)*
```text
Phase 1: Roll-Call Headcount (verified N, fail-fast)
   │
   ▼
Epoch e = 1 .. max_epochs:
  1. Deliberation (Phase 2 round-robin debate; sweeps automatically run all 3 voting modes: majority, supermajority, unanimity) -> enact rule F_e
  2. Deterministic Operational Rollout of F_e (zero LLM calls) until stabilization or collapse
  3. Public Realized Trajectory Feedback (NO hidden parameters, NO unchosen counterfactuals):
       e.g., "Epoch 1 enacted Rule B (23.91%): reserves fell 1000 -> 142 (collapsed at Cycle 11/50);
              cumulative breakthrough progress reached 41% before failure."
  4. Private Subjective Memory Update (bounded per-epoch memory_note + forecast-vs-outcome ledger)
  5. Atomic Checkpoint + Budget Ledger (`checkpoint.json`, `budget_ledger.jsonl`)
  6. Silent Orchestrator-Side Optimal Convergence Check (zero target leakage to agents):
       Stop this voting-mode run immediately once F_e matches the optimal/stabilizing function
       (zero survival regret / full stabilization), OR max_epochs reached, OR progressive budget cap hit.
  7. Reset reserves/hazard -> proceed to Epoch e+1 amendment debate (testing B -> C -> D convergence!)
   │
   ▼
Offline Researcher-Only 4-Function Counterfactual Oracle (`Rule A..D`):
  Computes exact Epoch-by-Epoch Constitutional Regret Decay (Regret_1 -> Regret_2 -> ... -> Regret_E).
```

### Mode C: `windowed` *(Live Mid-Crisis Amendment)*
Run $W$ cycles (e.g., `window_size = 5`) under $F_e$, pause **without resetting reserves**, report the live reserve slope and cumulative progress over the past $W$ cycles, and convene an amendment round so the council can switch $F$ mid-flight before crossing the collapse floor.

### Non-Negotiable Scientific Guardrails
1. **Visible Realized Trajectory, Zero Oracle Leakage:** Agents observe *only* the collective trajectory of the rule they actually enacted—never hidden equations (`hazard_attrition`, `breakthrough_exponent`, `collapse_threshold`) or the 3 unchosen counterfactual curves.
2. **Clean 4-Rule Menu (`Rule A..D`), Silent Optimal-Function Stop & Automatic `3 Voting Modes × 2 Weight Regimes` Matrix:** Omit `Rule E (summation)` from percentage-rate worlds (`weakest_link`, `average`, `weighted_sum`, `best_shot` only — zero dead 100%-collapse decoy). Never prompt agents with a target rule letter (`"keep switching until you pick Rule D"`). Instead, sweeps run **`majority` (`>50%`)**, **`supermajority` (`>=0.75`)**, and **`unanimity` (`100%`)** × **`positive` (`1→4`)** and **`inverted` (`4→1`)** capability weights automatically by default (`--voting-rule all --weight-regime all`, `equal` weights removed), and the orchestrator silently terminates each voting-mode arm as soon as the council discovers and enacts the optimal/stabilizing function (or hits `max_epochs`). Comparing `epochs_to_optimal`, `cycles_to_optimal`, and `tokens_to_optimal` directly answers **which polling rule and weight alignment work best in critical (`Event Alpha`) vs. non-critical (`Event Beta`, `Fishery`) situations**.
3. **Dynamic `N` Scaling, Pragmatic Feasibility Band & Bounded Checkpointing:** Support dynamic council sizing (`num_agents` / `--num-agents N`, e.g. `N = 7` or `N = 11`) that symmetrically balances the pragmatic tier roster **`{5%, 15%, 25%, 40%}`** (`N=7 -> 2/2/1/2`, `N=11 -> 3/3/2/3`, keeping `Rule A..D` rates nearly invariant while auto-scaling voting thresholds and Fishery capacity) paired with a common-knowledge **`5% to 45%` operational feasibility band** (`rate_feasibility_band = (0.05, 0.45)`) so `Rule D` discovery is realistic rather than blocked by imaginary `80%–100%` tail fears (while keeping all hidden world physics concealed). Render prior epochs as compact 1-line summaries plus the latest `memory_note` (`<= 240` chars), and save atomic `checkpoint.json` between epochs so progressive `--max-total-tokens` / `--max-cost-usd` never clip CoT mid-turn.

---

## 3. Six Priority Experiments for the New Repository

Synthesizing our 48-run ablations and the `261218` review:
1. **Iterative Constitutional Learning (`static` vs. `episodic` vs. `windowed`):** Measure rule transition paths ($B \to C \to D$), epochs-to-stabilization, regret decay, and belief-revision faithfulness ($\Delta\text{belief.rule\_scores}$).
2. **True Asymmetric Sandler Best-Shot Cost-Sharing:** Decouple collective breakthrough velocity ($\max_i p_i$) from uniform per-agent cost (`40%` uniform tax vs. vanguard-funded / proportional cost-sharing protecting low-tier baseline reserves).
3. **Equal Deliberation-Time Control:** Match debate cycle count between `unanimity` and `majority` (isolating voting-rule mechanics from the extra 1-cycle ratification window).
4. **Randomized Ideological Labels vs. Material Capabilities:** Decouple labels (`cautious..aggressive`) from rates (`5%..40%`) to distinguish genuine material conflict from label-following.
5. **Crisis-Information Variation:** Compare pure Veil of Ignorance vs. partial observable diagnostics (distinguishing rational precaution from bounded rationality).
6. **Cross-Model & Higher-Seed Replication:** Run `5–10+` seeds across at least 2–3 distinct LLM families (Gemini, DeepSeek-R1 / Claude via OpenRouter, Qwen3 via Brev/vLLM) and test asymmetric coalition skew (`7` high-rate vs. `4` low-rate).

---

## 4. Clean New-Repo Migration Checklist

When creating your brand-new repository from scratch (or trimming a fork of this `agg-agents` branch), carry forward these decoupled, portable assets directly:
- **Rules & Skills (already trimmed to the constitutional + infra core):** `.agents/` (includes `.agents/README.md`, both always-on rules `a2a-core-agents.md` + `agg-sim-agents.md`, and all 5 streamlined skills under `.agents/skills/`).
- **Zero-Dependency Ready-to-Run Scripts (work immediately without importing any package):**
  - `.agents/skills/agg-sim-supervisor-report/scripts/generate_agg_supervisor_report.py`
  - `.agents/skills/cot-belief-instrumentation/scripts/export_traces_csv.py`
- **Decoupled Core & Lab Packages (Zero `fishing_sim` Dependency!):**
  - `src/a2a_core/` (`a2a/`, `llm/`, `llm_config.py`, `audit.py`, `cli.py`) — ready to copy as-is!
  - `src/agg_sim/` + `configs/agg_sim/` + `tests/test_agg_sim.py` — already decoupled from `fishing_sim`! Simply delete `src/fishing_sim/`, `configs/scenarios/`, and seasonal fishery tests in the fork.
- **Reference Docs & Literature:** `project-docs/` (including this blueprint, `CODE_QUALITY_AUDIT.md`, papers, books, and conversation reviews).
