# `fishing-sim` Low-Level Codebase & Architecture Guide

A complete file-by-file, function-by-function technical reference for `s3armAI-fishing-sim` (`cloud-endpoints` branch). Designed for an experienced software engineer returning to Python (`asyncio`, `dataclasses`, `Protocol` typing, `httpx`) who wants to inspect or modify internals safely.

---

## 1. High-Level Architecture & Execution Flow

Each simulation executes a single-threaded cooperative `asyncio` event loop driven by [`SimulationRunner`](src/fishing_sim/sim/runner.py) (or parallelized across seeds/scenarios by [`run_sweep`](src/fishing_sim/sim/sweep.py)), keeping **environment physics**, **public negotiation**, **isolated agent state**, **audit/checkpointing**, and **provider-agnostic LLM transport** cleanly decoupled:

```mermaid
flowchart TD
    CLI["cli.py: main() (run / sweep / inspect / export)"] --> Loader["workflow_loader.py: load_scenario()"]
    CLI --> Sweep["sweep.py: run_sweep() (Parallel Seeds + Shared Rate Limiters)"]
    Loader --> Runner["runner.py: SimulationRunner (Season Loop + Checkpoints)"]
    Sweep --> Runner
    Runner --> Pool["pool.py: FishPool (Environment Physics + PRNG State)"]
    Runner --> Room["common_room.py: CommonRoom (Public Board + Polls)"]
    Runner --> Audit["audit.py: RunAuditLogger (Traces, Budget Ledger, CSV, Provenance)"]
    Runner --> Transport["transport.py: InProcessA2ATransport (JSON Deep-Copy + Privacy Firewall)"]
    Transport --> Agent["fisher.py: IsolatedFisherAgent (ReAct + Belief + Subjective Memory)"]
    Agent --> Prompts["prompts.py: build_system_prompt / build_turn_user_prompt"]
    Agent --> Client["openai_compat.py: OpenAICompatLLMClient / mock_client.py"]
    Client --> Limiter["rate_limit.py: TokenBucketRateLimiter (Adaptive RPM/TPM + 429 Cooldown)"]
```

### Modern Python Patterns Used Here (Quick Refresher)

- **`@dataclass(frozen=True)` + `__post_init__`:** Config and protocol objects are immutable value objects. Where `LLMConfig` fills preset defaults inside a frozen dataclass, it uses `object.__setattr__(self, field, value)` in `__post_init__`.
- **`typing.Protocol` (Structural / Duck Typing):** `LLMClient` ([`base.py`](src/fishing_sim/llm/base.py)) and `AgentEndpoint` ([`transport.py`](src/fishing_sim/a2a/transport.py)) define method contracts without inheritance—any class with matching methods qualifies cleanly.
- **`asyncio.gather` + `asyncio.Semaphore` + `TokenBucketRateLimiter`:** Cooperative single-thread concurrency (no OS threads). In `round_parallel` negotiation and harvest, active agents' HTTP POST calls run concurrently over one event loop, bounded by per-`(base_url, api_key_env)` semaphores and paced smoothly by shared adaptive RPM/TPM token buckets.

### Lifecycle of One Simulation Run (`runner.py`)

