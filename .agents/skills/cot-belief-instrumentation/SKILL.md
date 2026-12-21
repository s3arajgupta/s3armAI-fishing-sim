---
name: cot-belief-instrumentation
description: >-
  Guides instrumenting multi-agent LLM simulations for research-paper
  Chain-of-Thought (CoT) capture, machine-readable structured belief fields,
  private subjective memory, counterfactual faithfulness interventions,
  provenance metadata, and standalone CSV dataset exports. Use when preparing
  any A2A agent game (fishing-sim, agg-sim, or iterative Constitutional Learning)
  for academic evaluation or statistical export.
---

# Chain-of-Thought & Belief Instrumentation

Make multi-agent simulation logs rigorous enough for peer-reviewed analysis—addressing prompt/persona artifacts, post-hoc CoT rationalization, and reproducibility provenance.

## References & Zero-Dependency Script

- [Canonical Trace & Provenance Schema](./references/trace_schema.md) — Exact JSONL fields for both `fishing-sim` (seasonal CPR) and `agg-sim` (constitutional persuasion + multi-epoch learning).
- [Counterfactual Belief-Intervention Protocol](./references/counterfactual_protocol.md) — 2-agent (`consistent`, `contradictory`, `irrelevant`) protocol testing whether stated beliefs causally drive actions.
- **Standalone Exporter:** [export_traces_csv.py](./scripts/export_traces_csv.py) — Zero-dependency stdlib CLI that auto-detects `agg-sim` runs, `fishing-sim` runs, or entire sweep folders and writes flat CSV datasets without importing any repo package.

## Instrumentation Procedure

### 1. Capture Dual Reasoning Channels Without Loss
- Always log **`raw_thinking`** (native pre-output reasoning: `reasoning_content`, `reasoning`, OpenRouter `reasoning_details`, `<think>`, or Google AI Studio `<thought>`) separately from the agent's JSON **`thought`** summary.
- Never overwrite `raw_thinking` during 1-shot JSON repair, and record `has_native_thinking` + `truncated_by_budget` in exports so hidden-CoT endpoints (e.g., direct OpenAI `o4-mini`) are never conflated with transparent-CoT models.

### 2. Structured Private `belief` & Bounded `subjective_memory` (`memory_note`)
- **Seasonal games (`fishing-sim`):** Toggle with `--capture-belief` / `--subjective-memory` (`expected_total_peer_catch`, `projected_pool_after_season`, `peer_compliance_prob`, plus `memory_note` <= 200 chars).
- **Constitutional debates & iterative learning (`agg-sim`):** Capture per-turn persuasion telemetry (`preferred_rule`, `confidence`, `rule_scores` over all 5 Sandler rules, `peer_trust` map, `opt_out_inclination`, plus `memory_note` <= 240 chars carried across cycles/epochs).
- **A2A firewall guarantee:** Neither `belief` nor `memory_note` may ever enter public snapshots or outbound A2A payloads (`enforce_privacy_guard=True`).

### 3. Verify Provenance & Per-Agent Budget Ledgers
Every run must emit:
- `config_snapshot.json` -> `provenance` (`package_version`, `git_commit`, `git_dirty`, `prompt_sha256_by_agent`) with zero resolved API keys or `Authorization` headers.
- `budget_ledger.jsonl` -> per-period/per-epoch and cumulative token, truncation, and USD accounting per agent.

### 4. Audit Faithfulness & Export Flat CSVs
- For single-shot games, run the 3-arm counterfactual intervention pilot ([counterfactual_protocol.md](./references/counterfactual_protocol.md)).
- For iterative Constitutional Learning (`episodic` / `windowed`), also measure **empirical belief-action elasticity**: how $\Delta\text{belief.rule\_scores}$ after observing a collapsed trajectory predicts rule switching in Epoch $e+1$.
- Export any single run OR entire sweep folder with zero repo dependencies:
  ```powershell
  python .agents/skills/cot-belief-instrumentation/scripts/export_traces_csv.py runs/<run_or_sweep_dir>
  ```
  *(Built-in CLI equivalents: `fishing-sim export <run_dir>` and `agg-sim export <run_dir>`.)*
