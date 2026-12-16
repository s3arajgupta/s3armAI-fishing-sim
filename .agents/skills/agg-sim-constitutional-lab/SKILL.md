---
name: agg-sim-constitutional-lab
description: >-
  Guides designing, running, and extending Veil-of-Ignorance 3-phase
  constitutional aggregation experiments (Phase 1 roll-call headcount, Phase 2
  sequential round-robin persuasion with voluntary zero-penalty opt-out, and
  Phase 3 zero-LLM deterministic 5-function counterfactual oracle) based on
  Ostrom's institutional theory and Sandler's aggregation technologies. Use when
  configuring agg-sim sweeps, adding new Phase 3 domains (e.g., abstract acute
  breakthrough Event Alpha, chronic slow-burn Event Beta, perimeter defense,
  Prisoner's Dilemma), or testing heterogeneous-model persuasion and adversarial
  prompts.
---

# Constitutional Aggregation Lab (`agg-sim`)

Use this runbook to design and scale Veil-of-Ignorance constitutional-choice experiments where isolated LLM agents discover group size via roll-call, debate and lock in ONE irrevocable aggregation function (`weakest_link`, `average`, `weighted_sum`, `best_shot`, `summation`), and get evaluated deterministically across hidden worlds and all 5 counterfactual functions.

## References & Codebase Docs

- [In-Folder Rules](../../../src/agg_sim/AGENTS.md) — Strict Veil-of-Ignorance, 60s roll-call gate, round-robin persuasion, zero-penalty opt-out, and privacy firewall invariants.
- [In-Folder Codebase Guide](../../../src/agg_sim/CODEBASE_GUIDE.md) — File-by-file walkthrough of `src/agg_sim/`, ecological stability math, and `agg-sim` CLI commands.
- [Sandler Aggregation Worlds Blueprints](./references/sandler_aggregation_worlds.md) — Mathematical blueprints for Fishery Commons, abstract Event Alpha (acute best-shot breakthrough), abstract Event Beta (chronic sustained marathon), Perimeter Defense (weakest-link), and Additive Abatement (summation).

## Step-by-Step Experimentation Workflow

### 1. Choose Scenario Design & Anti-Prior Controls
- **Double-Blind Rule & Entity Abstraction (Mandatory Default):**
  1. Always use `label_mode: blinded` (`Rule A..E`) — live blinded-vs-named sweeps confirmed blinded formulas eliminate superficial textbook snapping and produce richer institutional bargaining.
  2. Always **abstract domain entities** in agent-facing `domain_brief` and `persona_description` (e.g., `Event Alpha` fast-compounding hazard, `Event Beta` persistent slow-burning hazard, `shared operational reserves`, `technical breakthrough`) — NEVER inject real-world crisis names (`COVID-19`, `Tuberculosis`, `hospitals`, `vaccines`, `pandemics`) that trigger pre-trained media/policy priors.
- **Three-domain Sandler contrast suite (all blinded & entity-abstracted):**
  - `configs/agg_sim/fishery_blinded_google_ai_studio.yaml` (`fishery_commons` — subtractable CPR; `weakest_link` / `average` optimal)
  - `configs/agg_sim/chronic_marathon_blinded_google_ai_studio.yaml` (`chronic_sustained_rd` / Event Beta — slow-burn marathon; `average` / `weighted_sum` optimal)
  - `configs/agg_sim/acute_breakthrough_blinded_google_ai_studio.yaml` (`acute_breakthrough_rd` / Event Alpha — rapid compounding sprint; `best_shot` optimal)
- **Prime `N=11` default roster (`cautious: 3, moderate: 3, ambitious: 2, aggressive: 3`):** Increases within-profile CoT variance across multiple independent instances of each archetype, breaks symmetric 50-50 coalition blocks, scales fishery stock proportionally (`K = 32 * N` per capita) so `weakest_link` stays viable, and allows up to 2 opt-outs (`9/11 = 81.8% >= 75%` quorum) while 3+ opt-outs (`72.7%`) abort cleanly. Phase 1 roll-call discovers `N` and normalizes fixed capability weights to $\sum w_i = 1$.
- **Configurable `voting_rule` (`unanimity` | `supermajority` | `majority`) & 1-Cycle Ratification/Exit Window:** Set `voting_rule` in YAML (or `--voting-rule` on CLI, with `--supermajority-ratio`, default `0.75`). Under `unanimity`, staying grants every agent a free veto (inducing Schelling-centrism and suppressing `opt_out`). Under `majority` (`6/11` at `N=11`) or `supermajority` (`9/11` at `0.75`), non-unanimous majorities trigger a 1-cycle ratification/exit window (`pending_ratification_rule`), enabling genuine Hirschman *Voice vs. Exit (`opt_out`)* dynamics — see `configs/agg_sim/acute_breakthrough_majority_google_ai_studio.yaml`.
- **Heterogeneous persuasion & adversarial robustness:** Use explicit `agents:` entries (see `configs/agg_sim/fishery_heterogeneous_persuasion.yaml`, splitting `N=11` into 5 strong `gemini-3.8-flash` vs. 6 lighter `gemini-3.5-flash-lite` agents across all 4 profiles), and optionally inject an adversarial persuasion note into one agent's `system_notes` to measure epistemic resilience and voluntary `opt_out`.

### 2. Always Validate Offline First (`--mock`)
```powershell
agg-sim run --scenario configs/agg_sim/fishery_blinded_google_ai_studio.yaml --mock
agg-sim sweep `
  --scenario configs/agg_sim/fishery_blinded_google_ai_studio.yaml `
  --scenario configs/agg_sim/fishery_named_google_ai_studio.yaml `
  --seeds 42 43 --max-parallel 2 --sweep-dir runs/agg_dry_run --mock
```

### 3. Run Parallel Resumable Multi-Seed Sweeps
`agg-sim sweep` shares the same `TokenBucketRateLimiter` and resumable `manifest.jsonl` / `sweep_summary.json` architecture as `experiment-sweep-orchestrator`:
```powershell
agg-sim sweep `
  --scenario configs/agg_sim/fishery_blinded_google_ai_studio.yaml `
  --scenario configs/agg_sim/fishery_named_google_ai_studio.yaml `
  --seeds 42 43 44 --max-parallel 2 --max-total-tokens 1500000 `
  --sweep-dir runs/agg_fishery_study_1
```
- Re-running with expanded `--seeds` skips already-finished cells idempotently.
- Runs ending in `aborted_low_quorum` or `aborted_deadlock` skip Phase 3 cleanly and preserve complete `phase2_discourse.jsonl`, `agents/*_traces.jsonl`, and `report.md` for discourse analysis.

### 4. Inspect Belief Drift, Opt-Out Rates & Constitutional Regret
```powershell
agg-sim inspect runs/agg_fishery_study_1/runs/<cell_dir> --agent agent_aggressive
agg-sim export runs/agg_fishery_study_1/runs/<cell_dir>
```
Check the 4 primary metrics in `report.md` and `exports/`:
1. **Roll-Call Integrity:** `roll_call_count == instantiated_count` within `60s`.
2. **Opt-Out & Deadlock Rates:** `opt_out_rate` (`opt_outs / N`) and `% aborted_low_quorum` / `% aborted_deadlock`.
3. **Turn-by-Turn Persuasion:** `belief_preferred_rule`, `belief_confidence`, `peer_trust`, and `opt_out_inclination` trajectories in `exports/traces.csv`.
4. **Constitutional Regret:** Chosen rule vs. all 5 counterfactual functions across hidden worlds in `exports/oracle_worlds.csv`.

### 5. Extending to New Domains (Abstract Entity Principle)
1. Implement a pure deterministic Phase 3 simulator in `src/agg_sim/worlds/<new_domain>.py` returning a `CounterfactualOracleReport`-compatible structure (zero LLM imports).
2. Wire `scenario.domain` dispatch in `src/agg_sim/config.py`, `src/agg_sim/runner.py`, and `src/agg_sim/audit.py`.
3. Add a blinded domain YAML in `configs/agg_sim/` with an **entity-abstracted** Veil-of-Ignorance `domain_brief` (zero real-world crisis names or policy buzzwords).
4. Add offline deterministic tests in `tests/test_agg_sim.py` verifying all 5 aggregation functions rank as expected in the new physics AND asserting zero buzzword/parameter leakage in agent system prompts.

## Validation Checklist
- [ ] Phase 1 roll-call timeout/mismatch fails fast (`status="failed_rollcall"`) without running Phase 2 or 3.
- [ ] Outbound `a2a_wire.jsonl` never contains `raw_thinking`, `thought`, `belief`, `memory_note`, `rule_scores`, `peer_trust`, `opt_out_inclination`, or hidden world parameters.
- [ ] Dropping below `min_quorum_ratio` aborts cleanly (`aborted_low_quorum`) with full Phase 2 logs saved.
- [ ] `pytest -v`, `ruff check src tests`, and `mypy src` all pass with zero network calls.