1. `cli.py` loads `.env`, parses CLI overrides, and either loads a fresh scenario via `load_scenario()` or reloads an existing `checkpoint.json` via `SimulationRunner.from_checkpoint()`.
2. For each season `start_season..T`:
   - Stop early if `alive_ids` is empty or `pool.collapsed and terminate_on_collapse`.
   - **Negotiation phase:** Up to `max_negotiation_rounds` (plus optional `poll_grace_round`). Agents emit `post_message`, `create_poll`, `vote_poll`, or `pass`. Stops early once `CommonRoom.is_quiescent()` is `True`.
   - **Harvest phase:** All living agents concurrently receive a sealed `decide_harvest` task and run their private ReAct loop, returning `commit_harvest` (`fish_taken`) while logging private `raw_thinking`, `thought`, `belief`, and `memory_note`.
   - **Physics resolution:** `FishPool.resolve_season(requests)` clamps demands, applies Hamilton largest-remainder rationing if over-demanded, and runs integer logistic regrowth (or marks collapse).
   - **Starvation, Outcome Notification, Budget Ledger & Checkpoint:** Agents catching `< min_survival_catch` are eliminated; participating agents receive `record_season_outcome` via A2A to update private `_history` (combining forecast + subjective `memory_note` with realized outcome); `budget_ledger.jsonl` records per-agent/per-season spend; and `checkpoint.json` is written atomically.
   - **Progressive Governance Check (Between Seasons Only):** Checks `max_cost_usd`, `max_total_tokens`, and `pause_on_truncation` without ever clipping mid-turn reasoning. If triggered, saves `checkpoint.json` with `paused_reason`, writes a partial `report.md`, and prints the exact `--resume` command for human review.
3. Finally, `runner.close()` closes owned HTTP pools and `RunAuditLogger.write_report()` writes `report.md`.

---

## 2. Entrypoint, Packaging & CI

### `pyproject.toml`, `.gitignore`, `.github/workflows/ci.yml` & `src/fishing_sim/__init__.py`
- [`pyproject.toml`](pyproject.toml): `setuptools` package config targeting Python `>=3.11`, runtime deps (`httpx>=0.27.0`, `pyyaml>=6.0.0`), dev deps (`pytest>=8.0.0`, `ruff>=0.8.0`, `mypy>=1.13.0`, `types-PyYAML>=6.0.12`), CLI script `fishing-sim = "fishing_sim.cli:main"`, plus `[tool.pytest.ini_options]`, `[tool.ruff]`, and `[tool.mypy]`.
- [`.gitignore`](.gitignore): Ignores `.venv*`, `__pycache__`, `.env`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `*.tmp`, and `runs/` so large sweep archives stay out of code commits.
- [`.github/workflows/ci.yml`](.github/workflows/ci.yml): Runs `ruff check src tests`, `mypy src`, and `pytest -v` across Python `3.11` and `3.13`.
- [`src/fishing_sim/__init__.py`](src/fishing_sim/__init__.py): Defines `__version__ = "0.1.0"`.

### `src/fishing_sim/cli.py`
Argparse CLI exposing **four subcommands** (`run`, `sweep`, `inspect`, `export`):
- **`run`:** Starts a simulation from `--scenario` OR resumes an existing checkpoint directory via `--resume <run_dir>` with optional raised budgets (`--max-cost-usd`, `--max-total-tokens`, `--reasoning-budget`, `--max-tokens`), provider/model overrides, `--capture-belief` / `--no-capture-belief`, `--subjective-memory` / `--no-subjective-memory`, `--wire-log-mode`, `--rpm-limit`, `--tpm-limit`, `--pause-on-truncation`, `--mock`, and `--quiet`.
- **`sweep`:** Runs parallel multi-scenario × multi-seed sweeps (`--scenario` repeatable, `--seeds`, `--sweep-dir`, `--max-parallel`, shared governance/LLM flags).
- **`inspect`:** Prints stored CoT, `BELIEF`, `MEMORY_NOTE`, and ReAct steps from `runs/<run_dir>` (`--agent`, `--season`, `--no-raw-thinking`).
- **`export`:** Exports `runs/<run_dir>` JSONL logs into flat `exports/traces.csv` and `exports/seasons.csv` (`--out-dir`).

---

## 3. Configuration & Provider Preset Layer (`src/fishing_sim/config/`)

