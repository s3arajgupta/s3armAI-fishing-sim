# `agg_sim` Constitutional Aggregation Lab — Codebase Guide

Low-level architecture guide for `src/agg_sim/` (`agg-agents` branch), implementing **Ostrom's constitutional-choice tier** + **Sandler's 4 active rate-aggregation technologies (`Rule A..D`)** under a double-blind **Veil of Ignorance**.

*(For the seasonal interactive fishery simulation, see [../fishing_sim/FISHING_SIM_CODEBASE_GUIDE.md](../fishing_sim/FISHING_SIM_CODEBASE_GUIDE.md). For the next-repository **Iterative Constitutional Learning (`episodic` + `windowed`)** redesign, see [../../project-docs/NEXT_REPO_CONSTITUTIONAL_LEARNING_SPEC.md](../../project-docs/NEXT_REPO_CONSTITUTIONAL_LEARNING_SPEC.md).)*

---

## 1. Current 3-Phase Execution Flow (`static` Single-Shot Mode)

```text
Phase 1: Roll-Call Headcount (A2A, 60s default / 120s for N=11 high-effort models)
   └─ All instantiated agents check in -> verify count == instantiated (else failed_rollcall & exit)
         │
         ▼
Phase 2: Sequential Round-Robin Constitutional Debate (Isolated A2A, up to M cycles)
   ├─ Interleaved speaking order + rotating cycle starter; blinded Rule A..D (default) or named rules
   ├─ Optional structural non-disclosure (`allow_parameter_disclosure=false` / `--hide-parameters`):
   │    strict prompt ban + `redact_private_parameters()` A2A public-channel redaction guard
   ├─ Private telemetry logged per turn (raw_thinking, thought, belief, rule_scores, peer_trust)
   ├─ Configurable `voting_rule`: `unanimity` (100%), `supermajority` (>=ratio), or `majority` (>50%) — thresholds auto-scale with `N`
   │    └─ Non-unanimous thresholds grant a mandatory 1-cycle ratification window before lock-in
   └─ Max cycles without passing threshold -> abort (aborted_deadlock), save logs
         │
         ▼
Phase 3: Zero-LLM Deterministic Multi-World Rollout + 4-Function Counterfactual Oracle (T=50 cycles)
   └─ Freezes active roll-call roster's (harvest_rate, capability_weight), runs chosen rule + all 3
      unchosen rules across 4 uniform hidden stress worlds -> computes exact Constitutional Regret
```

---

## 2. File-by-File Walkthrough (`src/agg_sim/`)

