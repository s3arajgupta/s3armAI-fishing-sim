---
name: fishing-sim-supervisor-report
description: >-
  Generates clear, professor-ready experimental findings reports and print-ready
  PDFs from multi-agent A2A simulation sweeps and runs, including major
  configurations, exact dynamic-programming optimal solutions, seed-by-seed and
  arm-level scoreboards, inline SVG trajectory charts, key Chain-of-Thought
  excerpts, belief calibration, token consumption, and USD pricing-rate cost
  breakdowns. Use when preparing research updates, supervisor briefings, or
  academic PDF summaries from saved runs or sweeps.
---

# Supervisor Research Briefing & PDF Report Generator

Use this workflow whenever you need to turn one or more completed `fishing-sim` sweeps (`runs/<sweep_dir>/`) or individual runs (`runs/<run_dir>/`) into an easy-to-read **research supervisor briefing (HTML + Markdown + print-ready PDF)** with exact mathematical benchmarks, behavioral highlights, Chain-of-Thought (CoT) evidence, and transparent token/cost rate accounting.

## References & Executable Script

- [Report Structure, CoT Selection Rubric & Rate Reconciliation](./references/report_structure_and_rubric.md) — Audience guidelines for university supervisors, required tables/metrics, how to select verbatim CoT evidence, and how to reconcile logged vs. provider-billed thinking tokens.
- [Default Per-1M-Token Pricing Rates](./references/model_rates.json) — Editable USD rate card (`input_per_1m`, `output_per_1m`, effective dates, and pricing notes) used for cost calculation.
- [Report & PDF Generator Script](./scripts/generate_supervisor_report.py) — Zero-dependency Python generator that parses `manifest.jsonl` / `config_snapshot.json` / `seasons.jsonl` / `common_comms.jsonl` / `agents/*_traces.jsonl`, solves the exact DP mathematical optimum, renders inline SVG charts + tables, and compiles a clean PDF via headless Chrome or Edge.

## Step-by-Step Procedure

### 1. Gather Target Sweeps / Runs & Optional Cost/Dashboard Inputs
Identify the sweep directories (containing `manifest.jsonl` and `sweep_summary.json`) and/or standalone run directories to compare:
- Example 2×2 model × persona comparison:
  - `runs/cpr128_t10_gemini38_high`
  - `runs/cpr128_t10_gemini35lite_high`
- Check [model_rates.json](./references/model_rates.json) (or pass a custom `--rates-json <path>`) to confirm the USD per-1M-token input/output rates for the models being reported.
- *(Optional, recommended for Google AI Studio)* If the user shares a provider billing dashboard screenshot or totals (total input tokens, total output/thinking tokens, total requests, API 429 error count), pass them via `--dashboard-*` flags (and `--dashboard-image`) so the PDF reconciles **locally logged tokens** against **provider-billed output tokens (which include internal thinking tokens)** and reports the true API success rate.

### 2. Draft Custom Executive Takeaways (Optional `--notes-md`)
The script automatically detects and highlights key empirical phenomena (exact DP optimality, spontaneous endgame/mid-game defections, stewardship resistance to defection, active mid-game recovery, premature collapses). For supervisor briefings, optionally write a short Markdown file (3–6 crisp bullets of research interpretation + proposed next experiments) and pass `--notes-md <file.md>` so your human-level synthesis appears right at the top of Page 1.

### 3. Generate Markdown, HTML, and Print-Ready PDF
Run [generate_supervisor_report.py](./scripts/generate_supervisor_report.py):

```powershell
python .agents/skills/fishing-sim-supervisor-report/scripts/generate_supervisor_report.py `
  --title "Multi-Agent Commons Briefing: Gemini 3.8 Flash vs. 3.5 Flash-Lite (K=128, T=10)" `
  --subtitle "Controlled 2x2 Comparison of Reasoning Model Scale and Steward vs. Neutral Personas" `
  --sweep runs/cpr128_t10_gemini38_high `
  --sweep runs/cpr128_t10_gemini35lite_high `
  --out-dir runs/supervisor_reports/cpr128_t10_briefing
```

Useful optional flags:
- `--run <run_dir>` (repeatable) — Include standalone `fishing-sim run` directories alongside or instead of `--sweep`.
- `--rates-json <path>` — Override default per-1M-token USD pricing table.
- `--rate <model>=<in_usd>,<out_usd>` (repeatable) — Quick inline rate override (e.g. `--rate gemini-3.8-flash=0.75,3.75`).
- `--notes-md <path>` — Inject custom executive summary bullets and next-step recommendations at the top of the report.
- `--dashboard-input-tokens <int>`, `--dashboard-output-tokens <int>`, `--dashboard-requests <int>`, `--dashboard-errors <int>`, `--dashboard-label <str>`, `--dashboard-image <path>` — Add a Provider Dashboard & API Reliability Reconciliation card (e.g. Google AI Studio Tier 1 usage).
- `--no-pdf` — Emit Markdown and standalone HTML only (skip headless browser PDF conversion).

### 4. Verify the Generated Outputs Before Sharing
1. Confirm `<out_dir>/supervisor_report.md`, `<out_dir>/supervisor_report.html`, and `<out_dir>/supervisor_report.pdf` all exist and are non-empty.
2. Spot-check the PDF (open it or inspect rendered page count/content) to ensure tables don't clip horizontally, SVG charts render cleanly, CoT quotes are exact and unfabricated, and pricing rates + dates are explicitly stated.
3. Verify zero secrets or API keys appear anywhere in the generated files.

## Validation Checklist
- [ ] All major configs (`model`, `reasoning_effort`/`budget`, `framing`, `persona`, `S0/K/r/T`, `seed`, `git_commit`) are tabulated accurately from `config_snapshot.json`.
- [ ] Exact DP optimal catch and symmetric MSY steady-state benchmark match the scenario physics (`S0`, `K`, `r`, `T`, `min_survival_catch`).
- [ ] Every seed cell and aggregated arm summary shows harvest, `% of optimum`, survival rate, ecological preservation status, belief calibration (`p_comply`, `MAE`), tool calls, and token/cost totals.
- [ ] Key Chain-of-Thought (`raw_thinking` / `thought` / `memory_note`) and public-poll vs. private-action divergences are quoted directly from `agents/*_traces.jsonl` and `common_comms.jsonl`.
- [ ] Pricing rates (USD per 1M input/output tokens) and the Google AI Studio thinking-token billing caveat are clearly disclosed in the PDF.
