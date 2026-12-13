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
cd /mnt/e/GitHub/s3armAI-sandbox-agents   # or your repo path
python3 -m venv ~/.venvs/fishing-sim
source ~/.venvs/fishing-sim/bin/activate
pip install --upgrade setuptools
pip install --no-build-isolation -e ".[dev]"
```

### Option B: Windows PowerShell

```powershell
cd E:\GitHub\s3armAI-sandbox-agents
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

### Quick CLI Overrides (Switch Provider / Model Without Editing YAML)

```bash
# Run any existing scenario against OpenRouter with a chosen reasoning model:
fishing-sim run --scenario configs/scenarios/overexploit_nim.yaml \
  --provider openrouter \
  --model deepseek/deepseek-r1-0528 \
  --seasons 10 \
  --reasoning-budget 16384
```

All CLI overrides:
- `--provider nvidia_nim|openrouter|openai|google_ai_studio|vllm|openai_compatible|mock`
- `--model <model_id>`
- `--base-url <url>`
- `--reasoning-effort none|minimal|low|medium|high|xhigh|max`
- `--reasoning-budget <int>`, `--max-tokens <int>`, `--rpm-limit <float>`, `--tpm-limit <int>`
- `--capture-belief` / `--no-capture-belief` (toggle structured private quantitative belief forecasts)
- `--subjective-memory` / `--no-subjective-memory` (persist private evolving `memory_note` hypotheses & forecast-vs-reality history)
- `--wire-log-mode full|compact|off` (control `a2a_wire.jsonl` verbosity on long 50-round sweeps)
- `--max-cost-usd <float>`, `--max-total-tokens <int>`, `--pause-on-truncation` (progressive between-season checkpoints for human review; never clips mid-turn CoT)
- `--resume <run_dir>` (resume cleanly from `<run_dir>/checkpoint.json` with optional raised budgets)
- `--seasons <int>`, `--pool <int>`, `--negotiation-mode round_parallel|sequential`, `--runs-dir <dir>`, `--mock`, `--quiet`

### Run Parallel Factorial Sweeps & Resume Checkpoints

```bash
# Multi-seed Google AI Studio sweep with shared RPM/TPM pacing and per-agent/sweep budget tracking:
fishing-sim sweep --scenario configs/scenarios/sustainable_google_ai_studio.yaml \
  --seeds 1 2 3 4 --sweep-dir runs/gemini_sweep --max-parallel 2

# Resume any paused or interrupted run with upgraded token/cost ceilings:
fishing-sim run --resume runs/<run_folder> --max-total-tokens 500000 --reasoning-budget 8192
```

### Inspect Chain-of-Thought Traces & Export Research CSVs

```bash
fishing-sim inspect runs/<run_folder> --agent fisher_4 --season 1
# Hide raw model thinking and view ReAct thoughts/beliefs/actions only:
fishing-sim inspect runs/<run_folder> --agent fisher_4 --no-raw-thinking
# Export flat traces.csv and seasons.csv for pandas / R / Stata:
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
  provider: openrouter               # nvidia_nim | openrouter | openai | vllm | openai_compatible | mock
  base_url: "https://openrouter.ai/api/v1"
  api_key_env: "OPENROUTER_API_KEY"
  model: "deepseek/deepseek-r1-0528"
  # reasoning_dialect: auto          # auto | nim | openrouter | openai | chat_template | none
  enable_thinking: true
  reasoning_budget: 16384            # or use reasoning_effort: high (not both on openrouter)
  negotiation_reasoning_budget: 4096
  max_tokens: 32768
  temperature: 0.7                   # set null for models that reject temperature (e.g. direct o4-mini)
  top_p: 0.95
  timeout_seconds: 300.0
  max_concurrency: 4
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
- `report.md` — Summary table (catches, `ALIVE`/`STARVED`, season trajectory, polls, **LLM Usage & Cost** table, sample CoT excerpts).
- `config_snapshot.json` — Exact physics, scenario, and resolved LLM settings (API keys excluded).
- `seasons.jsonl` — Per-season `pool_start`, `requested`, `actual`, `escapement`, `regenerated`, `pool_end`, `rationed`, `collapsed`.
- `common_comms.jsonl` — Chronological public messages, polls, votes, passes, and starvation events.
- `a2a_wire.jsonl` — Serialized A2A JSON-RPC request/response envelopes.
- `agents/<agent_id>_traces.jsonl` — Private ReAct steps, native `raw_thinking`, tool observations, tokens, `cost_usd` / `served_by_provider` (when reported), and latency.

---

## 5. Optional Local Model Serving

For running against a local OpenAI-compatible endpoint (such as Ollama with `configs/agents_local_14b/*/workflow.yaml`), see [LOCAL_14B_SETUP.md](LOCAL_14B_SETUP.md).

---

## 6. Running Tests, Lint & Type Checks

```bash
pytest -v
ruff check src tests
mypy src
```

GitHub Actions CI (`.github/workflows/ci.yml`) automatically runs `ruff`, `mypy`, and `pytest` across Python 3.11 and 3.13 on pushes and pull requests.
