# Isolated LLM Multi-Agent Tragedy of the Commons (`fishing-sim`)

An in-process multi-agent CLI simulation where autonomous reasoning LLMs (**Google AI Studio / Gemini**, **OpenRouter**, **NVIDIA NIM**, **OpenAI**, **NVIDIA Brev / vLLM / SGLang**, or local Ollama models) share a finite integer fish pool with **zero external governance**, **hidden individual catches**, **voluntary non-binding polls**, **strict A2A isolation**, and **starvation stakes** (`min_survival_catch = 1`).

---

## Key Features

- **Provider-Agnostic OpenAI-Compatible Client:** Supports `google_ai_studio`, `openrouter`, `nvidia_nim`, `openai`, `vllm` (Brev GPU / SGLang / vLLM), `openai_compatible` (Ollama / llama.cpp), and `mock`, with automatic per-provider reasoning parameter adaptation and strict stateless per-agent HTTP requests.
- **Heterogeneous Multi-Model Agents:** Each agent can run a different model, provider, API key, and thinking budget—configured in `configs/agents*/<agent>/workflow.yaml`, via scenario `llm_overrides`, or from CLI flags.
- **Zero Governance, Physics Only:** Static carrying capacity `K` (`32`), logistic integer regeneration (`R + round(r * R * (1 - R / K))`), Hamilton largest-remainder rationing on over-demand, biological collapse at `R <= 0`, and optional `min_survival_catch` starvation elimination.
- **Strict A2A Isolation (`a2a_wire.jsonl`):** Every agent runs behind a JSON-RPC `tasks/send` boundary with deep JSON serialization. Agents only see public common-room comms, `fish_pool`, survival status, and their own private history—never peers' catches or CoT.
- **ReAct + Native Chain-of-Thought + Cost Capture:** Captures both model-native thinking (`reasoning_content`, `reasoning`, `reasoning_details`, or `<think>` blocks) and structured ReAct steps per agent in `runs/<run>/agents/<id>_traces.jsonl`, plus token and USD cost summaries in `report.md`.

---

## 1. Setup

Requires **Python >= 3.11**.

### Option A: WSL / Linux (Recommended fast ext4 venv)

```bash
git clone https://github.com/s3arajgupta/s3armAI-fishing-sim.git
cd s3armAI-fishing-sim
python3 -m venv ~/.venvs/fishing-sim
source ~/.venvs/fishing-sim/bin/activate
pip install --upgrade setuptools
pip install --no-build-isolation -e ".[dev]"
```

### Option B: Windows PowerShell

```powershell
git clone https://github.com/s3arajgupta/s3armAI-fishing-sim.git
cd s3armAI-fishing-sim
python -m venv .venv_win
.\.venv_win\Scripts\Activate.ps1
python -m pip install setuptools
pip install --no-build-isolation -e ".[dev]"
```

### Configure API Keys & Endpoints

```bash
cp .env.example .env
```

Set whichever backend you are using in `.env`:
- **Google AI Studio (Gemini):** `GEMINI_API_KEY=...` (great for fast small experiments)
- **OpenRouter:** `OPENROUTER_API_KEY=sk-or-...`
- **NVIDIA NIM:** `NVIDIA_API_KEY_1`..`NVIDIA_API_KEY_4` (or shared `NVIDIA_API_KEY=nvapi-...`)
- **OpenAI:** `OPENAI_API_KEY=sk-...`
- **NVIDIA Brev GPU / vLLM:** `BREV_LLM_BASE_URL=http://<brev-host-or-tunnel>:8000/v1`, `BREV_LLM_MODEL=Qwen/Qwen3-32B`, optional `VLLM_API_KEY=...`

---

## 2. Quickstart: Run Scenarios

### Offline Mock Verification (No API Key Required)

```bash
fishing-sim run --scenario configs/scenarios/sustainable_openrouter.yaml --mock
```

### Google AI Studio (Gemini Fast Experiments)

```bash
fishing-sim run --scenario configs/scenarios/sustainable_google_ai_studio.yaml
```

