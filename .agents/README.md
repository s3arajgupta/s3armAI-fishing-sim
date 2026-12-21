# `.agents/` Contributor Index — Rules & Modular Skills

This directory contains the portable rules, playbooks, and zero-dependency scripts that govern A2A multi-agent research experiments. Copy `.agents/` as-is into a new repository to keep all engineering invariants, logging schemas, sweep patterns, and PDF reporting workflows intact.

---

## 1. Always-On Engineering Rules (`.agents/rules/`)

| Rule File | Scope | What It Enforces |
| :--- | :--- | :--- |
| [fishing-sim-agents.md](./rules/fishing-sim-agents.md) | **Core shared A2A & seasonal-game invariants** | Deep JSON-RPC A2A isolation, privacy firewall (`enforce_privacy_guard=True`), provider-agnostic LLM adapters, dual CoT capture, non-misleading local tools, progressive checkpoints, Windows Proactor filter, and CI gates (`ruff`, `mypy`, `pytest`). |
| [agg-sim-agents.md](./rules/agg-sim-agents.md) | **Constitutional Aggregation & Learning invariants** *(mirrored in `src/agg_sim/AGENTS.md`)* | Double-blind 4-rule menu (`Rule A..D`), `{5%, 15%, 25%, 40%}` tiers + `5%–45%` feasibility band, dynamic `num_agents` scaling, automatic `3 voting modes × 2 weight regimes (positive & inverted)` sweeps, neutral-tier vs. persona separation, structural non-disclosure (`allow_parameter_disclosure`), `static` / `episodic` / `windowed` Constitutional Learning with silent optimal-stop, and zero oracle leakage. |

---

## 2. Which Skill Should I Use? (`.agents/skills/`)

### A. Constitutional Governance & Learning Track *(Primary Next-Repo Track)*
| Skill | When to Use | Key Assets |
| :--- | :--- | :--- |
| [agg-sim-constitutional-lab](./skills/agg-sim-constitutional-lab/SKILL.md) | Designing, running, or extending Veil-of-Ignorance constitutional debates (`Rule A..D`, dynamic `--num-agents N`, automatic `3 voting × 2 weight` sweeps) and **Iterative Constitutional Learning (`static` / `episodic` / `windowed`)** across Sandler domains, opacity ablations, or asymmetric Best-Shot cost-sharing. | [sandler_aggregation_worlds.md](./skills/agg-sim-constitutional-lab/references/sandler_aggregation_worlds.md) |
| [agg-sim-supervisor-report](./skills/agg-sim-supervisor-report/SKILL.md) | Turning completed `agg-sim` sweeps/runs into professor-ready Markdown, HTML, and print-ready PDF briefings with inline SVGs (auto-adapting to 4-rule `Rule A..D` or legacy 5-rule runs & any `N`), verbatim CoT cards, and USD rate cards. | **Standalone** [generate_agg_supervisor_report.py](./skills/agg-sim-supervisor-report/scripts/generate_agg_supervisor_report.py), [model_rates.json](./skills/agg-sim-supervisor-report/references/model_rates.json) |

### B. Shared Infrastructure Skills *(Used Across Every Game)*
| Skill | When to Use | Key Assets |
| :--- | :--- | :--- |
| [provider-adapters-guide](./skills/provider-adapters-guide/SKILL.md) | Configuring or adding LLM endpoints (Google AI Studio Gemini, OpenRouter, NVIDIA NIM, Brev/vLLM, Ollama), native thinking capture, and avoiding provider-specific HTTP 400 / billing gotchas. | [google_ai_studio.md](./skills/provider-adapters-guide/references/google_ai_studio.md), [openrouter_nim_brev.md](./skills/provider-adapters-guide/references/openrouter_nim_brev.md) |
| [experiment-sweep-orchestrator](./skills/experiment-sweep-orchestrator/SKILL.md) | Running resumable parallel multi-seed sweeps (`fishing-sim sweep` / `agg-sim sweep`) with shared RPM/TPM rate limiting, 429 cooldowns, and progressive token/USD caps. | [sweep_architecture.md](./skills/experiment-sweep-orchestrator/references/sweep_architecture.md), [sweep_runner_blueprint.py](./skills/experiment-sweep-orchestrator/examples/sweep_runner_blueprint.py) |
| [cot-belief-instrumentation](./skills/cot-belief-instrumentation/SKILL.md) | Instrumenting dual CoT (`raw_thinking` + `thought`), structured `belief` + `memory_note` schemas, counterfactual faithfulness audits, and flat CSV exports. | **Standalone** [export_traces_csv.py](./skills/cot-belief-instrumentation/scripts/export_traces_csv.py), [trace_schema.md](./skills/cot-belief-instrumentation/references/trace_schema.md), [counterfactual_protocol.md](./skills/cot-belief-instrumentation/references/counterfactual_protocol.md) |

### C. Seasonal Interactive Games Track *(CPR & Matrix Games)*
| Skill | When to Use | Key Assets |
| :--- | :--- | :--- |
| [fishing-sim-game-scaffolder](./skills/fishing-sim-game-scaffolder/SKILL.md) | Scaffolding seasonal ReAct games where agents commit actions every round (Fishery CPR, Prisoner's Dilemma, Chicken, Volunteer's Dilemma, GPG Provision). | 4 game blueprints under `references/` |
| [fishing-sim-supervisor-report](./skills/fishing-sim-supervisor-report/SKILL.md) | Generating professor-ready `fishing-sim` PDF briefings with exact DP optimal benchmarks, MSY trajectory plots, and provider billing reconciliation. | **Standalone** [generate_supervisor_report.py](./skills/fishing-sim-supervisor-report/scripts/generate_supervisor_report.py), [model_rates.json](./skills/fishing-sim-supervisor-report/references/model_rates.json) |

---

## 3. Standalone Portability Notes

- **Zero-dependency scripts (work immediately in a brand-new repo):**
  - `agg-sim-supervisor-report/scripts/generate_agg_supervisor_report.py`
  - `fishing-sim-supervisor-report/scripts/generate_supervisor_report.py`
  - `cot-belief-instrumentation/scripts/export_traces_csv.py` (auto-detects `agg-sim` runs, `fishing-sim` runs, and full sweep folders)
- **Reference blueprint (adapt imports to your new package name):**
  - `experiment-sweep-orchestrator/examples/sweep_runner_blueprint.py`