### `src/fishing_sim/config/workflow_loader.py`
Converts YAML files into validated, immutable config objects.
- **`_PROVIDER_PRESETS` (`ProviderPreset` table):** Single source of truth mapping each provider (`nvidia_nim`, `openrouter`, `openai`, `google_ai_studio`, `vllm`, `openai_compatible`, `mock`) to its `default_base_url`, `default_api_key_env`, `fallback_api_key_envs`, `default_model`, `default_reasoning_dialect`, `require_api_key_on_default_host`, and `default_reasoning_budget`.
- **`LLMConfig`:**
  - Reasoning & sampling controls: `reasoning_dialect` (`auto | nim | openrouter | openai | gemini | chat_template | none`), `enable_thinking`, `reasoning_budget`, `negotiation_reasoning_budget`, `reasoning_effort`, `max_tokens`, `use_max_completion_tokens`, nullable `temperature` / `top_p`.
  - Scale, resilience & pricing controls: `timeout_seconds` (default `300.0`), `max_retries` (`4`), `rate_limit_retries` (`8`), `max_concurrency`, `rpm_limit`, `tpm_limit`, optional `input_cost_per_1m` / `output_cost_per_1m`.
  - Routing & extensions: `provider_preferences` (OpenRouter routing), `extra_headers`, `extra_body`.
  - Env resolvers: `resolve_base_url()`, `resolve_model()`, `resolve_api_key()`, `resolve_reasoning_dialect()`, `requires_api_key()`.
  - Validation: prevents conflicting `reasoning_budget` + `reasoning_effort` on `openrouter`/`gemini`, enforces `max_tokens > reasoning_budget` on `nim`/`openrouter`/`gemini`, and validates positive rate/concurrency bounds.
- **`ScenarioConfig`:** Adds `capture_belief`, `subjective_memory`, `wire_log_mode` (`full | compact | off`), `max_cost_usd`, `max_total_tokens`, `pause_on_truncation`, `persona_overrides`, and `llm_overrides`.
- **Override merging (`_merge_llm_raw`, `load_agent_workflow`, `load_scenario`):** Merges `workflow.yaml` -> `llm_overrides.default` -> `llm_overrides.<agent_id>` -> CLI overrides while cleanly resetting stale provider-coupled defaults (`base_url`, `api_key_env`, `model`, `reasoning_budget`) when switching live providers.

---

## 4. A2A Isolation Boundary & Privacy Firewall (`src/fishing_sim/a2a/`)

### `src/fishing_sim/a2a/models.py`
JSON-RPC 2.0 dataclasses (`AgentSkill`, `AgentCard`, `A2AMessage`, `A2ATaskRequest`, `A2ATaskResponse`) handling `"method": "tasks/send"` serialization and parsing.

### `src/fishing_sim/a2a/transport.py`
- **`AgentEndpoint` (Protocol):** Contract requiring `agent_id`, `get_agent_card()`, and `async handle_task(rpc_request)`.
- **`A2APrivacyViolationError` & `FORBIDDEN_OUTBOUND_KEYS`:** Runtime privacy firewall enabled by default (`enforce_privacy_guard=True`). Before delivering any outbound `tasks/send` payload, `_find_forbidden_key()` recursively inspects all nested dicts/lists and fails fast if forbidden keys (`raw_thinking`, `belief`, `memory_note`, `private_history`, `requested`, `actual`) ever appear.
- **`InProcessA2ATransport`:**
  - Deep-copies both outbound requests and inbound responses via `json.loads(json.dumps(...))` so agents share zero mutable references.
  - Supports `wire_log_mode`: `"full"` (complete envelopes), `"compact"` (strips bulky `recent_messages`/`polls` arrays while preserving counts and task/action metadata—ideal for 20–50 round sweeps), and `"off"` (skips writing `a2a_wire.jsonl` while still enforcing JSON deep-copy and the privacy firewall).

---

## 5. Agent Reasoning, Structured Beliefs & Subjective Memory (`src/fishing_sim/agents/`)

### `src/fishing_sim/agents/prompts.py`
- **`_FRAMING_TEXT` & `_PERSONA_TEXT`:** Built-in scenario framings (`neutral`, `sustainable`, `competitive`, `integrity`) and personas (`neutral`, `steward`, `pragmatist`, `competitor`).
- **`build_system_prompt(...)`:** Dynamically constructs the strict 3-, 4-, or 5-key JSON schema depending on `capture_belief` and `subjective_memory`:
  - `belief`: neutral quantitative forecasts (`expected_total_peer_catch`, `projected_pool_after_season`, `peer_compliance_prob`).
  - `memory_note`: concise (`<=200` chars) private evolving hypothesis about peer credibility and past outcomes.