| File | Responsibility |
| :--- | :--- |
| [`aggregation.py`](aggregation.py) | Pure deterministic math for the 4 active rate-aggregation functions (`weakest_link` = `min`, `average` = `mean`, `weighted_sum` = `sum(w_i * p_i)`, `best_shot` = `max`; `summation` omitted because summing rates clips to 100% collapse), blinded (`Rule A..D`) vs. named catalogs, alias normalization, and weight normalization. Zero LLM imports. |
| [`worlds/fishery.py`](worlds/fishery.py) | Pure deterministic Phase 3 Fishery Commons engine (`HiddenFisheryWorld`, `rollout_fishery_world`, `evaluate_counterfactual_oracle`) across `fragile_r25`, `standard_r50`, `resilient_r80`, `standard_shock`, dynamically scaling stock, capacity, and collapse threshold with `N`. Zero LLM imports. |
| [`worlds/breakthrough_rd.py`](worlds/breakthrough_rd.py) | Pure deterministic Phase 3 Abstract Breakthrough R&D engine for **Event Alpha** (`acute_breakthrough_rd`, acute best-shot sprint where `Rule D = 40%` stabilizes 100%) and **Event Beta** (`chronic_sustained_rd`, slow-burn marathon where `Rule B/C` stabilize 100%). Zero LLM imports. |
| [`config.py`](config.py) | Loads `configs/agg_sim/*.yaml`: pragmatic tier rates (`{0.05, 0.15, 0.25, 0.40}` across `cautious..aggressive` or neutral `tier_1..4`), `rate_feasibility_band` (`(0.05, 0.45)`), dynamic council sizing (`num_agents`, `compute_balanced_tier_counts()`, `resize_scenario_agents()`), `apply_weight_regime()` (`positive` `1..K` & `inverted` `K..1`), `allow_parameter_disclosure`, `voting_rule`, `supermajority_ratio`, interleaved `profile_counts` or explicit `agents:` list with per-agent heterogeneous `llm` overrides (importing `LLMConfig` cleanly from `src/a2a_core/llm_config.py`). |
| [`agents/prompts.py`](agents/prompts.py) | Double-blind Veil-of-Ignorance prompts with zero hidden world parameters or real-world crisis buzzwords; states the common-knowledge `5% to 45%` operational feasibility band and injects `STRICT NON-DISCLOSURE CHANNEL` instructions when `allow_parameter_disclosure=False`. |
| [`agents/constitutional_agent.py`](agents/constitutional_agent.py) | Isolated A2A `AgentEndpoint` with dual CoT capture (`raw_thinking` + `thought`), private `memory_note` window, persuasion belief vector (`preferred_rule`, `confidence`, `rule_scores`, `peer_trust`), SHA-256 prompt hashing (`a2a_core.audit.sha256_text`), and 1-shot JSON repair preserving original `raw_thinking`. |
| [`mock_client.py`](mock_client.py) | Offline `MockConstitutionalLLMClient` supporting deterministic convergence, deadlock, and roll-call failure/timeout injection for zero-network tests. |
| [`runner.py`](runner.py) | `ConstitutionalRunner` orchestrating Phases 1–3 over `a2a_core.a2a.transport.InProcessA2ATransport(enforce_privacy_guard=True, forbidden_outbound_keys=AGG_FORBIDDEN_OUTBOUND_KEYS)`, enforcing `redact_private_parameters()` when opaque, and using `OpenAICompatLLMClient`, `TokenBucketRateLimiter`, and `install_windows_proactor_disconnect_filter` from `a2a_core.llm`. |
| [`audit.py`](audit.py) | `ConstitutionalAuditLogger` writing `config_snapshot.json` (with SHA-256 provenance), `phase1_rollcall.jsonl`, `phase2_discourse.jsonl` (including `parameter_disclosure_redacted`), `agents/*_traces.jsonl`, `phase3_oracle.json`, `budget_ledger.jsonl`, `report.md`, plus `export_run_to_csv()` (unpacked `belief_score_*` & `belief_peer_trust_mean`) and `format_trace_inspection()`. Imports JSONL/CSV helpers from `a2a_core.audit`. |
| [`sweep.py`](sweep.py) | Resumable parallel multi-seed `run_agg_sweep()` writing `manifest.jsonl` + `sweep_summary.json` (including both `planned_cells` and `total_cells_in_manifest` across multi-pass appends) with one shared `TokenBucketRateLimiter` per `(base_url, api_key_env)` and cumulative progressive token/USD caps. |
| [`cli.py`](cli.py) | `agg-sim` CLI entrypoint (`run`, `sweep`, `inspect`, `export`), importing `add_shared_llm_args` / `collect_llm_override` from `a2a_core.cli` (zero imports from `fishing_sim`). |

---

## 3. Scenario Catalog (`configs/agg_sim/` — 13 YAMLs)

| Category | Scenario YAMLs | Purpose |
| :--- | :--- | :--- |
| **Fishery Commons** | `fishery_blinded_google_ai_studio.yaml`, `fishery_named_google_ai_studio.yaml`, `fishery_heterogeneous_persuasion.yaml` | Blinded vs. named rule ablation + heterogeneous reasoning persuasion (`gemini-3.8-flash` vs. `gemini-3.5-flash-lite`). |
| **Event Alpha & Beta (Persona)** | `acute_breakthrough_{blinded,majority}_google_ai_studio.yaml`, `chronic_marathon_{blinded,majority}_google_ai_studio.yaml` | `N=11` prime (`3C/3M/2Am/3Ag`, rates `{5%, 15%, 25%, 40%}`) Unanimity vs. Strict Majority contrast across acute sprint vs. chronic marathon. |
| **Neutral-Prior Tiers** | `acute_breakthrough_neutral_google_ai_studio.yaml`, `chronic_marathon_neutral_google_ai_studio.yaml` | Anonymized `participant_01..11` (`tier_1..4`, `{5%, 15%, 25%, 40%}`) isolating structural math from ideological labels. |
| **Intensified Political Urgency (2×2)** | `acute_deadly_neutral_google_ai_studio.yaml`, `acute_deadly_blinded_google_ai_studio.yaml` | Purely political urgency brief (no numbers or math hints) on uniform default Phase 3 oracle, comparing Neutral vs. Persona. |
| **Capability-Weight & Opacity Ablations** | `acute_deadly_neutral_inverted_weights.yaml`, `acute_deadly_neutral_opaque.yaml` *(paired with `acute_deadly_neutral_google_ai_studio.yaml`)* | Tests `Positive (1→4, Rule C=27.22%)`, `Inverted (4→1, Rule C=14.82% < Rule B=20.91%)`, and `Opaque` (`allow_parameter_disclosure=false`). |