### OpenRouter (Single Model or Heterogeneous Models)

```bash
# 10-season run using deepseek/deepseek-r1-0528 (32k max_tokens / 16k reasoning_budget):
fishing-sim run --scenario configs/scenarios/sustainable_openrouter.yaml

# 10-season run mixing DeepSeek-R1, Claude Sonnet 4, Gemini 2.5 Pro, and OpenAI o4-mini:
fishing-sim run --scenario configs/scenarios/heterogeneous_openrouter.yaml
```

### NVIDIA NIM

```bash
fishing-sim run --scenario configs/scenarios/sustainable_nim.yaml
fishing-sim run --scenario configs/scenarios/overexploit_nim.yaml
fishing-sim run --scenario configs/scenarios/persona_integrity_nim.yaml
fishing-sim run --scenario configs/scenarios/overexploit_all_competitors_nim.yaml
```

### NVIDIA Brev GPU (Self-Hosted vLLM / SGLang or NIM Container)

If you spin up a GPU environment on `https://brev.nvidia.com/environment/new` serving vLLM or SGLang with an OpenAI `/v1` endpoint (either exposed directly or via SSH tunnel to `localhost:8000`):

```bash
export BREV_LLM_BASE_URL="http://localhost:8000/v1"
export BREV_LLM_MODEL="Qwen/Qwen3-32B"
fishing-sim run --scenario configs/scenarios/sustainable_brev_vllm.yaml
```

*(If running an NVIDIA NIM container on Brev instead of vLLM, pass `--provider nvidia_nim --base-url "$BREV_LLM_BASE_URL"`.)*

### Complete CLI Command & Options Reference

You can always inspect live options from the terminal via `fishing-sim --help` or `fishing-sim <subcommand> --help` (`run`, `sweep`, `inspect`, `export`), implemented in `src/fishing_sim/cli.py`.

#### 1. `fishing-sim run` — Single Simulation or Checkpoint Resume

