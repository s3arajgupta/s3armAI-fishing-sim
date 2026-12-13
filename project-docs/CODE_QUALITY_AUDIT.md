# Code Quality Audit & Multi-Game Refactoring Roadmap

Comprehensive code quality review of `s3armAI-sandbox-agents` (`cloud-endpoints` branch), separating **issues fixed in this pass** from **architectural improvements recommended before scaling into a multi-game / Global Public Goods research testbed**.

---

## 1. What Is Already Strong (Keep These Patterns)

1. **Zero-Shared-Memory A2A Barrier (`src/fishing_sim/a2a/transport.py`):** Round-tripping every request and response through `json.loads(json.dumps(...))` prevents accidental cross-agent state mutation and guarantees inspectable `a2a_wire.jsonl` boundaries.
2. **Stateless Context Bounding (`src/fishing_sim/agents/fisher.py`, `src/fishing_sim/comms/common_room.py`):** Compact per-season private ledgers (~15 tokens/season) and capped `CommonRoom` snapshots prevent quadratic `O(T^2)` token explosion across longer horizons.
3. **Pure Deterministic Physics (`src/fishing_sim/env/pool.py`):** Zero LLM imports inside `env/`, integer conservation under Hamilton largest-remainder rationing, and seeded tie-breaking.
4. **Declarative Provider Presets (`src/fishing_sim/config/workflow_loader.py`, `src/fishing_sim/llm/openai_compat.py`):** Single preset registry + dialect adapter map cleanly covers OpenRouter, NVIDIA NIM, Google AI Studio, OpenAI, Brev/vLLM, Ollama, and offline mock testing.
5. **Fast Deterministic Tests (`tests/`):** 33 zero-network tests run in ~3–5 seconds using `httpx.MockTransport` and `MockReasoningLLMClient`.

---

## 2. Real Issues Found & Fixed in This Pass

| Severity | Location | Issue Found | Fix Applied |
| :--- | :--- | :--- | :--- |
| **High (Runtime Crash)** | [`fisher.py`](../src/fishing_sim/agents/fisher.py) | `_is_actionable()` did not verify that `action_input` was a JSON object (`dict`), nor required fields for `post_message`/`create_poll`/`vote_poll`. When an LLM emitted a scalar/list (e.g., `"action_input": "Let's take 3"`), `dict(parsed.get("action_input") or {})` crashed the entire run with `ValueError` instead of triggering 1-shot repair. | Added `isinstance(..., dict)` and required-key checks in `_is_actionable()`, plus `_coerce_action_input()` defensive helper. |
| **High (CoT Data Loss)** | [`base.py`](../src/fishing_sim/llm/base.py) | `split_think_tags()` only matched closed `<think>...</think>` blocks. It missed Google AI Studio's `<thought>...</thought>` tags and dropped truncated unclosed `<think>`/`<thought>` blocks into `cleaned_content` when `finish_reason == "length"`. | Updated regexes to capture closed AND unclosed `<think>` and `<thought>` blocks into `raw_thinking` without duplicating content. |
| **Medium (Payload Bug)** | [`openai_compat.py`](../src/fishing_sim/llm/openai_compat.py) | `payload.update(self.config.extra_body)` shallow-overwrote nested dicts (breaking `extra_body: {"google": {...}}` alongside `google.thinking_config`). | Added recursive `_deep_merge_dict()`. |
| **Medium (Reliability)** | [`openai_compat.py`](../src/fishing_sim/llm/openai_compat.py) | Deterministic retry backoff had no jitter (causing thundering-herd 429 storms during `round_parallel`), `Retry-After` only accepted integers (`isdigit()`), and non-JSON HTTP 200 proxy errors raised raw `ValueError`. | Added ±20% backoff jitter, float `Retry-After` parsing, and retried non-JSON 200 responses as `LLMClientError`. |
| **Low (Resource Mgmt)** | [`runner.py`](../src/fishing_sim/sim/runner.py) | `SimulationRunner` only closed pooled `httpx.AsyncClient`s inside `run()` `finally:`; callers initializing without calling `run()` leaked pools. | Added `async def close()` and `async with SimulationRunner(...)` (`__aenter__`/`__aexit__`). |
| **Low (Hygiene)** | [`workflow_loader.py`](../src/fishing_sim/config/workflow_loader.py), [`test_provider_agnostic.py`](../tests/test_provider_agnostic.py) | Unused imports (`replace`, `load_agent_workflow`). | Removed unused imports. |
| **Feature Added** | [`workflow_loader.py`](../src/fishing_sim/config/workflow_loader.py), [`openai_compat.py`](../src/fishing_sim/llm/openai_compat.py), [`cli.py`](../src/fishing_sim/cli.py) | No native Google AI Studio (Gemini) preset or thinking dialect. | Added `google_ai_studio` preset (`GEMINI_API_KEY` / `GOOGLE_API_KEY`, `gemini` dialect using `google.thinking_config.include_thoughts`) and [`sustainable_google_ai_studio.yaml`](../configs/scenarios/sustainable_google_ai_studio.yaml). |

---

