# Next-Repository Blueprint: Iterative Constitutional Learning Lab

Consolidated empirical findings from this repository (**54 offline tests**, seasonal `fishing-sim` CPR sweeps, and **48 live `N=11` `agg-sim` constitutional runs**) plus the exact architectural specification for starting the next repository from scratch.

---

## 1. Consolidated Empirical Findings (Why the Architecture Must Evolve)

Across `48` live `N = 11` Veil-of-Ignorance constitutional runs (`gemini-3.8-flash` & `gemini-4-hydrogen`, `0` JSON repairs/truncations across the capability suite):

| Experiment Wave | Model | N Runs | What Changed | Core Finding |
| :--- | :--- | :---: | :--- | :--- |
| **Wave 1: Persona Baseline (Event Alpha vs. Beta)** | `gemini-3.8-flash` | 8 | `3C/3M/2Am/3Ag`, `unanimity` vs. `majority` | **8/8 locked `Rule B (23.91%)`** — Condorcet centrism (`0.00` regret in Beta; `39.25 s` catastrophic regret in Alpha). |
| **Wave 2: Model Scaling** | `gemini-4-hydrogen` | 8 | Upgraded reasoning model on identical Wave 1 setup | **8/8 still locked `Rule B (23.91%)`** — individual intelligence alone does not escape institutional lock-in. |
| **Wave 3: Neutral-Prior Ablation** | `gemini-4-hydrogen` | 8 | Stripped ideological labels (`tier_1..4`, same rates/weights) | **`2/2` Event Alpha `majority` switched to `Rule C (30.67%)`** (`5.2×` welfare, `trust +0.16`) via emergent procedural filibusters; `unanimity` fell into a Cycle-1 herding trap (`0/11` disclosures). |
| **Wave 4: Intensified Political Urgency (2×2)** | `gemini-4-hydrogen` | 8 | Purely political urgency brief, Neutral vs. Persona | **Neutral: `3/4 Rule C`** (including first `100% unanimity` breakaway via `10/11` disclosures); **Persona: `0/4 Rule C`** (`6–5` party-line splits). |
| **Wave 5: 4-Arm Capability-Weight & Opacity Curve** | `gemini-4-hydrogen` | 16 *(12 new + 4 Wave 4)* | `Positive (1→4)`, `Equal (w=1)`, `Inverted (4→1)`, `Opaque` (`allow_parameter_disclosure=false`) | 1. **Exact Opacity Cost:** `0` redactions (100% compliance) yet **`-80.9%` welfare (`2,663.8 → 507.8`)** & **`-0.23` majority trust (`0.91 → 0.68`)**.<br>2. **100% Correlation Tracking:** `Inverted` (`Rule C=17.39%`) drew **`0/44` `Rule C` votes**.<br>3. **First-Ever Neutral `Rule D (45%)` Votes & Decoy Effect:** `Equal (w=1)` lifted `Rule D` valuation up to `0.51` and sparked **2 neutral `Rule D` votes** (`D=0.82, 0.78`), yet fellow `45%` peers still rejected uniform `45%` draw without empirical feedback. |

**Bottom Line (`0/48` enacted `Rule D`):** Under single-shot blind lock-in (`static`), even frontier neutral councils top out at `Rule C (30.67%)` because agents cannot observe whether their initial guess actually stabilizes the hazard or drains reserves.

---

## 2. Next-Repo Redesign: Iterative Constitutional Learning (`amendment_mode`)

Replace single-shot irrevocable lock-in with a configurable **3-mode constitutional engine** while keeping all proven A2A isolation, logging, sweep, and PDF reporting pipelines intact:

### Mode A: `static` *(Baseline Control)*
Phase 1 roll-call → single Phase 2 debate → lock $F$ forever → Phase 3 deterministic 5-function counterfactual oracle.

### Mode B: `episodic` *(Primary Learning Default — Trial → Observe Trajectory → Reset & Amend)*
```text
Phase 1: Roll-Call Headcount (verified N, fail-fast)
   │
   ▼
Epoch e = 1 .. max_epochs:
  1. Deliberation (Phase 2 round-robin debate, configurable voting_rule + voluntary opt_out) -> enact rule F_e
  2. Deterministic Operational Rollout of F_e (zero LLM calls) until stabilization or collapse
  3. Public Realized Trajectory Feedback (NO hidden parameters, NO unchosen counterfactuals):
       e.g., "Epoch 1 enacted Rule B (23.91%): reserves fell 1000 -> 142 (collapsed at Cycle 11/50);
              cumulative breakthrough progress reached 41% before failure."
  4. Private Subjective Memory Update (bounded per-epoch memory_note + forecast-vs-outcome ledger)
  5. Atomic Checkpoint + Budget Ledger (`checkpoint.json`, `budget_ledger.jsonl`)
  6. Domain-Agnostic Stopping Check:
       Stop if F_e stabilized & survived target horizon (or repeated unchanged post-stabilization),
       OR quorum aborted, OR max_epochs reached, OR progressive budget cap hit.
  7. Reset reserves/hazard -> proceed to Epoch e+1 amendment debate (testing B -> C -> D convergence!)
   │
   ▼
Offline Researcher-Only 5-Function Counterfactual Oracle:
  Computes exact Epoch-by-Epoch Constitutional Regret Decay (Regret_1 -> Regret_2 -> ... -> Regret_E).
```

