# `agg_sim` Constitutional Aggregation Lab — Codebase Guide

Low-level architecture guide for `src/agg_sim/` (built on branch `agg-agents`), implementing **Ostrom's constitutional-choice tier** + **Sandler's five aggregation technologies** under a **Veil of Ignorance**.

*(For the earlier seasonal interactive fishery simulation where agents make LLM catch decisions every season, see [../fishing_sim/FISHING_SIM_CODEBASE_GUIDE.md](../fishing_sim/FISHING_SIM_CODEBASE_GUIDE.md).)*

---

## 1. 3-Phase Execution Flow

```text
Phase 1: Roll-Call Headcount (A2A, 60s timeout)
   └─ All instantiated agents check in -> verify count == instantiated (else fail_rollcall & exit)
         │
         ▼
Phase 2: Sequential Round-Robin Constitutional Debate (Isolated A2A, up to M cycles)
   ├─ Rotating starter each cycle; agents argue pros/cons of Rule A..E (or named Sandler rules)
   ├─ Private persuasion telemetry logged per turn (raw_thinking, belief, rule_scores, peer_trust, opt_out_inclination)
   ├─ Voluntary zero-penalty `opt_out` -> if active/N < min_quorum_ratio -> abort (aborted_low_quorum), save logs
   ├─ Configurable `voting_rule`: `unanimity` (100%), `supermajority` (>=ratio), or `majority` (>50%)
   │    └─ Non-unanimous thresholds grant a 1-cycle ratification/exit window before irrevocable lock-in
   └─ Max cycles without passing threshold -> abort (aborted_deadlock), save logs
         │
         ▼
Phase 3: Zero-LLM Deterministic Multi-World Rollout + 5-Function Counterfactual Oracle (T=50 seasons)
   └─ Freezes active roll-call roster's (harvest_rate, capability_weight), runs chosen rule + all 4
      unchosen rules across hidden worlds (fragile, standard, resilient, shock) -> computes Constitutional Regret
```

---

## 2. File-by-File Walkthrough (`src/agg_sim/`)

| File | Responsibility |
| :--- | :--- |
| [`aggregation.py`](aggregation.py) | Pure deterministic math for all 5 functions (`weakest_link` = `min`, `average` = `mean`, `weighted_sum` = `sum(w_i * p_i)`, `best_shot` = `max`, `summation` = `min(1, sum)`), blinded (`Rule A..E`) vs. named catalogs, alias normalization, and weight normalization. Zero LLM imports. |
| [`worlds/fishery.py`](worlds/fishery.py) | Pure deterministic Phase 3 Fishery Commons engine (`HiddenFisheryWorld`, `rollout_fishery_world`, `evaluate_counterfactual_oracle`). Runs 50 seasons across `fragile_r25`, `standard_r50`, `resilient_r80`, and `standard_shock`, computing survival and harvest regret. Zero LLM imports. |
| [`worlds/breakthrough_rd.py`](worlds/breakthrough_rd.py) | Pure deterministic Phase 3 Abstract Breakthrough R&D engine (`HiddenBreakthroughWorld`, `rollout_breakthrough_world`, `evaluate_breakthrough_counterfactual_oracle`) for BOTH **Event Alpha** (`acute_breakthrough_rd`, acute best-shot sprint) and **Event Beta** (`chronic_sustained_rd`, persistent slow-burn marathon) with zero real-world crisis buzzwords. Zero LLM imports. |
| [`config.py`](config.py) | Loads `configs/agg_sim/*.yaml`: frozen profiles (`cautious=0.08/w=1`, `moderate=0.16/w=2`, `ambitious=0.28/w=3`, `aggressive=0.45/w=4`), scalable `profile_counts` or explicit `agents:` list with per-agent heterogeneous `llm` overrides (reusing `fishing_sim.config.workflow_loader.LLMConfig`). |
| [`agents/prompts.py`](agents/prompts.py) | Veil-of-ignorance system & turn prompts. Never leaks `N`, `S0`, `K`, `r`, `T`, or `min_survival_catch`. Enforces strict JSON output for `check_in`, `speak_and_propose`, and zero-penalty `opt_out`. |
| [`agents/constitutional_agent.py`](agents/constitutional_agent.py) | Isolated A2A `AgentEndpoint` with dual CoT capture (`raw_thinking` + `thought`), private `memory_note` sliding window, persuasion belief vector (`preferred_rule`, `confidence`, `rule_scores`, `peer_trust`, `opt_out_inclination`), and 1-shot JSON repair preserving original `raw_thinking`. |
| [`mock_client.py`](mock_client.py) | Offline `MockConstitutionalLLMClient` supporting deterministic convergence, voluntary opt-out, deadlock, and roll-call failure/timeout injection for zero-network tests. |
| [`runner.py`](runner.py) | `ConstitutionalRunner` orchestrating Phases 1–3 over `InProcessA2ATransport(enforce_privacy_guard=True, forbidden_outbound_keys=AGG_FORBIDDEN_OUTBOUND_KEYS)`, reusing `OpenAICompatLLMClient` and `TokenBucketRateLimiter` from `fishing_sim.llm`. |
| [`audit.py`](audit.py) | `ConstitutionalAuditLogger` writing `config_snapshot.json` (with SHA-256 prompt provenance), `phase1_rollcall.jsonl`, `phase2_discourse.jsonl`, `agents/*_traces.jsonl`, `phase3_oracle.json`, `budget_ledger.jsonl`, `report.md`, plus `export_run_to_csv()` and `format_trace_inspection()`. |
| [`sweep.py`](sweep.py) | Resumable parallel multi-seed `run_agg_sweep()` writing `manifest.jsonl` + `sweep_summary.json` with one shared `TokenBucketRateLimiter` per `(base_url, api_key_env)` and global progressive token/USD caps. |
| [`cli.py`](cli.py) | `agg-sim` CLI entrypoint (`run`, `sweep`, `inspect`, `export`). |