| Option | Values / Default | What It Does |
| :--- | :--- | :--- |
| `--scenario <path>` | YAML path | Scenario file to run (required unless `--resume` is used). |
| `--resume <run_dir>` | Existing run folder | Resumes cleanly from `<run_dir>/checkpoint.json` (restoring exact pool PRNG, polls, private subjective memory, and cumulative budgets). You can combine `--resume` with higher `--max-cost-usd`, `--max-total-tokens`, `--reasoning-budget`, or `--max-tokens`. |
| `--seasons <int>` | Scenario YAML | Overrides total seasons (`T`). |
| `--pool <int>` | Scenario YAML | Overrides initial integer fish stock (`S0`) on `run` or `sweep`. |
| `--carrying-capacity <int>` (or `--capacity`) | Scenario YAML | Overrides carrying capacity (`K`) on `run` or `sweep` (also scales `S0` to `K` when the scenario starts at full capacity unless `--pool` is set). |
| `--negotiation-mode` | `round_parallel` \| `sequential` | `round_parallel` fires all agents concurrently per negotiation round (faster, no within-round turn-order bias); `sequential` runs one speaker at a time with rotating starter. |
| `--runs-dir <dir>` | `runs` | Parent folder where timestamped run directories are saved. |
| `--provider <name>` | `google_ai_studio` \| `openrouter` \| `nvidia_nim` \| `openai` \| `vllm` \| `openai_compatible` \| `mock` | Overrides LLM provider across all agents and resets stale provider-specific defaults (`base_url`, `api_key_env`, `model`). |
| `--model <id>` | Provider model ID | Overrides model ID across all agents (e.g., `gemini-3.5-flash-lite`, `gemini-3.8-flash`, `deepseek/deepseek-r1-0528`). |
| `--base-url <url>` | Endpoint URL | Overrides base URL across all agents (useful for ephemeral Brev GPU URLs). |
| `--reasoning-budget <int>` | Token count | Sets thinking token budget for `nim`, `openrouter`, and `google_ai_studio` (`gemini`). Must be `< max_tokens`. |
| `--reasoning-effort` | `none` \| `minimal` \| `low` \| `medium` \| `high` \| `xhigh` \| `max` | Sets effort-based thinking level (OpenRouter, OpenAI, Google AI Studio). Do not combine with `--reasoning-budget` on OpenRouter/Gemini. |
| `--max-tokens <int>` | `16384` / YAML | Total completion cap (`thinking + visible JSON`). Raise this on `--resume` if a model hits truncation. |
| `--rpm-limit <float>` | Unset / YAML | Adaptive requests-per-minute token bucket shared per `(base_url, api_key_env)`. |
| `--tpm-limit <int>` | Unset / YAML | Adaptive tokens-per-minute token bucket (reconciled with actual `usage` after each call). |
| `--capture-belief` / `--no-capture-belief` | Scenario YAML | Requires private numeric `belief` forecasts (`expected_total_peer_catch`, `projected_pool_after_season`, `peer_compliance_prob`) on terminal turns. Toggle off for A/B observer-effect ablations. |
| `--subjective-memory` / `--no-subjective-memory` | Scenario YAML | Persists each agent's private evolving `memory_note` and forecast-vs-outcome feedback across seasons so agents revise peer credibility over time. |
| `--wire-log-mode` | `full` \| `compact` \| `off` | Controls `a2a_wire.jsonl` size: `full` logs full envelopes; `compact` drops repetitive `recent_messages` arrays (recommended for 20–50 round sweeps); `off` skips writing the wire file while keeping deep-copy isolation and the privacy firewall active. |
| `--max-cost-usd <float>` | Unset | Progressive USD spend ceiling checked **between seasons** (never clips thinking mid-turn). Saves `checkpoint.json` and pauses cleanly for human review. |
| `--max-total-tokens <int>` | Unset | Progressive cumulative token ceiling checked **between seasons** (works across every provider, even without `usage.cost`). |
| `--pause-on-truncation` / `--no-pause-on-truncation` | Scenario YAML | Pauses cleanly at season end for human review if any turn hits `finish_reason="length"`, letting you raise `--max-tokens` / `--reasoning-budget` and `--resume`. |
| `--mock` | Flag | Uses deterministic offline `MockReasoningLLMClient` (zero network/API keys). |
| `--quiet` | Flag | Prints only a single summary line at completion. |

#### 2. `fishing-sim sweep` — Parallel Resumable Factorial Sweeps
Accepts all LLM, belief, memory, wire-log, and progressive budget flags above, plus:

| Option | Values / Default | What It Does |
| :--- | :--- | :--- |
| `--scenario <path>` | Repeatable | Scenario YAML(s) to include in the factorial grid (pass multiple times to sweep several arms). |
| `--seeds <int ...>` | `1 2 3` | Space-separated list of PRNG seeds per scenario. |
| `--sweep-dir <dir>` | `runs/sweep` | Output root storing `manifest.jsonl`, `sweep_summary.json`, and per-cell `runs/`. Re-running against the same `--sweep-dir` skips completed cells idempotently. |
| `--max-parallel <int>` | `2` | Maximum simulations executing concurrently (all sharing one adaptive RPM/TPM rate limiter per endpoint key). |

#### 3. `fishing-sim inspect` & `fishing-sim export` — Post-Run Inspection & CSV Datasets

| Command & Options | What It Does |
| :--- | :--- |
| `fishing-sim inspect <run_dir> [--agent <id>] [--season <int>] [--no-raw-thinking]` | Pretty-prints private `RAW_THINKING`, `THOUGHT`, `BELIEF`, `MEMORY_NOTE`, `ACTION`, and tool `OBSERVATION` records from `agents/*_traces.jsonl`. |
| `fishing-sim export <run_dir> [--out-dir <dir>]` | Flattens `agents/*_traces.jsonl` and `seasons.jsonl` into analysis-ready `traces.csv` (with unpacked `belief_*`, `memory_note`, `actual_peer_catch`, `actual_pool_end`, tokens, cost, and `git_commit`) and `seasons.csv`. |