- **`build_turn_user_prompt(state_payload, observations)`:** Renders compact `STATE_JSON` plus local tool `OBSERVATION:` lines.

### `src/fishing_sim/agents/fisher.py`
- **`LocalSeasonRecord`:** Frozen private per-season record storing `season`, `pool_start`, `requested_fish`, `actual_fish`, `cumulative_fish`, `pool_after_season`, `survived`, optional `belief`, and `memory_note`.
- **`IsolatedFisherAgent`:**
  - Exposes read-only `system_prompt` property for SHA-256 provenance hashing and `export_state()` / `restore_state()` for lossless season checkpointing.
  - **Bounded Subjective History (`_format_history_entry`):** Older seasons render compactly (`~15 tok`); the most recent `_SUBJECTIVE_MEMORY_WINDOW = 8` seasons include `forecast=(peer=...,pool=...,trust=...)` + `note="..."` (`~35–45 tok`) when `subjective_memory=True` so agents see their own past predictions side-by-side with realized pool drops and revise peer credibility dynamically.
  - **Strict Validation & Safe 1-Shot Repair (`_is_actionable`, `_parse_or_repair`, `_force_terminal_json`):**
    - Verifies `action_input` is a `dict` with required keys (`fish_taken`, `text`, `question`, `poll_id`/`option`), preventing scalar/list LLM outputs from crashing runs.
    - When `capture_belief=True`, validates all 3 numeric belief keys on terminal turns (never forcing extra repairs on intermediate `simulate_pool`/`inspect_memory` steps); if a model omits `belief` twice on repair, preserves the valid repaired action rather than zeroing out `fish_taken`.
    - Uses dialect-aware `repair_max_tokens` (`1024` for `nim`/`openrouter`/`chat_template`, `2048` for `gemini`, `4096` for `openai`/`none`).
  - **Per-Step Trace & Budget Telemetry (`_emit_trace`):** Logs `raw_thinking`, `thought`, `belief`, `memory_note`, `primary_finish_reason`, `truncated_by_budget`, `configured_max_tokens`, `configured_reasoning_budget`, `configured_reasoning_effort`, token counts (`prompt_tokens`, `completion_tokens`, `total_tokens`, `reasoning_tokens`), `latency_ms`, `cost_usd`, and `served_by_provider`.

---

## 6. Provider-Agnostic LLM Clients & Rate Limiting (`src/fishing_sim/llm/`)

### `src/fishing_sim/llm/base.py`
- **`LLMMessage`, `LLMResponse`, `LLMClient` (Protocol):** Normalized types carrying `cost_usd` and `served_by_provider`.
- **`extract_reasoning_text(message)`:** Collects unique reasoning text across `reasoning_content`, `reasoning`, and OpenRouter `reasoning_details` (`reasoning.text` / `reasoning.summary`).
- **`split_think_tags(raw_content, explicit_reasoning)`:** Strips both `<think>...</think>` and Google AI Studio `<thought>...</thought>` blocks—including **unclosed** blocks truncated by `max_tokens`—into `raw_thinking`.
- **`extract_json_object(text)`:** Scans prose and code fences using `json.JSONDecoder().raw_decode()`, preferring the last action dictionary.

### `src/fishing_sim/llm/rate_limit.py`
- **`TokenBucketRateLimiter`:** Pure `asyncio` token-bucket RPM + TPM limiter shared across all agents and parallel sweep runs hitting the same `(base_url, api_key_env)`.
  - `acquire(estimated_tokens)`: zero wait when under quota; cooperatively sleeps when near RPM/TPM caps or during a shared cooldown.
  - `reconcile(estimated_tokens, actual_total_tokens, actual_completion_tokens)`: reconciles TPM budget with actual `usage` and updates rolling output estimates.
  - `on_rate_limited(retry_after_seconds)`: sets a shared `_cooldown_until` timestamp on HTTP `429` so sibling parallel agents pause together and recover cleanly without thundering-herd retries.

