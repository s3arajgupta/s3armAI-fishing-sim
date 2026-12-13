---
name: experiment-sweep-orchestrator
description: >-
  Guides designing and running factorial multi-seed, multi-model experiment
  sweeps (e.g., 50 to 360+ simulation runs for academic papers) using parallel
  asyncio workers, RPM/TPM rate limiting, crash-resumable manifests, and hard
  USD budget caps. Use when scaling an A2A agent game from single interactive
  runs to full empirical paper sweeps.
---

# Experiment Sweep Orchestrator

Use this workflow when scaling from 1 interactive run to full factorial research sweeps (`arms × models × seeds`, such as Exp 1–3 of a Global Public Goods study or multi-seed Prisoner's Dilemma benchmarks).

## References & Blueprints

- [Sweep Architecture & Concurrency Math](./references/sweep_architecture.md) — Why offline `/v1/batches` breaks sequential games, how scenario-level concurrency works safely, and how to compute API quota & USD budgets.
- [Reference Sweep Runner Blueprint](./examples/sweep_runner_blueprint.py) — Standalone educational reference showing the underlying pattern now built directly into `src/fishing_sim/sim/sweep.py` (`fishing-sim sweep`).

## Step-by-Step Sweep Procedure

### 1. Define a Deterministic Factorial Matrix & Run Built-In `fishing-sim sweep`
Use the built-in CLI sweep engine (`src/fishing_sim/sim/sweep.py`) rather than writing ad-hoc loops:
```bash
# Always validate with a fast --mock dry run first:
fishing-sim sweep \
  --scenario configs/scenarios/sustainable_google_ai_studio.yaml \
  --seeds 1 2 3 \
  --sweep-dir runs/gemini_sweep_dry \
  --max-parallel 2 \
  --wire-log-mode compact \
  --mock
```
- Pass `--scenario` multiple times to cover multiple experimental arms across identical seed lists.
- Use `--wire-log-mode compact` (or `off`) on long 20–50 round sweeps to keep `a2a_wire.jsonl` compact without affecting private `agents/*_traces.jsonl`.

### 2. Shared Adaptive RPM/TPM Pacing & 429 Recovery
- All parallel runs in `fishing-sim sweep` automatically share one `TokenBucketRateLimiter` (`src/fishing_sim/llm/rate_limit.py`) per `(base_url, api_key_env)`.
- Set `rpm_limit`, `tpm_limit`, and `rate_limit_retries` (default `8`) in YAML or via `--rpm-limit` / `--tpm-limit` so HTTP `429` bursts coordinate a shared endpoint cooldown and recover cleanly to `200 OK`.

### 3. Progressive Limits, Season Checkpointing & Human-in-the-Loop Resume
- **Never clip reasoning tokens mid-turn.** Enforce progressive budgets strictly between seasons/cells using `--max-cost-usd`, `--max-total-tokens`, and `--pause-on-truncation`.
- Every completed season saves `checkpoint.json` + per-agent/per-season `budget_ledger.jsonl`; sweeps write crash-resumable `manifest.jsonl` + aggregate `sweep_summary.json` (tracking budgets per agent, per season, and across the whole sweep).
- Re-running the same `fishing-sim sweep` skips already-completed cells idempotently, and any paused single run resumes cleanly with raised budgets:
  ```bash
  fishing-sim run --resume runs/<run_dir> --max-total-tokens 500000 --reasoning-budget 8192
  ```

### 4. Aggregate All Runs Into One Paper Dataset
Run `fishing-sim export <run_dir>` across each completed run directory in `manifest.jsonl` and concatenate the resulting `traces.csv` / `seasons.csv` files into one master analysis table.

## Validation Checklist
- [ ] `--mock` dry run completes all planned cells and writes a valid `manifest.jsonl`.
- [ ] Re-running the sweep skips already-completed `cell_id`s cleanly (idempotent resume).
- [ ] Exceeding `--max-budget-usd` halts new cells cleanly without corrupting completed logs.