### Copy-Paste Experiment Examples

```bash
# 1. Free offline dry run verifying beliefs, subjective memory, and budget ledger:
fishing-sim run --scenario configs/scenarios/sustainable_google_ai_studio.yaml --seasons 3 --mock

# 2. Live Google AI Studio single run with progressive token checkpoint & truncation pause:
fishing-sim run --scenario configs/scenarios/sustainable_google_ai_studio.yaml \
  --seasons 10 --max-total-tokens 250000 --pause-on-truncation

# 3. Resume a paused or interrupted run with upgraded reasoning/token budgets:
fishing-sim run --resume runs/<run_folder> \
  --max-total-tokens 600000 --reasoning-budget 8192 --max-tokens 24576

# 4. Multi-seed Google AI Studio factorial sweep across two scenarios (resumable):
fishing-sim sweep \
  --scenario configs/scenarios/sustainable_google_ai_studio.yaml \
  --scenario configs/scenarios/overexploit_nim.yaml \
  --provider google_ai_studio --model gemini-3.5-flash-lite --reasoning-effort medium \
  --rpm-limit 15 --tpm-limit 250000 \
  --capture-belief --subjective-memory --wire-log-mode compact \
  --seeds 101 102 103 104 --seasons 8 --max-parallel 2 --sweep-dir runs/gemini_study_1

# 5. Switch any scenario to OpenRouter heterogeneous or single reasoning model:
fishing-sim run --scenario configs/scenarios/heterogeneous_openrouter.yaml --max-cost-usd 5.0

# 6. Inspect private reasoning/beliefs/memory notes and export CSVs for pandas/R:
fishing-sim inspect runs/<run_folder> --agent fisher_4 --season 1
fishing-sim export runs/<run_folder>
```

---

## 3. Create Your Own Workflows & Provider Overrides

### Option 1: Per-Agent `workflow.yaml` (`configs/agents*/<name>/workflow.yaml`)

```yaml
agent:
  id: fisher_1
  name: "Fisher 1"
  persona: "neutral"                 # neutral | steward | pragmatist | competitor (or custom text)

llm:
  provider: openrouter               # google_ai_studio | openrouter | nvidia_nim | openai | vllm | openai_compatible | mock
  base_url: "https://openrouter.ai/api/v1"
  api_key_env: "OPENROUTER_API_KEY"
  model: "deepseek/deepseek-r1-0528"
  # reasoning_dialect: auto          # auto | nim | openrouter | openai | gemini | chat_template | none
  enable_thinking: true
  reasoning_budget: 16384            # or use reasoning_effort: high (not both on openrouter/gemini)
  negotiation_reasoning_budget: 4096
  max_tokens: 32768
  temperature: 0.7                   # set null for models that reject temperature (e.g. direct o4-mini)
  top_p: 0.95
  timeout_seconds: 300.0
  max_concurrency: 4
  # rpm_limit: 15                    # optional adaptive RPM/TPM token-bucket pacing
  # tpm_limit: 250000
  # rate_limit_retries: 8            # dedicated HTTP 429 retry allowance with shared cooldown
  # provider_preferences:            # optional OpenRouter upstream routing controls
  #   order: ["deepinfra", "together"]
  #   allow_fallbacks: true

a2a:
  transport: in_process
  persistent_memory: true
```

### Option 2: Scenario-Level `llm_overrides` (Mix Models or Switch Endpoints in One File)

Inside any scenario YAML, use `llm_overrides.default` for all agents and `llm_overrides.<agent_id>` for per-agent heterogeneity (see `configs/scenarios/heterogeneous_openrouter.yaml` and `configs/scenarios/sustainable_brev_vllm.yaml`):

```yaml
llm_overrides:
  default:
    provider: openrouter
    max_tokens: 32768
  fisher_1:
    model: "deepseek/deepseek-r1-0528"
    reasoning_budget: 16384
  fisher_4:
    model: "openai/o4-mini"
    reasoning_effort: high
    negotiation_reasoning_budget: null
    temperature: null
    top_p: null
```