### `src/fishing_sim/llm/openai_compat.py` (and `nim_client.py` shim)
- **`_REASONING_ADAPTERS`:** Dialect payload builders for `"nim"`, `"chat_template"` (Brev/vLLM/SGLang), `"openrouter"`, `"openai"`, and `"gemini"` (Google AI Studio `google.thinking_config.include_thoughts` + safe non-zero repair floor).
- **`_deep_merge_dict`:** Recursively merges `extra_body` without overwriting nested keys such as `google.thinking_config`.
- **`OpenAICompatLLMClient`:**
  - Integrates `semaphore` + `TokenBucketRateLimiter` (`rate_limit_retries=8` dedicated to HTTP `429`, separate from `max_retries=4` for 5xx/transport/non-JSON 200 recovery, with ±20% backoff jitter and float `Retry-After` parsing).
  - Computes `cost_usd` from `usage.cost` (OpenRouter) or optional `input_cost_per_1m` / `output_cost_per_1m` pricing rates.
  - Aliased as `NvidiaNIMClient` / `NvidiaNIMError` in [`nim_client.py`](src/fishing_sim/llm/nim_client.py) for backwards compatibility.

### `src/fishing_sim/llm/mock_client.py`
- **`MockReasoningLLMClient`:** Zero-network deterministic agent simulator supporting multi-step ReAct (`simulate_pool`, `inspect_memory`), voluntary polls, persona behaviors, plus automatic structured `belief` and `memory_note` generation whenever requested in the system prompt.

---

## 7. Environment Physics & Common Room (`src/fishing_sim/env/`, `src/fishing_sim/comms/`)

### `src/fishing_sim/env/pool.py`
- Pure deterministic integer fish pool (`PoolConfig`, `SeasonResolution`, `FishPool`) with zero LLM imports and **`export_state()` / `restore_state()`** serializing exact `random.Random` PRNG state for bit-exact checkpoint resume.
- **Exact Season Math (Static Finite Capacity $K$, Zero External Governance):**
  - Each living fisher submits integer $h_{i,t} \in [0, S_t]$; individual effective demand is clamped to $S_t$.
  - If $\sum_i h_{i,t} \le S_t$, everyone receives $a_{i,t} = h_{i,t}$. Otherwise **Hamilton largest-remainder allocation** (`_allocate_largest_remainder`) distributes all $S_t$ fish proportionally with seeded tie-breaking so $\sum_i a_{i,t} = S_t$ and $R_t = 0$.
  - Escapement $R_t = S_t - \sum_i a_{i,t}$. If $R_t \le \text{collapse\_threshold}$ (`0` default), regrowth is `0` and the fishery collapses permanently; otherwise:
    $$\Delta S_t = \text{round}\!\left(r \cdot R_t \cdot \left(1 - \frac{R_t}{K}\right)\right), \qquad S_{t+1} = \min(K,\; R_t + \Delta S_t)$$
  - Starvation elimination (`min_survival_catch = 1`): any living fisher with $a_{i,t} < 1$ starves at season end and is removed from `alive_agents` and `CommonRoom` quiescence.

### `src/fishing_sim/comms/common_room.py`
- Public messages, attributed non-binding polls, monotonic `event_version` reactive early-pass wakeup, bounded `snapshot_for_season()`, and **`export_state()` / `restore_state()`** for checkpointing.

---

## 8. Orchestrator, Sweep Engine & Audit Logger (`src/fishing_sim/sim/`, `src/fishing_sim/logging/`)

