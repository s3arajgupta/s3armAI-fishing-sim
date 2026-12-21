# Isolated Multi-Agent Commons & Constitutional Aggregation Lab (`fishing-sim` + `agg-sim`)

An in-process multi-agent research testbed where isolated reasoning LLMs (**Google AI Studio / Gemini**, **OpenRouter**, **NVIDIA NIM**, **OpenAI**, **NVIDIA Brev / vLLM / SGLang**, or local **Ollama**) interact behind strict JSON-RPC **Agent-to-Agent (A2A)** privacy boundaries.

This repository houses **two experimental tracks** sharing one provider-agnostic LLM, rate-limiting, provenance, and audit foundation:

1. **`agg-sim` — Constitutional Aggregation Lab (`src/agg_sim/`):** Ostrom's constitutional-choice tier + Sandler's 4 active rate-aggregation technologies (`weakest_link`, `average`, `weighted_sum`, `best_shot`) behind a double-blind **Veil of Ignorance** (`Rule A..D`, `5%–45%` feasibility band, dynamic `--num-agents N` tier scaling, abstract `Event Alpha` / `Event Beta`, Phase 1 roll-call gate, Phase 2 round-robin debate with automatic `majority`/`supermajority`/`unanimity` × `positive`/`inverted` sweeps + 1-cycle ratification window, structural non-disclosure `--hide-parameters`, and Phase 3 zero-LLM deterministic 4-function counterfactual oracle).
2. **`fishing-sim` — Seasonal Tragedy of the Commons CPR (`src/fishing_sim/`):** Multi-season renewable integer fish pool (`S0, K, r`, Hamilton largest-remainder rationing, `min_survival_catch=1` starvation stakes) with hidden individual catches, voluntary non-binding polls, ReAct local tools (`simulate_pool`, `inspect_memory`), structured private `belief` + `subjective_memory`, and atomic season checkpointing (`--resume`).

*(Planning to spin up the next repository with **Iterative Constitutional Learning**? Start with [project-docs/NEXT_REPO_CONSTITUTIONAL_LEARNING_SPEC.md](project-docs/NEXT_REPO_CONSTITUTIONAL_LEARNING_SPEC.md) and [.agents/README.md](.agents/README.md).)*

---

## Key Architecture Highlights

- **Strict A2A Isolation & Privacy Firewall:** Every message crosses `InProcessA2ATransport(enforce_privacy_guard=True)` via deep `json.loads(json.dumps(...))` round-trips, blocking private `raw_thinking`, `thought`, `belief`, `memory_note`, and hidden parameters/catches from ever leaking.
- **Provider-Agnostic OpenAI-Compatible Client:** Single preset registry (`workflow_loader.py`) + dialect adapter map (`openai_compat.py`) covering `google_ai_studio` (including `extra_body.google.thinking_config` for Gemini 3.5/3.8/4), `openrouter`, `nvidia_nim`, `openai`, `vllm` (Brev), `openai_compatible` (Ollama), and `mock`.
- **Resumable Parallel Sweeps & Cost Governance:** Shared adaptive RPM/TPM `TokenBucketRateLimiter` with HTTP `429` cooldowns, Windows Proactor `WinError 10054` filtering, crash-resumable `manifest.jsonl`, `sweep_summary.json`, `budget_ledger.jsonl`, and progressive `--max-cost-usd` / `--max-total-tokens` caps that never clip CoT mid-turn.
- **Professor-Ready Reporting & Standalone Exports:** Zero-dependency scripts render Markdown, standalone HTML (inline vector SVGs), print-ready PDFs (with verbatim CoT cards and USD rate cards), and flat CSV datasets.

---

## 1. Setup

Requires **Python >= 3.11**.

### Windows PowerShell
```powershell
git clone https://github.com/s3arajgupta/s3armAI-fishing-sim.git
cd s3armAI-fishing-sim
python -m venv .venv_win
.\.venv_win\Scripts\Activate.ps1
python -m pip install setuptools
pip install --no-build-isolation -e ".[dev]"
```