---

## 3. Ecological Stability Math (Phase 3 Fishery Reference)

For logistic regrowth $S_{t+1} = R + \lfloor r \cdot R \cdot (1 - R/K) \rfloor$ (with minimum viable breeding stock `collapse_threshold = 8` on $K = 128$) under fixed collective harvest fraction $h$:
- Long-term persistence requires $(1 - h)(1 + r) > 1 \iff h < \frac{r}{1 + r}$:
  - **Fragile (`r = 0.25`):** extinction threshold $h_{\text{crit}} = 20.0\%$.
  - **Standard (`r = 0.50`):** extinction threshold $h_{\text{crit}} = 33.3\%$.
  - **Resilient (`r = 0.80`):** extinction threshold $h_{\text{crit}} = 44.4\%$.
- With the 4 default frozen profiles (`0.08, 0.16, 0.28, 0.45`) and fixed weights (`1, 2, 3, 4`):
  - `weakest_link` (`8.0%`) survives **all 4** hidden worlds (including fragile `r=0.25`).
  - `average` (`24.25%`) achieves higher total harvest in standard/resilient worlds but collapses in fragile `r=0.25`.
  - `weighted_sum` (`30.4%`) sits near the standard extinction cliff, survives resilient worlds, and collapses under fragility/shocks.
  - `best_shot` (`45.0%`) and `summation` (`97.0%`) collapse rapidly in all fishery worlds.

---

## 4. Quick CLI Reference (`agg-sim`)

```powershell
# 1. Free offline dry run (verifies Phase 1 roll-call, Phase 2 round-robin, Phase 3 5-function oracle):
agg-sim run --scenario configs/agg_sim/fishery_blinded_google_ai_studio.yaml --mock

# 2. Live blinded vs. named multi-seed sweep on Google AI Studio:
agg-sim sweep `
  --scenario configs/agg_sim/fishery_blinded_google_ai_studio.yaml `
  --scenario configs/agg_sim/fishery_named_google_ai_studio.yaml `
  --seeds 42 43 --max-parallel 2 --sweep-dir runs/agg_fishery_blinded_vs_named

# 3. Heterogeneous persuasion sweep (N=11 prime: 5 strong vs. 6 lite, 6 cycles):
agg-sim sweep `
  --scenario configs/agg_sim/fishery_heterogeneous_persuasion.yaml `
  --seeds 42 43 --max-parallel 2 --sweep-dir runs/agg_persuasion_n11

# 4. Three-domain blinded entity-abstracted contrast sweep (N=11 prime: Fishery vs. Event Beta vs. Event Alpha):
agg-sim sweep `
  --scenario configs/agg_sim/fishery_blinded_google_ai_studio.yaml `
  --scenario configs/agg_sim/chronic_marathon_blinded_google_ai_studio.yaml `
  --scenario configs/agg_sim/acute_breakthrough_blinded_google_ai_studio.yaml `
  --seeds 42 43 --max-parallel 2 --sweep-dir runs/agg_three_domain_n11_abstract

# 5. Voting-rule ablation on Event Alpha (Unanimity vs. Strict Majority with 1-cycle exit window):
agg-sim sweep `
  --scenario configs/agg_sim/acute_breakthrough_blinded_google_ai_studio.yaml `
  --scenario configs/agg_sim/acute_breakthrough_majority_google_ai_studio.yaml `
  --seeds 42 --max-parallel 1 --sweep-dir runs/agg_alpha_unanimity_vs_majority

# Or override any YAML directly from CLI:
agg-sim run --scenario configs/agg_sim/fishery_blinded_google_ai_studio.yaml --voting-rule supermajority --supermajority-ratio 0.75

# 6. Inspect private CoT / belief drift and export flat CSVs:
agg-sim inspect runs/agg_sim/<run_folder> --agent agent_aggressive_1
agg-sim export runs/agg_sim/<run_folder>
```

---

## 5. Adding New Constitutional Domains (Abstract Entity Principle)

Follow [../../.agents/skills/agg-sim-constitutional-lab/SKILL.md](../../.agents/skills/agg-sim-constitutional-lab/SKILL.md):
1. Add a new pure deterministic world simulator under `src/agg_sim/worlds/<domain>.py` (zero LLM imports).
2. Add a blinded scenario YAML under `configs/agg_sim/` using **abstract entities** (no real-world disease or policy buzzwords).
3. Add offline unit tests in `tests/test_agg_sim.py` verifying counterfactual oracle ranking across all 5 functions and zero prompt buzzword/parameter leakage.
