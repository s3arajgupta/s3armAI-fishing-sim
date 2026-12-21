---
name: experiment-sweep-orchestrator
description: >-
  Guides designing and running factorial multi-seed, multi-model experiment
  sweeps (both fishing-sim sweep and agg-sim sweep) using parallel asyncio
  workers, shared adaptive RPM/TPM rate limiting, crash-resumable manifests,
  and progressive USD/token budget caps. Use when scaling any A2A agent game
  from single runs to full empirical sweeps.
---

# Experiment Sweep Orchestrator

Scale single A2A runs into resumable factorial sweeps (`arms × models × seeds`) using the built-in sweep engines in `src/fishing_sim/sim/sweep.py` (`fishing-sim sweep`) and `src/agg_sim/sweep.py` (`agg-sim sweep`).

## References & Blueprint

- [Sweep Architecture, Concurrency Math & Quota Sizing](./references/sweep_architecture.md) — Why real-time async concurrency beats `/v1/batches`, backend concurrency tables (Google AI Studio Tier 1, OpenRouter, NIM, Brev), seed sizing, and failure isolation.
- [Reference Blueprint](./examples/sweep_runner_blueprint.py) — Standalone educational pattern to adapt when scaffolding a new repository package.

## Step-by-Step Sweep Procedure

### 1. Always Validate Offline With `--mock` First
```powershell
# Constitutional lab dry run (automatically sweeps 3 voting modes x 2 weight regimes [positive & inverted]; optional --num-agents 7):
agg-sim sweep `
  --scenario configs/agg_sim/acute_deadly_neutral_google_ai_studio.yaml `
  --scenario configs/agg_sim/acute_deadly_neutral_opaque.yaml `
  --num-agents 7 --seeds 42 43 --max-parallel 2 --sweep-dir runs/agg_dry_run --mock

# Seasonal CPR dry run:
fishing-sim sweep `
  --scenario configs/scenarios/cpr64_neutral_google_ai_studio.yaml `
  --scenario configs/scenarios/cpr64_steward_google_ai_studio.yaml `
  --seeds 42 43 --max-parallel 2 --wire-log-mode compact --mock
```
- Pass `--scenario` multiple times to cover all arms across identical seeds.
- In `agg-sim sweep`, **all 3 voting modes (`majority`, `supermajority`, `unanimity`) × both capability-weight regimes (`positive` `1..K`, `inverted` `K..1`) run automatically by default** (`--voting-rule all --weight-regime all`, `6` cells per scenario × seed) so every sweep directly compares polling rules and weight alignments without per-mode YAML duplication. Both flags accept multiple values in a single command (e.g., `--voting-rule majority unanimity --weight-regime positive`). `sweep_summary.json` records both `planned_cells` (current invocation) and `total_cells_in_manifest` (total unique cells across multi-pass appends).
- Use `--wire-log-mode compact` (or `off`) on long horizons or multi-epoch Constitutional Learning sweeps to keep `a2a_wire.jsonl` small without affecting private traces.

### 2. Shared Adaptive RPM/TPM Pacing & Windows TLS Hygiene
- All parallel runs in a sweep share **one** `TokenBucketRateLimiter` per `(base_url, api_key_env)`.
- Set `--rpm-limit` (e.g., `12–15` on Google AI Studio Tier 1 for `N=11` `gemini-4-hydrogen` / `gemini-3.8-flash`) and `rate_limit_retries: 8` so HTTP `429` bursts trigger a shared cooldown and recover cleanly to `200 OK`.
- Both runners install `install_windows_proactor_disconnect_filter()` on Windows to silence harmless idle TLS `WinError 10054` callbacks during shutdown.

### 3. Progressive Caps & Idempotent Resume (Important Sweep Behavior)
- **Never clip reasoning tokens mid-turn.** Enforce progressive budgets strictly between seasons/epochs/cells via `--max-cost-usd` and `--max-total-tokens`.
- **Cumulative cap behavior:** In `fishing-sim sweep` and `agg-sim sweep`, `--max-total-tokens` / `--max-cost-usd` tracks **cumulative spend across the entire sweep** (`manifest.jsonl`). If some cells pause with `status="paused_budget_cap"`, simply **raise the cap and re-run the exact same command against the same `--sweep-dir`**—completed cells are skipped idempotently and remaining cells execute cleanly.
- Single paused `fishing-sim` (or future iterative epoch) runs resume from atomic `checkpoint.json`:
  ```powershell
  fishing-sim run --resume runs/<run_dir> --max-total-tokens 600000 --max-tokens 24576
  ```

### 4. Export & Report Generation
- Export an entire sweep to flat CSVs in one command via the standalone exporter:
  ```powershell
  python .agents/skills/cot-belief-instrumentation/scripts/export_traces_csv.py runs/<sweep_dir>
  ```
- Generate a supervisor PDF briefing with [agg-sim-supervisor-report](../agg-sim-supervisor-report/SKILL.md).

## Validation Checklist
- [ ] `--mock` dry run completes all cells and writes valid `manifest.jsonl` + `sweep_summary.json`.
- [ ] Re-running against the same `--sweep-dir` skips completed `cell_id`s cleanly.
- [ ] Raising `--max-total-tokens` / `--max-cost-usd` resumes `paused_budget_cap` cells without duplicating completed runs.
