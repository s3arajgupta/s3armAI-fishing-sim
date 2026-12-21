---
name: agg-sim-supervisor-report
description: >-
  Generates clear, professor-ready Markdown, HTML, and print-ready PDF research
  briefings from agg-sim Veil-of-Ignorance constitutional aggregation and
  Constitutional Learning sweeps/runs. Captures environment design, agent
  tiers/personas/weights, voting-rule & opacity impacts, inline SVG charts,
  verbatim Chain-of-Thought evidence, Constitutional Regret, and token
  economics with USD pricing rates. Use when preparing supervisor updates or
  academic PDF summaries from saved agg-sim runs or sweeps.
---

# Constitutional Aggregation — Supervisor Research Briefing & PDF Generator

Turn completed `agg-sim` sweeps (`runs/<sweep_dir>/`) and/or standalone runs into a **professor-ready research briefing (`supervisor_report.md`, `supervisor_report.html`, and print-ready `supervisor_report.pdf`)**.

*(For seasonal interactive CPR runs, use [fishing-sim-supervisor-report](../fishing-sim-supervisor-report/SKILL.md).)*

## References & Zero-Dependency Script

- [Constitutional Report Structure & Rubric](./references/agg_report_rubric.md) — Required sections, CoT curation standards, and epoch-by-epoch Constitutional Learning metrics.
- [Default Per-1M-Token Pricing Rates](./references/model_rates.json) — Editable USD rate card (`input_per_1m`, `output_per_1m`, effective dates, thinking-token notes).
- **Standalone Generator:** [generate_agg_supervisor_report.py](./scripts/generate_agg_supervisor_report.py) — Zero-dependency Python script (no repo imports required!) that parses saved logs, auto-detects the experiment layout, renders inline vector SVGs, mines verbatim CoT cards, and compiles PDF via headless Chrome or Edge.

## Supported Auto-Detected Report Layouts

The generator automatically adapts its tables, SVG charts, headings (clean 4-rule `Rule A..D` by default, with automatic legacy 5-rule compatibility), and CoT miners across four layouts for any council size `N`:
1. **Domain × Voting Rule** (e.g., Event Alpha vs. Event Beta across `majority`, `supermajority`, and `unanimity`)
2. **Neutral-Tier Deliberative Mode** (`tier_1..4` anonymized participants: procedural filibusters, double-reversals, trust dividends)
3. **2×2 Neutral-vs.-Persona Crossover** (identical capabilities with vs. without ideological persona labels)
4. **Capability-Weight & Structural Opacity Ablations** (`Positive 1→4`, `Inverted 4→1`, `Opaque`, plus backward compatibility for historical `Equal w=1` sweeps — reporting `C1 Disclosures`, `Redactions`, `Mean End Rule D Score`, `Neutral Rule D Votes`, and arm-specific `Rule C` oracle captions)

## Step-by-Step Procedure

### 1. Gather Target Sweeps / Runs & Rate Card
Collect one or more `--sweep <sweep_dir>` and/or standalone `--run <run_dir>` paths (you can mix both, e.g., combining positive/inverted weight sweeps with an opaque ablation sweep). Verify pricing in [model_rates.json](./references/model_rates.json) or override via `--rates-json` / `--rate MODEL=IN,OUT`.

### 2. Draft Optional Researcher Synthesis (`--notes-md`)
Write 3–4 tight synthesis bullets (key headline deltas, causal mechanisms, total tokens/USD) in a small Markdown file and pass `--notes-md <notes.md>` so they render in the Page-1 callout box.

### 3. Generate Markdown, HTML, and Print-Ready PDF
```powershell
python .agents/skills/agg-sim-supervisor-report/scripts/generate_agg_supervisor_report.py `
  --title "Constitutional Aggregation Briefing (Event Alpha vs. Beta): Gemini 4 Hydrogen" `
  --subtitle "3 Voting Modes (Majority / Supermajority / Unanimity) x Positive & Inverted Weights (N=7, Rule A..D)" `
  --sweep runs/agg_n7_all_voting_and_weights_alpha_vs_beta `
  --notes-md runs/supervisor_reports/<out>/notes.md `
  --out-dir runs/supervisor_reports/<out>
```
Pass `--no-pdf` to emit Markdown and HTML only.

### 4. Mandatory Visual & Numeric Verification Before Delivery
1. Confirm `supervisor_report.md`, `supervisor_report.html`, and `supervisor_report.pdf` exist and are non-empty.
2. **Visually inspect every rendered PDF page** to verify zero table clipping, clean page breaks, exact agreement between Page-1 synthesis/KPIs and computed tables (totals, trust means, USD spend, score ranges), and zero fabricated CoT quotes or leaked secrets.