## 3. Recommended Refactoring Roadmap (Before Building Multiple Games)

These architectural upgrades were intentionally kept out of the non-breaking patch above so `fishing_sim` stays stable, while giving you a clean sequence for evolving into a multi-game / Global Public Goods lab:

### Priority 1 — Extract a Game-Agnostic Core (`agent_lab/` or `src/agent_core/`)
Right now, reusable infrastructure (`a2a/`, `llm/`, `comms/`, `logging/`) lives inside `fishing_sim`, while `runner.py`, `fisher.py`, and `audit.py` hardcode fishery concepts (`FishPool`, `fish_taken`, `min_survival_catch`, `SeasonResolution`).
- **Target abstraction:**
  - `GameEnvironment` Protocol (`initial_state()`, `public_observation(round_idx)`, `private_observation(agent_id, round_idx)`, `resolve_round(actions) -> RoundResolution`, `is_terminal() -> bool`).
  - `BaseReActAgent` parameterized by `PromptBuilder`, `ActionValidator`, `ToolRegistry` (dict of name -> local tool callable), and private `AgentMemory`—so `IsolatedFisherAgent`, `PrisonersDilemmaAgent`, `ChickenAgent`, `VolunteersDilemmaAgent`, and `GPGProvisionAgent` become thin ~60-line game plugins.
  - `GenericAuditLogger` writing game-agnostic `rounds.jsonl`, `traces.jsonl`, `a2a_wire.jsonl`, and letting each game supply a `render_report_section()` hook.

### Priority 2 — Paper-Grade Provenance & Structured Belief Instrumentation *(Implemented)*
Implemented across `audit.py`, `workflow_loader.py`, `prompts.py`, `fisher.py`, `runner.py`, `cli.py`, and `tests/test_provenance_and_beliefs.py`:
- **Provenance fields in `config_snapshot.json`:** Records `package_version`, `git_commit`, `git_dirty`, and SHA-256 hashes of rendered system prompts per agent (`prompt_sha256_by_agent`).
- **Toggleable structured `belief` JSON field (`capture_belief` / `--capture-belief` / `--no-capture-belief`):** Captures neutral private forecasts (`expected_total_peer_catch`, `projected_pool_after_season`, `peer_compliance_prob`), logs them strictly in per-agent traces (zero A2A wire leakage), and computes a `## Belief Calibration Summary` table in `report.md`.
- **Built-in CSV Export (`fishing-sim export <run_dir>`):** Exports `traces.csv` (including unpacked belief columns alongside realized `actual_peer_catch` and `actual_pool_end`) and `seasons.csv`.

### Priority 3 — Scale & Cost Governance for Multi-Run Sweeps (100–360+ Runs) *(Implemented)*
Implemented across `llm/rate_limit.py`, `llm/openai_compat.py`, `a2a/transport.py`, `agents/fisher.py`, `logging/audit.py`, `sim/runner.py`, `sim/sweep.py`, and `cli.py`:
- **Adaptive RPM/TPM Token-Bucket Rate Limiter + Shared 429 Cooldown:** Smooth cooperative pacing (`rpm_limit`, `tpm_limit`) plus shared cooldown across parallel agents/runs and dedicated `rate_limit_retries` (`8`) so transient `429` bursts recover cleanly without failing runs.
- **Private Subjective Memory (`subjective_memory`):** Each agent maintains a bounded, evolving `memory_note` and forecast-vs-outcome ledger across seasons (`your_recent_history`), strictly isolated inside private memory/traces.
- **Atomic Season Checkpointing + Human-in-the-Loop Pause & Resume (`--resume`):** Writes `checkpoint.json` and per-agent/per-season `budget_ledger.jsonl` after every season. Progressive `--max-cost-usd`, `--max-total-tokens`, or `--pause-on-truncation` pause cleanly between seasons (never truncating reasoning mid-turn!) so you can inspect traces and resume with raised limits.
- **First-Class `fishing-sim sweep` + Runtime A2A Privacy Firewall + `wire_log_mode`:** Parallel factorial sweeps with `manifest.jsonl`, `sweep_summary.json` (tracking per-agent & sweep budgets), `wire_log_mode` (`full | compact | off`), and runtime blocking of forbidden outbound keys (`raw_thinking`, `belief`, `memory_note`, `requested`, `actual`).

### Priority 4 — Repository & CI Hygiene *(Implemented)*
- **Ignore future run archives in `.gitignore`:** Re-enabled `runs/`, plus `.mypy_cache/`, `.ruff_cache/`, and `*.tmp` so large sweep logs and zip files never pollute code commits. *(If you want to untrack already-committed files under `runs/` while keeping them locally on disk, run `git rm --cached -r runs/`.)*
- **Lint, Type Checking & GitHub Actions CI:** Added `ruff`, `mypy`, and `types-PyYAML` to `[project.optional-dependencies] dev` in `pyproject.toml`, configured `[tool.ruff]` and `[tool.mypy]`, and added `.github/workflows/ci.yml` running `ruff check src tests`, `mypy src`, and `pytest -v` across Python 3.11 and 3.13.
