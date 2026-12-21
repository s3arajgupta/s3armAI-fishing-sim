# `fishing-sim` Low-Level Codebase & Architecture Guide

A file-by-file technical reference for `src/fishing_sim/` (the seasonal interactive Tragedy of the Commons CPR simulation and shared A2A/LLM infrastructure reused by `src/agg_sim/`).

*(For the Constitutional Aggregation Lab built atop these shared primitives, see [../agg_sim/CODEBASE_GUIDE.md](../agg_sim/CODEBASE_GUIDE.md).)*

---

## 1. High-Level Architecture & Execution Flow

Each simulation executes a single-threaded cooperative `asyncio` event loop driven by [`SimulationRunner`](sim/runner.py) (or parallelized across seeds/scenarios by [`run_sweep`](sim/sweep.py)), keeping **environment physics**, **public negotiation**, **isolated agent state**, **audit/checkpointing**, and **provider-agnostic LLM transport** cleanly decoupled:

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

### Lifecycle of One Simulation Run (`sim/runner.py`)
1. `cli.py` loads `.env`, installs the Windows Proactor disconnect filter on `win32`, and loads either a fresh scenario (`load_scenario()`) or an existing `checkpoint.json` (`SimulationRunner.from_checkpoint()`).
2. For each season `start_season..T`:
   - Stop early if `alive_ids` is empty or `pool.collapsed and terminate_on_collapse`.
   - **Negotiation phase:** Up to `max_negotiation_rounds` (plus optional `poll_grace_round`). Agents emit `post_message`, `create_poll`, `vote_poll`, or `pass`. Stops early once `CommonRoom.is_quiescent()` is `True`.
   - **Harvest phase:** All living agents concurrently receive a sealed `decide_harvest` task, run their private ReAct loop (with honest `simulate_pool` and `inspect_memory` tools), and return `commit_harvest` (`fish_taken`) while logging private `raw_thinking`, `thought`, `belief`, and `memory_note`.
   - **Physics resolution:** `FishPool.resolve_season(requests)` clamps demands, applies Hamilton largest-remainder rationing on over-demand, and computes integer logistic regrowth.
   - **Starvation, Outcomes, Budget Ledger & Checkpoint:** Agents catching `< min_survival_catch` starve; active agents receive `record_season_outcome` via A2A to update private `_history`; `budget_ledger.jsonl` records per-agent/per-season spend; and `checkpoint.json` is written atomically.
   - **Between-Season Progressive Governance:** Checks `max_cost_usd`, `max_total_tokens`, and `pause_on_truncation` strictly between seasons (never clipping CoT mid-turn).
3. `runner.close()` closes owned HTTP pools and `RunAuditLogger.write_report()` writes `report.md`.

---

## 2. Entrypoint, Packaging & Shared Infrastructure

- **[`pyproject.toml`](../../pyproject.toml):** Python `>=3.11`, runtime deps (`httpx`, `pyyaml`), dev deps (`pytest`, `ruff`, `mypy`, `types-PyYAML`), CLI entrypoints `fishing-sim = "fishing_sim.cli:main"` and `agg-sim = "agg_sim.cli:main"`.
- **[`cli.py`](cli.py):** Exposes `run` (including `--resume`, `--pool`, `--carrying-capacity`), `sweep` (same pool/capacity/LLM/budget flags), `inspect`, and `export`. Also exports `add_shared_llm_args` and `collect_llm_override` reused by `agg_sim.cli`.
- **[`config/workflow_loader.py`](config/workflow_loader.py):** Single source of truth for `_PROVIDER_PRESETS`, `PROVIDER_CHOICES`, `REASONING_EFFORT_CHOICES`, `WIRE_LOG_MODE_CHOICES`, `LLMConfig`, `ScenarioConfig`, and override merging.
- **[`a2a/models.py`](a2a/models.py) & [`a2a/transport.py`](a2a/transport.py):** JSON-RPC 2.0 `tasks/send` dataclasses + `InProcessA2ATransport` performing deep `json.loads(json.dumps(...))` round-trips, enforcing `A2APrivacyViolationError` (`FORBIDDEN_OUTBOUND_KEYS`), and supporting `wire_log_mode` (`full | compact | off`).
- **[`llm/base.py`](llm/base.py), [`llm/rate_limit.py`](llm/rate_limit.py), [`llm/openai_compat.py`](llm/openai_compat.py):**
  - Dual thinking extraction (`reasoning_content`, `reasoning`, `reasoning_details`, closed and truncated `<think>` / `<thought>`).
  - Adaptive `TokenBucketRateLimiter` with shared HTTP `429` cooldown and `rate_limit_retries=8`.
  - `_REASONING_ADAPTERS` (`nim`, `chat_template`, `openrouter`, `openai`, `gemini` using `extra_body.google.thinking_config`), recursive `_deep_merge_dict`, local proxy bypass (`_is_local_url`), and `install_windows_proactor_disconnect_filter` (shared with `agg_sim.runner`).
- **[`logging/audit.py`](logging/audit.py):** `RunAuditLogger` (`config_snapshot.json` with SHA-256 prompt & git provenance, `budget_ledger.jsonl`, `report.md` with Belief Calibration Summary), `export_run_to_csv`, `format_trace_inspection`, plus shared `append_jsonl`, `read_jsonl`, `write_csv_rows`, `sha256_text`, and `_empty_usage` reused across `agg_sim`.

---

## 3. Fishery Physics, Local Tools & Agent Memory