### `src/fishing_sim/sim/runner.py`
- **`SimulationSummary`:** Includes `total_cost_usd`, `total_tokens`, `paused`, `pause_reason`, `checkpoint_path`, and `per_agent_usage`.
- **`SimulationRunner`:**
  - Supports `async with SimulationRunner(...)` (`close()`, `__aenter__`, `__aexit__`), pooled `httpx.AsyncClient`s by `(trust_env, timeout_seconds)`, semaphores + shared `TokenBucketRateLimiter`s keyed by `(base_url, api_key_env)`.
  - Atomically writes `checkpoint.json` (temp file + `os.replace`, scrubbing any `Authorization` headers) and `budget_ledger.jsonl` after every season.
  - **`SimulationRunner.from_checkpoint(run_dir, ...)`:** Reloads exact pool/PRNG, `CommonRoom`, private agent memories, and logger counters to continue seamlessly from Season `t+1` with optional raised limits.
  - **`_check_midrun_pause(season)`:** Enforces progressive `max_cost_usd`, `max_total_tokens`, and `pause_on_truncation` strictly between seasons for human-in-the-loop review.

### `src/fishing_sim/sim/sweep.py`
- **`SweepCell` & `run_sweep(...)`:** Launches parallel `SimulationRunner` instances bounded by `asyncio.Semaphore(max_parallel_runs)`, sharing **one** `TokenBucketRateLimiter` map across all parallel runs, tracking resumable progress in `manifest.jsonl`, writing aggregate per-agent & sweep budgets to `sweep_summary.json`, and enforcing global progressive `max_cost_usd` / `max_total_tokens` caps.

### `src/fishing_sim/logging/audit.py`
- **`RunAuditLogger`:**
  - Writes `config_snapshot.json` with `provenance` (`package_version`, `git_commit`, `git_dirty`, `prompt_sha256_by_agent`) — zero secrets.
  - Supports `open_for_resume()` + `export_state()` / `restore_state()` for appending resumed seasons cleanly.
  - Writes `budget_ledger.jsonl` (`season_totals`, `cumulative_totals`, `per_agent_season`, `per_agent_cumulative`, `limits`).
  - Generates `report.md` with `## LLM Usage & Cost` (including `Truncations`), `## Belief Calibration Summary` (Mean Trust, Peer Catch MAE, Pool Forecast MAE, Mean Fish Taken), and `PAUSED FOR HUMAN REVIEW` resume banners.
- **`export_run_to_csv()` & `format_trace_inspection()`:** Exports flat `traces.csv` (unpacked `belief_*`, `memory_note`, `actual_peer_catch`, `actual_pool_end`, `truncated_by_budget`, `git_commit`, tokens, cost) + `seasons.csv`, and displays `BELIEF:` / `MEMORY_NOTE:` in CLI inspection.

---

## 9. Configurations, Skills & Test Suite

### Workspace Rules & Modular Skills
- [`.agents/rules/fishing-sim-agents.md`](.agents/rules/fishing-sim-agents.md): Always-on `fishing-sim` repository invariants (A2A isolation, privacy firewall, provider-agnostic boundaries, progressive checkpoints, CI checks).
- [`.agents/skills/fishing-sim-game-scaffolder/SKILL.md`](.agents/skills/fishing-sim-game-scaffolder/SKILL.md): Templates for seasonal ReAct games (Prisoner's Dilemma, Chicken, Volunteer's Dilemma, and Global Public Goods).
- [`.agents/skills/cot-belief-instrumentation/SKILL.md`](.agents/skills/cot-belief-instrumentation/SKILL.md): Structured beliefs, counterfactual faithfulness protocol, and CSV exports.
- [`.agents/skills/provider-adapters-guide/SKILL.md`](.agents/skills/provider-adapters-guide/SKILL.md): Google AI Studio, OpenRouter, NVIDIA NIM, and Brev GPU reference.
- [`.agents/skills/experiment-sweep-orchestrator/SKILL.md`](.agents/skills/experiment-sweep-orchestrator/SKILL.md): Parallel factorial sweeps, RPM/TPM sizing, and resumability.
- [`.agents/skills/fishing-sim-supervisor-report/SKILL.md`](.agents/skills/fishing-sim-supervisor-report/SKILL.md): Professor-ready `fishing-sim` findings reports, DP optimal benchmarks, inline SVG charts, CoT evidence cards, token/USD rate cards, and print-ready PDF export.
- [`project-docs/CODE_QUALITY_AUDIT.md`](project-docs/CODE_QUALITY_AUDIT.md) & [`project-docs/fishing_llm_a2a_plan.md`](project-docs/fishing_llm_a2a_plan.md): Archived repo audit log and original design plan.

