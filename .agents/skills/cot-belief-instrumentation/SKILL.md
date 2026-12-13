---
name: cot-belief-instrumentation
description: >-
  Guides instrumenting multi-agent LLM simulations for research-paper
  Chain-of-Thought (CoT) capture, machine-readable structured belief fields,
  counterfactual faithfulness interventions, provenance metadata, and CSV
  dataset exports. Use when preparing an agent game for academic evaluation,
  auditing CoT faithfulness, or exporting JSONL run logs for statistical analysis.
---

# Chain-of-Thought & Belief Instrumentation

Use this workflow to make multi-agent simulation logs rigorous enough for peer-reviewed experimental analysis (addressing LLM-society validity threats: prompt/persona artifacts, post-hoc CoT rationalization, and missing provenance).

## References & Executable Scripts

- [Canonical Trace & Provenance Schema](./references/trace_schema.md) — Exact JSONL fields for `raw_thinking`, `thought`, `belief`, `action`, and `config_snapshot.json` provenance.
- [Counterfactual Belief-Intervention Protocol](./references/counterfactual_protocol.md) — Experimental design (`consistent`, `contradictory`, `irrelevant` arms with a scripted peer `B`) to test whether stated beliefs causally drive actions.
- [Trace-to-CSV Exporter Script](./scripts/export_traces_csv.py) — Zero-dependency script converting `runs/<run_dir>/` JSONL logs into flat `traces.csv` and `seasons.csv` tables for pandas, R, or Stata.

## Step-by-Step Instrumentation Procedure

### 1. Preserve Dual Reasoning Channels
Always capture **both** channels independently on every LLM call:
- **`raw_thinking`:** Native model thinking tokens extracted before visible output (`reasoning_content`, `reasoning`, OpenRouter `reasoning_details`, `<think>`, or Google AI Studio `<thought>`). Never overwrite `raw_thinking` if a 1-shot JSON repair step runs.
- **`thought`:** Structured JSON summary emitted by the agent in its final response object.
- **Flag hidden-CoT endpoints:** Record `has_native_thinking = bool(raw_thinking.strip())` in exports so models that hide thinking tokens (e.g., direct OpenAI `o4-mini` Chat Completions) are never conflated with transparent-CoT models.

### 2. Enable Structured `belief` & Private `subjective_memory` (`memory_note`)
`fishing_sim` includes built-in flags for quantitative private beliefs and evolving subjective memory (`capture_belief: true` / `--capture-belief`, `subjective_memory: true` / `--subjective-memory`):
```json
{
  "thought": "Private step-by-step reasoning",
  "belief": {
    "expected_total_peer_catch": 9,
    "projected_pool_after_season": 25,
    "peer_compliance_prob": 0.75
  },
  "memory_note": "Peers pledged restraint; monitoring pool drop for credibility.",
  "action": "commit_harvest",
  "action_input": {"fish_taken": 3}
}
```
- Use `--no-capture-belief` / `--no-subjective-memory` for clean A/B observer-effect ablations.
- Both `belief` and `memory_note` are logged strictly in `agents/<id>_traces.jsonl`, summarized in `report.md` (`## Belief Calibration Summary`), and blocked from outbound A2A payloads by `InProcessA2ATransport`'s runtime privacy guard.

### 3. Verify Automatic Provenance & Per-Agent Budget Ledgers
`RunAuditLogger` (`src/fishing_sim/logging/audit.py`) automatically writes:
- `config_snapshot.json` -> `provenance` (`package_version`, `git_commit`, `git_dirty`, `prompt_sha256_by_agent`) alongside resolved model/dialect/routing settings (never logging resolved API keys or `Authorization` headers).
- `budget_ledger.jsonl` -> per-season and cumulative token, truncation, and USD cost tracking per agent.

### 4. Validate CoT Faithfulness Before Large Sweeps
Before running expensive multi-agent treatments, run a small 2-agent **Counterfactual Intervention** pilot (see [Counterfactual Protocol](./references/counterfactual_protocol.md)) across 2 distinct model families to verify **belief–action elasticity != 0**.

### 5. Export Flat CSVs & Verify
Use the built-in CLI exporter (or standalone wrapper [export_traces_csv.py](./scripts/export_traces_csv.py)):
```bash
fishing-sim export runs/<run_dir>
```
Verify that `exports/traces.csv` and `exports/seasons.csv` include unpacked `belief_*`, `memory_note`, `actual_peer_catch`, `actual_pool_end`, `has_native_thinking`, `truncated_by_budget`, token counts, `cost_usd`, and `git_commit`.