- **[`env/pool.py`](env/pool.py):** Pure deterministic integer fish pool (`PoolConfig`, `SeasonResolution`, `FishPool`, zero LLM imports) with `export_state()` / `restore_state()` (including exact `random.Random` PRNG state):
  $$R_t = S_t - \sum_i a_{i,t}, \qquad \Delta S_t = \operatorname{round}\!\left(r \cdot R_t \cdot \left(1 - \frac{R_t}{K}\right)\right), \qquad S_{t+1} = \min(K,\; R_t + \Delta S_t)$$
- **[`agents/fisher.py`](agents/fisher.py) & [`agents/prompts.py`](agents/prompts.py):**
  - Built-in framings (`neutral`, `sustainable`, `competitive`, `integrity`) and personas (`neutral`, `steward`, `pragmatist`, `competitor`).
  - Honest local `simulate_pool` tool returning strictly neutral math (`net_change`, `new_pool`, collapse status—fixed to never label shrinking pools `"Healthy regeneration"`).
  - Bounded private `subjective_memory` (`_SUBJECTIVE_MEMORY_WINDOW = 8`), strict `action_input` dict/key validation, and 1-shot repair preserving primary `raw_thinking`.
- **[`comms/common_room.py`](comms/common_room.py):** Public messages, attributed non-binding polls, monotonic `event_version` reactive early-pass wakeup, and checkpoint export/restore.

---

## 4. Scenarios (`configs/scenarios/`) & Key Empirical Findings

| Scenario File | Provider / Mode | Seasons | Purpose |
| :--- | :--- | ---: | :--- |
| [`cpr64_neutral_google_ai_studio.yaml`](../../configs/scenarios/cpr64_neutral_google_ai_studio.yaml) | Google AI Studio (`gemini-3.5-flash-lite`, `medium`) | 6 | Paired neutral-framing baseline (`K=64, r=0.5`, all-neutral) |
| [`cpr64_steward_google_ai_studio.yaml`](../../configs/scenarios/cpr64_steward_google_ai_studio.yaml) | Google AI Studio (`gemini-3.5-flash-lite`, `medium`) | 6 | Paired neutral-framing treatment (`K=64, r=0.5`, all-steward) |
| [`sustainable_google_ai_studio.yaml`](../../configs/scenarios/sustainable_google_ai_studio.yaml) | Google AI Studio (`gemini-3.5-flash-lite`, `medium`) | 6 | Tight-biology (`K=32`) all-neutral Gemini baseline |
| [`sustainable_google_ai_studio_steward.yaml`](../../configs/scenarios/sustainable_google_ai_studio_steward.yaml) | Google AI Studio (`gemini-3.5-flash-lite`, `medium`) | 6 | Tight-biology (`K=32`) all-steward comparison |
| [`sustainable_openrouter.yaml`](../../configs/scenarios/sustainable_openrouter.yaml) | OpenRouter (`deepseek-r1-0528`) | 10 | Extended-horizon single-model baseline |
| [`heterogeneous_openrouter.yaml`](../../configs/scenarios/heterogeneous_openrouter.yaml) | OpenRouter (`llm_overrides`) | 10 | Heterogeneous DeepSeek-R1 + Claude Sonnet 4 + Gemini + o4-mini |
| [`sustainable_brev_vllm.yaml`](../../configs/scenarios/sustainable_brev_vllm.yaml) | Brev `vllm` | 10 | Self-hosted Qwen3 / vLLM / SGLang via `BREV_LLM_*` |
| `*_nim.yaml` (4 files) | NVIDIA NIM (`nemotron-3.5-lightning-30b-a3b`) | 5 | Baseline CPR pilots (`sustainable`, `overexploit`, `persona_integrity`, `all_competitors`) |

**Key Live Sweep Findings (`K=128, T=10`, Gemini 3.8 Flash vs. 3.5 Flash-Lite):**
- On `K=128, T=10` (`MSY = +16/season` at `R* = 64`), `gemini-3.8-flash` achieved near-exact dynamic-programming optimality under `neutral` personas (including spontaneous terminal-season rationing defection) while `steward` personas explicitly resisted endgame defection to preserve a living stock (`pool_end = 64+`). Full PDF briefings can be regenerated anytime via [fishing-sim-supervisor-report](../../.agents/skills/fishing-sim-supervisor-report/SKILL.md).

---

## 5. Offline Test Suite (`tests/` — 55 Total Repo Tests, 43 `fishing_sim` + 12 `agg_sim`)

Run `ruff check src tests`, `mypy src`, and `pytest -v`:
- [`tests/test_pool_math.py`](../../tests/test_pool_math.py), [`tests/test_a2a_isolation.py`](../../tests/test_a2a_isolation.py), [`tests/test_negotiation_pass.py`](../../tests/test_negotiation_pass.py), [`tests/test_react_loop.py`](../../tests/test_react_loop.py), [`tests/test_provider_agnostic.py`](../../tests/test_provider_agnostic.py), [`tests/test_provenance_and_beliefs.py`](../../tests/test_provenance_and_beliefs.py), [`tests/test_scale_resilience_memory.py`](../../tests/test_scale_resilience_memory.py), and [`tests/test_agg_sim.py`](../../tests/test_agg_sim.py).

## 6. Rules, Skills & Modification Guide

- See [`.agents/README.md`](../../.agents/README.md) for the contributor routing index across all 2 rules and 7 modular skills.
- Follow the **Rule of Three**: `agg_sim` proved out clean primitive reuse (`a2a/`, `llm/`, `logging/audit.py`, `cli.py`) without rigid `BaseGameRunner` inheritance—keep that exact library-primitive pattern when scaffolding the next repository.