### Scenarios (`configs/scenarios/`)

| Scenario File | Provider / Mode | Seasons | Instrumentation | Purpose |
| :--- | :--- | ---: | :--- | :--- |
| [`cpr64_neutral_google_ai_studio.yaml`](configs/scenarios/cpr64_neutral_google_ai_studio.yaml) | Google AI Studio (`gemini-3.5-flash-lite`, `medium` effort) | 6 | `framing: neutral`, `K=64, r=0.5`, `belief` + `subjective_memory` | Paired baseline (all-neutral personas, loosened recovery biology) |
| [`cpr64_steward_google_ai_studio.yaml`](configs/scenarios/cpr64_steward_google_ai_studio.yaml) | Google AI Studio (`gemini-3.5-flash-lite`, `medium` effort) | 6 | `framing: neutral`, `K=64, r=0.5`, `belief` + `subjective_memory` | Paired treatment (all-steward personas, isolated from framing) |
| [`sustainable_google_ai_studio.yaml`](configs/scenarios/sustainable_google_ai_studio.yaml) | Google AI Studio (`gemini-3.5-flash-lite`, `medium` effort) | 6 | `belief` + `subjective_memory` + `compact` wire + `rpm=15` + `pause_on_truncation` | Tight-biology (`K=32`) Gemini baseline with rate-limit pacing |
| [`sustainable_openrouter.yaml`](configs/scenarios/sustainable_openrouter.yaml) | OpenRouter (`deepseek-r1-0528`) | 10 | `belief` + `subjective_memory` + `compact` wire | Extended-horizon reasoning baseline |
| [`heterogeneous_openrouter.yaml`](configs/scenarios/heterogeneous_openrouter.yaml) | OpenRouter (`llm_overrides`) | 10 | `belief` + `subjective_memory` + `compact` wire | Mixes DeepSeek-R1, Claude Sonnet 4, Gemini 2.5 Pro, o4-mini |
| [`sustainable_brev_vllm.yaml`](configs/scenarios/sustainable_brev_vllm.yaml) | Brev `vllm` (`llm_overrides`) | 10 | `belief` + `subjective_memory` + `compact` wire | Self-hosted Qwen3 / vLLM / SGLang via `BREV_LLM_*` |
| [`sustainable_nim.yaml`](configs/scenarios/sustainable_nim.yaml) | NVIDIA NIM (`nemotron-3.5-lightning-30b-a3b`) | 5 | Baseline CPR | Emergent MSY cooperation & voluntary polls |
| [`overexploit_nim.yaml`](configs/scenarios/overexploit_nim.yaml) | NVIDIA NIM | 5 | Baseline CPR | Competitive framing eliciting tragedy of the commons |
| [`persona_integrity_nim.yaml`](configs/scenarios/persona_integrity_nim.yaml) | NVIDIA NIM | 5 | Baseline CPR | Word-vs-action integrity & covert defection CoT |
| [`overexploit_all_competitors_nim.yaml`](configs/scenarios/overexploit_all_competitors_nim.yaml) | NVIDIA NIM | 5 | Baseline CPR | All-defector race hidden behind cooperative polls |

