---
name: agg-sim-supervisor-report
description: >-
  Generates clear, professor-ready Markdown, HTML, and print-ready PDF research
  briefings from agg-sim 3-phase Veil-of-Ignorance constitutional aggregation
  sweeps and runs (Phase 1 roll-call, Phase 2 round-robin debate with
  unanimity/supermajority/majority voting and voluntary opt-out, and Phase 3
  deterministic 5-function counterfactual oracle). Captures environment design,
  agent disposition/distribution/weights, voting-rule impact, inline SVG
  charts, verbatim Chain-of-Thought evidence, Constitutional Regret, and token
  economics with USD pricing rates. Use when preparing supervisor updates or
  academic PDF summaries from saved agg-sim runs or sweeps.
---

# Constitutional Aggregation Lab — Supervisor Research Briefing & PDF Generator

Use this workflow whenever you need to turn one or more completed `agg-sim` sweeps (`runs/<sweep_dir>/`) or standalone runs into a **professor-ready research briefing (Markdown + standalone HTML + print-ready PDF)** covering the experimental environment, 3-phase protocol, agent dispositions & distribution, unanimity vs. majority impact, verbatim Chain-of-Thought (CoT) insights, Phase 3 counterfactual oracle benchmarks, and token/USD cost transparency.

*(For the earlier seasonal interactive fishery simulation, use [fishing-sim-supervisor-report](../fishing-sim-supervisor-report/SKILL.md) instead.)*

## References & Executable Script

- [Constitutional Report Structure & CoT Selection Rubric](./references/agg_report_rubric.md) — Audience standards for university supervisors, required sections, CoT curation rubric, and voting-rule analysis checklist.
- [Default Per-1M-Token Pricing Rates](./references/model_rates.json) — Editable USD rate card (`input_per_1m`, `output_per_1m`, effective dates, and thinking-token billing notes).
- [Report & PDF Generator Script](./scripts/generate_agg_supervisor_report.py) — Zero-dependency Python script that parses `manifest.jsonl`, `config_snapshot.json`, `phase1_rollcall.jsonl`, `phase2_discourse.jsonl`, `phase3_oracle.json`, and `agents/*_traces.jsonl`, renders inline SVG vote-evolution and counterfactual-oracle charts, mines verbatim CoT highlights, and compiles a clean PDF via headless Chrome or Edge.

## Step-by-Step Procedure

### 1. Identify Target `agg-sim` Sweeps / Runs
Gather one or more `agg-sim sweep` directories (containing `manifest.jsonl` and `runs/`) and/or standalone `agg-sim run` directories:
- Example `N=11` Unanimity vs. Majority contrast across Event Alpha and Event Beta:
  - `runs/agg_alpha_n11_unanimity_vs_majority`
  - `runs/agg_beta_n11_unanimity_vs_majority`
- Check [model_rates.json](./references/model_rates.json) (or pass `--rates-json` / `--rate`) to confirm per-1M-token USD pricing rates.

### 2. Optional Custom Researcher Conclusions (`--notes-md`)
The script automatically extracts key empirical findings (Condorcet centrism, unanimity vs. majority dissent preservation, ratification window cost, Phase 3 Constitutional Regret, and opt-out dynamics). To prepend your own supervisor framing or tailored next steps on Page 1, write a short Markdown file and pass `--notes-md <file.md>`.

### 3. Generate Markdown, HTML, and Print-Ready PDF
Run [generate_agg_supervisor_report.py](./scripts/generate_agg_supervisor_report.py):

```powershell
python .agents/skills/agg-sim-supervisor-report/scripts/generate_agg_supervisor_report.py `
  --title "Constitutional Aggregation Lab Briefing: Event Alpha vs. Event Beta (N=11)" `
  --subtitle "Veil-of-Ignorance 3-Phase Multi-Agent Governance — Unanimity vs. Strict Majority Voting" `
  --sweep runs/agg_alpha_n11_unanimity_vs_majority `
  --sweep runs/agg_beta_n11_unanimity_vs_majority `
  --out-dir runs/supervisor_reports/agg_n11_alpha_beta_briefing
```

Useful optional flags:
- `--run <run_dir>` (repeatable) — Include standalone `agg-sim run` directories.
- `--rates-json <path>` or `--rate <model>=<in_usd>,<out_usd>` — Override default USD per-1M-token rates.
- `--notes-md <path>` — Prepend custom executive summary / discussion bullets.
- `--no-pdf` — Emit Markdown and HTML only (skip headless Chrome/Edge PDF rendering).

### 4. Verify Before Sending to Supervisor
1. Confirm `<out_dir>/supervisor_report.md`, `<out_dir>/supervisor_report.html`, and `<out_dir>/supervisor_report.pdf` all exist and are non-empty.
2. Check that environment design, all 3 phases, agent roster/disposition/weights, unanimity vs. majority impact, verbatim CoT quotes, Phase 3 counterfactual oracle tables, and USD rate disclosures are accurate and free of clipping.
3. Confirm zero secrets or API keys appear in any generated artifact.

## Validation Checklist
- [ ] All major configs (`domain`, `label_mode`, `voting_rule`, `N`, profile distribution, `model`, `reasoning_effort`, `min_quorum_ratio`, `phase3_seasons`, `git_commit`) match `config_snapshot.json`.
- [ ] Phase 1 roll-call integrity, Phase 2 cycle-by-cycle vote trajectories & `opt_out` rates, and Phase 3 5-function counterfactual oracle & Constitutional Regret are reported accurately.
- [ ] Unanimity vs. Majority contrast explicitly analyzes forced conformity (`11-0`), preserved dissent (`8-3`), ratification-window token overhead, and why `opt_out` remained `0` under Condorcet centrism.
- [ ] Verbatim CoT quotes come directly from `agents/*_traces.jsonl` (`thought` / `raw_thinking` / `belief` / `memory_note`) without fabrication.
- [ ] USD pricing rates, effective dates, and Google AI Studio thinking-token billing caveats are disclosed clearly.