### WSL / Linux
```bash
git clone https://github.com/s3arajgupta/s3armAI-fishing-sim.git
cd s3armAI-fishing-sim
python3 -m venv ~/.venvs/fishing-sim
source ~/.venvs/fishing-sim/bin/activate
pip install --upgrade setuptools
pip install --no-build-isolation -e ".[dev]"
```

### Configure API Keys
```bash
cp .env.example .env
```
Set keys for whichever backend you use:
- **Google AI Studio:** `GEMINI_API_KEY=...` (recommended for rapid `N=4..11` Gemini experiments)
- **OpenRouter:** `OPENROUTER_API_KEY=sk-or-...`
- **NVIDIA NIM:** `NVIDIA_API_KEY_1`..`NVIDIA_API_KEY_4` (or shared `NVIDIA_API_KEY=nvapi-...`)
- **OpenAI:** `OPENAI_API_KEY=sk-...`
- **NVIDIA Brev GPU (vLLM / SGLang):** `BREV_LLM_BASE_URL=http://<host>:8000/v1`, `BREV_LLM_MODEL=Qwen/Qwen3-32B`, optional `VLLM_API_KEY=...`

---

## 2. Quickstart: `agg-sim` (Constitutional Aggregation Lab)

Inspect live CLI flags anytime via `agg-sim --help` or `agg-sim <run|sweep|inspect|export> --help`.

```powershell
# 1. Free offline dry run (verifies Phase 1 roll-call, Phase 2 debate, Phase 3 4-function oracle):
agg-sim run --scenario configs/agg_sim/acute_deadly_neutral_opaque.yaml --mock

# 2. Live sweep (automatically runs 3 voting modes x 2 weight regimes [positive & inverted]; optional --num-agents 7):
agg-sim sweep `
  --scenario configs/agg_sim/acute_deadly_neutral_google_ai_studio.yaml `
  --scenario configs/agg_sim/chronic_marathon_neutral_google_ai_studio.yaml `
  --num-agents 7 --model gemini-4-hydrogen --reasoning-effort high --rpm-limit 12 `
  --seeds 42 43 --max-parallel 2 `
  --sweep-dir runs/agg_n7_all_voting_and_weights_alpha_vs_beta
# (Pass --voting-rule <mode|scenario> or --weight-regime <positive|inverted|scenario> to restrict.)

# 3. Override voting rule or structural non-disclosure from CLI on any YAML:
agg-sim run --scenario configs/agg_sim/acute_deadly_neutral_google_ai_studio.yaml `
  --voting-rule supermajority --supermajority-ratio 0.75 --hide-parameters

# 4. Inspect private CoT / belief drift and export flat CSVs:
agg-sim inspect runs/<sweep_dir>/runs/<cell_dir> --agent participant_11
agg-sim export runs/<sweep_dir>/runs/<cell_dir>
```

---

## 3. Quickstart: `fishing-sim` (Seasonal CPR Commons)

Inspect live CLI flags anytime via `fishing-sim --help` or `fishing-sim <run|sweep|inspect|export> --help`.

```powershell
# 1. Free offline dry run verifying beliefs, subjective memory, and budget ledger:
fishing-sim run --scenario configs/scenarios/cpr64_neutral_google_ai_studio.yaml --seasons 3 --mock

# 2. Multi-seed paired Neutral vs. Steward sweep on Google AI Studio (K=128, T=10):
fishing-sim sweep `
  --scenario configs/scenarios/cpr64_neutral_google_ai_studio.yaml `
  --scenario configs/scenarios/cpr64_steward_google_ai_studio.yaml `
  --model gemini-3.8-flash --reasoning-effort high `
  --seasons 10 --carrying-capacity 128 `
  --seeds 42 43 --max-parallel 2 --sweep-dir runs/cpr128_t10_gemini38_high

# 3. Resume a paused or budget-capped run cleanly from atomic checkpoint.json:
fishing-sim run --resume runs/<run_folder> --max-total-tokens 600000 --max-tokens 24576