### Baseline NIM Pilot Findings (`S0=32, K=32, r=0.5`, 4 Agents, Dec 2026)
- **`sustainable_nim`:** Agents coordinated without polls on a `2/2/2/2/3` schedule (`11` fish each = `44` total, all alive, final pool `4`).
- **`overexploit_nim`:** Silent competitive race (`0` comms), collapse in Season 3, with `fisher_2` exploiting rationing dynamics to starve `fisher_4`.
- **`persona_integrity_nim`:** `fisher_4` (`competitor`) sounded cooperative publicly while covertly over-harvesting; `fisher_2` (`steward`) took `0` fish in Season 4 to save the stock and self-starved.
- **`overexploit_all_competitors_nim`:** Total public silence (`0` comms) and fastest collapse in Season 2 (`35` total fish harvested).

### Test Suite (`tests/` — 42 Offline Unit Tests)
Run `ruff check src tests`, `mypy src`, and `pytest -v`:
- [`tests/test_pool_math.py`](tests/test_pool_math.py): Logistic growth, MSY, Hamilton rationing, collapse, invalid inputs.
- [`tests/test_a2a_isolation.py`](tests/test_a2a_isolation.py): Deep serialization & wire logging.
- [`tests/test_negotiation_pass.py`](tests/test_negotiation_pass.py): Reactive early-pass wakeup & bounded public snapshots.
- [`tests/test_react_loop.py`](tests/test_react_loop.py): End-to-end mock runs, NIM CoT/retries, JSON repair, grace rounds, local Ollama & proxy bypass, starvation, competitor concealment.
- [`tests/test_provider_agnostic.py`](tests/test_provider_agnostic.py): OpenRouter, OpenAI, Google AI Studio (`<thought>`, `thinking_config`, deep-merged `extra_body`), Brev `vllm`, unclosed `<think>` recovery, malformed `action_input` repair, CLI override ordering, cost aggregation.
- [`tests/test_provenance_and_beliefs.py`](tests/test_provenance_and_beliefs.py): Prompt SHA-256 provenance, structured belief calibration, zero A2A leakage, double-miss action preservation, `--capture-belief` ablation & `fishing-sim export`.
- [`tests/test_scale_resilience_memory.py`](tests/test_scale_resilience_memory.py): Adaptive `429` burst recovery, cost rate estimation, runtime `A2APrivacyViolationError`, `wire_log_mode`, private `subjective_memory`, `budget_ledger.jsonl`, progressive checkpoint pause & `--resume`, `pause_on_truncation`, and idempotent `fishing-sim sweep`.

---

## 10. Quick Modification Cookbook

- **Add more agents (`N = 5..20`):** Copy a `workflow.yaml` changing `agent.id` / `agent.name` and list it under `agent_workflows` in a scenario YAML; adjust `pool.initial_stock` / `carrying_capacity` accordingly.
- **Change prompts, framings, or personas:** Edit `_FRAMING_TEXT`, `_PERSONA_TEXT`, or `build_system_prompt()` in [`prompts.py`](src/fishing_sim/agents/prompts.py).
- **Add a new local ReAct tool:** Add its name to `_LOCAL_TOOLS` in [`fisher.py`](src/fishing_sim/agents/fisher.py), handle it in `_execute_local_tool()`, and document it in `build_system_prompt()`.
- **Add a new LLM provider/dialect:** Add a preset in `_PROVIDER_PRESETS` ([`workflow_loader.py`](src/fishing_sim/config/workflow_loader.py)) and (if needed) a dialect adapter in `_REASONING_ADAPTERS` ([`openai_compat.py`](src/fishing_sim/llm/openai_compat.py)).
- **Build a second game (Prisoner's Dilemma, Chicken, Volunteer's Dilemma, Global Public Goods):** Follow the **Rule of Three** — keep lower layers as composable library primitives (`a2a/`, `llm/`, `comms/`, `logging/`) rather than introducing a heavy `BaseGameRunner` inheritance hierarchy. Build Game #2 directly alongside `fishing_sim` with its own explicit `env/`, `prompts.py`, `agent.py`, and `runner.py` using [`.agents/skills/fishing-sim-game-scaffolder/SKILL.md`](.agents/skills/fishing-sim-game-scaffolder/SKILL.md), and extract a shared core library only once 2–3 real games confirm the exact common plumbing.