### Mode C: `windowed` *(Live Mid-Crisis Amendment)*
Run $W$ cycles (e.g., `window_size = 5`) under $F_e$, pause **without resetting reserves**, report the live reserve slope and cumulative progress over the past $W$ cycles, and convene an amendment round so the council can switch $F$ mid-flight before crossing the collapse floor.

### Non-Negotiable Scientific Guardrails
1. **Visible Realized Trajectory, Zero Oracle Leakage:** Agents observe *only* the collective trajectory of the rule they actually enacted—never hidden equations (`hazard_attrition`, `breakthrough_exponent`, `collapse_threshold`) or the 4 unchosen counterfactual curves.
2. **Domain-Agnostic Stopping Criterion:** Never prompt agents with a target rule letter (`"keep switching until you pick Rule D"`). Stopping depends solely on empirical survival/stabilization or epoch/quorum bounds.
3. **Bounded Multi-Epoch Context & Checkpointing:** Render prior epochs as compact 1-line summaries plus the latest `memory_note` (`<= 240` chars), and save atomic `checkpoint.json` between epochs so progressive `--max-total-tokens` / `--max-cost-usd` never clip CoT mid-turn.

---

## 3. Six Priority Experiments for the New Repository

Synthesizing our 48-run ablations and the `261218` review:
1. **Iterative Constitutional Learning (`static` vs. `episodic` vs. `windowed`):** Measure rule transition paths ($B \to C \to D$), epochs-to-stabilization, regret decay, and belief-revision faithfulness ($\Delta\text{belief.rule\_scores}$).
2. **True Asymmetric Sandler Best-Shot Cost-Sharing:** Decouple collective breakthrough velocity ($\max_i p_i$) from uniform per-agent cost (`45%` uniform tax vs. vanguard-funded / proportional cost-sharing protecting low-tier baseline reserves).
3. **Equal Deliberation-Time Control:** Match debate cycle count between `unanimity` and `majority` (isolating voting-rule mechanics from the extra 1-cycle ratification window).
4. **Randomized Ideological Labels vs. Material Capabilities:** Decouple labels (`cautious..aggressive`) from rates (`8%..45%`) to distinguish genuine material conflict from label-following.
5. **Crisis-Information Variation:** Compare pure Veil of Ignorance vs. partial observable diagnostics (distinguishing rational precaution from bounded rationality).
6. **Cross-Model & Higher-Seed Replication:** Run `5–10+` seeds across at least 2–3 distinct LLM families (Gemini, DeepSeek-R1 / Claude via OpenRouter, Qwen3 via Brev/vLLM) + voluntary `opt_out` stress tests under asymmetric majorities (`7` high-rate vs. `4` low-rate).

---

## 4. Clean New-Repo Migration Checklist

When creating your brand-new repository from scratch, copy these portable assets directly:
- **Rules & Skills:** `.agents/` (includes `.agents/README.md`, both always-on rules under `.agents/rules/`, and all 7 streamlined skills under `.agents/skills/`).
- **Zero-Dependency Ready-to-Run Scripts (work immediately without importing old packages):**
  - `.agents/skills/agg-sim-supervisor-report/scripts/generate_agg_supervisor_report.py`
  - `.agents/skills/fishing-sim-supervisor-report/scripts/generate_supervisor_report.py`
  - `.agents/skills/cot-belief-instrumentation/scripts/export_traces_csv.py`
- **Reference Docs & Literature:** `project-docs/` (including this blueprint, `CODE_QUALITY_AUDIT.md`, papers, books, and conversation reviews).
- **Core Plumbing to Carry Forward (Clean Unified Package):** `InProcessA2ATransport` (deep JSON round-trip + privacy firewall + `wire_log_mode`), `OpenAICompatLLMClient` (`_PROVIDER_PRESETS` + `_REASONING_ADAPTERS` + `extra_body.google.thinking_config` + `install_windows_proactor_disconnect_filter`), `TokenBucketRateLimiter` (shared RPM/TPM + 429 cooldown), `redact_private_parameters`, atomic `checkpoint.json` + `budget_ledger.jsonl`, and resumable `manifest.jsonl` sweeps.