---

## 4. Complete `agg-sim` CLI Reference

| Command & Key Flags | What It Does |
| :--- | :--- |
| `agg-sim run --scenario <yaml>` | Runs Phases 1–3 for one scenario. Supports `--seed`, `--runs-dir`, `--provider`, `--model`, `--base-url`, `--reasoning-effort`, `--reasoning-budget`, `--max-tokens`, `--rpm-limit`, `--tpm-limit`, `--label-mode`, `--voting-rule`, `--supermajority-ratio`, `--hide-parameters`, `--weight-regime` (`positive\|inverted`), `--num-agents <N>` (dynamically resizes council & auto-scales voting/fishery thresholds), `--max-debate-cycles`, `--phase3-seasons`, `--wire-log-mode`, `--max-cost-usd`, `--max-total-tokens`, `--mock`, `--quiet`. |
| `agg-sim sweep --scenario <yaml> [--scenario ...]` | Runs resumable parallel multi-seed sweeps (`--seeds`, `--sweep-dir`, `--max-parallel`, plus all shared flags above). Defaults to **`--voting-rule all --weight-regime all`** (`6` cells per scenario × seed) and accepts **multiple values** in one command (e.g. `--voting-rule majority unanimity --weight-regime positive`). `sweep_summary.json` tracks both `planned_cells` and `total_cells_in_manifest`. Re-running against the same `--sweep-dir` with a higher `--max-total-tokens` resumes `paused_budget_cap` cells idempotently. |
| `agg-sim inspect <run_dir> [--agent <id>] [--cycle <n>] [--no-raw-thinking]` | Pretty-prints private `RAW_THINKING`, `THOUGHT`, `BELIEF`, `MEMORY_NOTE`, and `ACTION_INPUT`. |
| `agg-sim export <run_dir> [--out-dir <dir>]` | Exports flat `traces.csv`, `discourse.csv`, and `oracle_worlds.csv` (or use standalone `.agents/skills/cot-belief-instrumentation/scripts/export_traces_csv.py` on a whole sweep). |

---

## 5. Historical 48-Run Single-Shot Baseline & Evolution to Current Defaults

Across 48 historical live `N=11` runs on the original `8%–45%`, 5-rule (`Rule A..E`) single-shot setup (`gemini-3.8-flash` & `gemini-4-hydrogen`):
- **Ideological personas** locked `Rule B (23.91%)` in **20/20** runs regardless of model scale or urgency.
- **Neutral tiers** escaped Condorcet centrism under transparent `majority` (`5/5` Event Alpha runs enacted `Rule C = 30.67%`, **5.2× higher welfare**), tracked inverted weights with **0/44 `Rule C` votes**, lost **`-80.9%` welfare** & **`-0.23` trust** purely from structural opacity (`0` redactions), and cast the **first two neutral `Rule D (45%)` votes** in the exploratory `Equal (w=1)` arm (since removed in favor of default `positive` + `inverted` sweeps).
- **Why the active defaults evolved (`0/48` enacted `Rule D`):** Pure ex-ante deliberation never locked `Rule D` without empirical reserve-trajectory feedback and feared imaginary `80%+` outliers—motivating the current cleanups (**4-rule `Rule A..D` menu**, **`{5%, 15%, 25%, 40%}` tiers + `5%–45%` feasibility band**, **dynamic `--num-agents N`**, and **automatic `3 voting modes × 2 weight regimes` sweeps**) and the next repository's **`episodic` & `windowed` Constitutional Learning** loop ([NEXT_REPO_CONSTITUTIONAL_LEARNING_SPEC.md](../../project-docs/NEXT_REPO_CONSTITUTIONAL_LEARNING_SPEC.md)). Generate supervisor briefings anytime via [agg-sim-supervisor-report](../../.agents/skills/agg-sim-supervisor-report/SKILL.md).