# 4. Inspect private CoT/beliefs/memory notes and export CSVs:
fishing-sim inspect runs/<run_folder> --agent fisher_4 --season 1
fishing-sim export runs/<run_folder>
```

*(Also supports OpenRouter `heterogeneous_openrouter.yaml`, NVIDIA NIM `*_nim.yaml`, Brev GPU `sustainable_brev_vllm.yaml`, and local Ollama via `--provider openai_compatible --base-url http://localhost:11434/v1`.)*

---

## 4. Supervisor PDF Reports & Standalone CSV Exports

All three scripts below are **zero-dependency standalone Python utilities** (safe to copy into a brand-new repository):

```powershell
# Constitutional Aggregation Lab PDF briefing (Markdown + HTML + Chrome/Edge PDF):
python .agents/skills/agg-sim-supervisor-report/scripts/generate_agg_supervisor_report.py `
  --title "Constitutional Aggregation Briefing (N=11)" `
  --sweep runs/<agg_sweep_dir> `
  --out-dir runs/supervisor_reports/<out_name>

# Seasonal fishing-sim PDF briefing (with exact DP optimum & MSY charts):
python .agents/skills/fishing-sim-supervisor-report/scripts/generate_supervisor_report.py `
  --title "Multi-Agent Commons Briefing" `
  --sweep runs/<fishing_sweep_dir> `
  --out-dir runs/supervisor_reports/<out_name>

# Standalone CSV export (auto-detects agg-sim or fishing-sim, single run OR entire sweep):
python .agents/skills/cot-belief-instrumentation/scripts/export_traces_csv.py runs/<run_or_sweep_dir>
```

---

## 5. Output Artifacts

- **`agg-sim` run (`runs/<run>/`):** `config_snapshot.json`, `phase1_rollcall.jsonl`, `phase2_discourse.jsonl`, `phase3_oracle.json`, `agents/*_traces.jsonl`, `a2a_wire.jsonl`, `budget_ledger.jsonl`, `report.md`, and `exports/{traces,discourse,oracle_worlds}.csv`.
- **`fishing-sim` run (`runs/<run>/`):** `config_snapshot.json`, `checkpoint.json`, `seasons.jsonl`, `common_comms.jsonl`, `agents/*_traces.jsonl`, `a2a_wire.jsonl`, `budget_ledger.jsonl`, `report.md`, and `exports/{traces,seasons}.csv`.
- **Sweeps (`runs/<sweep>/`):** `manifest.jsonl`, `sweep_summary.json`, and per-cell `runs/`.

---

## 6. Documentation & Contributor Map

- **[.agents/README.md](.agents/README.md)** — 1-glance contributor index for both always-on rules and all 7 modular skills.
- **[project-docs/NEXT_REPO_CONSTITUTIONAL_LEARNING_SPEC.md](project-docs/NEXT_REPO_CONSTITUTIONAL_LEARNING_SPEC.md)** — Consolidated 48-run findings & blueprint for the next repository (`episodic` + `windowed` Constitutional Learning).
- **[src/agg_sim/CODEBASE_GUIDE.md](src/agg_sim/CODEBASE_GUIDE.md)** & **[src/agg_sim/AGENTS.md](src/agg_sim/AGENTS.md)** — Low-level `agg-sim` architecture, 13 scenario YAMLs, and invariants.
- **[src/fishing_sim/FISHING_SIM_CODEBASE_GUIDE.md](src/fishing_sim/FISHING_SIM_CODEBASE_GUIDE.md)** & **[.agents/rules/fishing-sim-agents.md](.agents/rules/fishing-sim-agents.md)** — Low-level `fishing-sim` architecture, pool physics, and shared A2A engineering rules.
- **[project-docs/CODE_QUALITY_AUDIT.md](project-docs/CODE_QUALITY_AUDIT.md)** — Code audit log and refactor record.

---

## 7. Running Tests, Lint & Type Checks

```bash
ruff check src tests
mypy src
pytest -v
```

All **55 offline unit tests** (43 `fishing_sim` + 12 `agg_sim`) run in seconds with zero network calls or API keys. GitHub Actions CI (`.github/workflows/ci.yml`) validates Python `3.11` and `3.13`.