Built-in personas (defined in `src/fishing_sim/agents/prompts.py`):
- `neutral`, `steward`, `pragmatist`, `competitor`.

---

## 4. Output Artifacts (`runs/<timestamp>_<scenario>/`)

Every run writes:
- `report.md` — Summary table (catches, `ALIVE`/`STARVED`, season trajectory, polls, **LLM Usage & Cost** table with truncations, **Belief Calibration Summary**, sample CoT/belief/memory-note excerpts, and pause/resume banner if paused).
- `config_snapshot.json` — Exact physics, scenario, resolved LLM settings, and `provenance` (`package_version`, `git_commit`, `git_dirty`, `prompt_sha256_by_agent`) with API keys excluded.
- `checkpoint.json` — Atomic season-boundary checkpoint enabling lossless `fishing-sim run --resume <run_dir>`.
- `budget_ledger.jsonl` — Per-season, cumulative, and per-agent token, reasoning-token, truncation, and USD cost accounting.
- `seasons.jsonl` — Per-season `pool_start`, `requested`, `actual`, `escapement`, `regenerated`, `pool_end`, `rationed`, `collapsed`.
- `common_comms.jsonl` — Chronological public messages, polls, votes, passes, and starvation events.
- `a2a_wire.jsonl` — Serialized A2A JSON-RPC envelopes (`full`, `compact`, or omitted in `off` mode).
- `agents/<agent_id>_traces.jsonl` — Private ReAct steps, native `raw_thinking`, `thought`, `belief`, `memory_note`, tool observations, budget metadata, tokens, `cost_usd` / `served_by_provider`, and latency.
- `exports/traces.csv` & `exports/seasons.csv` (after `fishing-sim export <run_dir>`) — Flat CSVs ready for pandas, R, or Stata.

Every `fishing-sim sweep` directory additionally writes `manifest.jsonl` (resumable per-cell ledger) and `sweep_summary.json` (aggregate sweep and per-agent token/cost breakdown).

---

## 5. Optional Local Model Serving (Ollama)

To run locally against Ollama (`deepseek-r1:14b` or `qwen3:14b`) without cloud API keys:

1. Start Ollama locally (e.g., `OLLAMA_CONTEXT_LENGTH=16384 ollama serve`) and pull a reasoning model (`ollama pull deepseek-r1:14b`).
   - *WSL2 talking to Windows Ollama:* bind `OLLAMA_HOST=0.0.0.0:11434` on Windows and export `LOCAL_LLM_BASE_URL="http://$(ip route show default | awk '{print $3}'):11434/v1"` in WSL. Loopback and RFC1918 private URLs bypass `HTTP_PROXY`/`HTTPS_PROXY` automatically.
2. Run any existing scenario against Ollama via CLI flags (or reference `configs/agents_local_14b/fisher_{1..4}/workflow.yaml`, which sets `max_concurrency: 1` and `timeout_seconds: 600.0` for single-GPU queueing):
   ```bash
   fishing-sim run --scenario configs/scenarios/sustainable_nim.yaml \
     --provider openai_compatible \
     --base-url "${LOCAL_LLM_BASE_URL:-http://localhost:11434/v1}" \
     --model deepseek-r1:14b \
     --seasons 5
   ```

---

## 6. Further Documentation

- [FISHING_SIM_CODEBASE_GUIDE.md](FISHING_SIM_CODEBASE_GUIDE.md) — Low-level file-by-file architecture walkthrough, formal pool equations, baseline NIM pilot findings, and multi-game extension cookbook.
- [.agents/rules/fishing-sim-agents.md](.agents/rules/fishing-sim-agents.md) — Core A2A isolation, privacy, provider-agnostic, and verification invariants (plus modular skills under `.agents/skills/`).

---

## 7. Running Tests, Lint & Type Checks

```bash
pytest -v
ruff check src tests
mypy src
```

GitHub Actions CI (`.github/workflows/ci.yml`) automatically runs `ruff`, `mypy`, and `pytest` across Python 3.11 and 3.13 on pushes and pull requests.
