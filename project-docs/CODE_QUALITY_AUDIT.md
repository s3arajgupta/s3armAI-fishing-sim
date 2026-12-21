# Code Quality Audit & Architecture Evolution Log

Tracks concrete engineering issues found and fixed across `fishing_sim` and `agg_sim`, plus the completed multi-game refactor roadmap preparing portable skills and primitives for the next repository.

---

## 1. Core Architectural Strengths (Carry Forward Into the Next Repo)

1. **Decoupled Game-Agnostic Core (`src/a2a_core/`):** Extracted `a2a/` (`InProcessA2ATransport` + privacy firewall), `llm/` (`OpenAICompatLLMClient`, `TokenBucketRateLimiter`, `install_windows_proactor_disconnect_filter`), `llm_config.py` (`_PROVIDER_PRESETS`, `LLMConfig`), `audit.py` (JSONL/CSV/SHA-256/git provenance), and `cli.py` into `src/a2a_core/`. `src/agg_sim/` now has **zero imports from `fishing_sim`**, while `fishing_sim` keeps thin compatibility re-exports.
2. **Pure Deterministic Physics (`env/` & `worlds/`):** Zero LLM imports inside physics engines, exact seeded PRNG state serialization, and offline counterfactual evaluation.
3. **Declarative Provider Presets (`a2a_core/llm_config.py`, `a2a_core/llm/openai_compat.py`):** Single preset table + `_REASONING_ADAPTERS` cleanly covers Google AI Studio (Gemini), OpenRouter, NVIDIA NIM, OpenAI, Brev/vLLM, Ollama, and offline mocks; both CLIs derive `--provider` choices directly from `PROVIDER_CHOICES`.
4. **Multi-Value Sweeps & Self-Contained Reporting:** `agg-sim sweep` supports multi-value `--voting-rule` / `--weight-regime` subsets in one command, tracks `total_cells_in_manifest`, and feeds the standalone 4-rule/dynamic-`N` report generator (`generate_agg_supervisor_report.py`) and CSV exporter (`export_traces_csv.py`).
5. **Fast Deterministic Offline Tests (`tests/`):** **55 zero-network tests** (`43` `fishing_sim` + `12` `agg_sim`) run in ~20 seconds via mock clients and `httpx.MockTransport`.

---

## 2. Concrete Issues Found & Fixed Across Iterations

| Severity | Location | Issue Found | Fix Applied |
| :--- | :--- | :--- | :--- |
| **High (Runtime Crash)** | [`fisher.py`](../src/fishing_sim/agents/fisher.py) | `_is_actionable()` did not verify `isinstance(action_input, dict)` or required keys; scalar/list LLM output crashed runs with `ValueError`. | Added dict & required-key validation + `_coerce_action_input()` triggering safe 1-shot repair. |
| **High (API 400 Bug)** | [`openai_compat.py`](../src/fishing_sim/llm/openai_compat.py) | Sending top-level `"google"` payload to Google AI Studio's OpenAI-compat endpoint returned HTTP 400 `Unknown name "google"`. | Nested under `extra_body.google.thinking_config` (`thinking_level` for Gemini 3.5/3.8/4, `thinking_budget` for legacy 2.5, safe non-zero repair floor). |
| **High (CoT Data Loss)** | [`base.py`](../src/fishing_sim/llm/base.py) | `split_think_tags()` missed `<thought>` tags and dropped unclosed truncated blocks on `finish_reason == "length"`. | Updated regexes to extract closed AND unclosed `<think>` / `<thought>` blocks into `raw_thinking`. |
| **High (Experimental Bias)** | [`fisher.py`](../src/fishing_sim/agents/fisher.py) | `simulate_pool` labeled declining pools `"Healthy regeneration"` whenever `regrowth > 0`, misleading steward personas into over-harvesting. | Replaced with strictly neutral numeric fields (`net_change`, `new_pool`, collapse status). |
| **Medium (Payload / Retry)** | [`openai_compat.py`](../src/fishing_sim/llm/openai_compat.py) | Shallow `payload.update(extra_body)` clobbered nested keys; deterministic backoff lacked jitter; `Retry-After` ignored floats; non-JSON HTTP 200 raised raw `ValueError`. | Added `_deep_merge_dict()`, ±20% jitter, float `Retry-After`, non-JSON 200 retry, and shared `TokenBucketRateLimiter` with 429 cooldown. |
| **Medium (Windows Noise)** | [`openai_compat.py`](../src/fishing_sim/llm/openai_compat.py), [`runner.py`](../src/agg_sim/runner.py), [`sim/runner.py`](../src/fishing_sim/sim/runner.py) | Windows `ProactorEventLoop` emitted noisy `WinError 10054` tracebacks on idle TLS close during sweeps. | Added shared `install_windows_proactor_disconnect_filter()` silencing only `_ProactorBasePipeTransport._call_connection_lost`. |
| **Medium (CLI / Redundancy)** | [`agg_sim/cli.py`](../src/agg_sim/cli.py), [`agg_sim/audit.py`](../src/agg_sim/audit.py), [`agg_sim/sweep.py`](../src/agg_sim/sweep.py) | Stray `allow_parameter_disclosure` key inside `_collect_llm_override`, duplicated CLI/JSONL/CSV helpers, and omitted redaction/rule-score columns in `agg-sim export`. | Deduplicated shared helpers, fixed `_collect_llm_override`, added unpacked `belief_score_*` + `parameter_disclosure_redacted` to CSV exports, and made `export_traces_csv.py` 100% standalone. |
| **Feature (Opacity Guard)** | [`agg_sim/runner.py`](../src/agg_sim/runner.py), [`agg_sim/config.py`](../src/agg_sim/config.py) | Needed structural non-disclosure control to quantify welfare lost from hidden peer capability metadata. | Added `allow_parameter_disclosure` / `--hide-parameters` + `redact_private_parameters()` A2A channel firewall preserving benign numerals (`50%`, `75%`, `100%`, `N=11`, `5% to 45%` band). |
| **Design (Pre-Next-Repo Cleanup)** | [`a2a_core/`](../src/a2a_core/), [`agg_sim/`](../src/agg_sim/), [`.agents/`](../.agents/) | Dead decoys (`Rule E / summation`), unused `opt_out` & `equal` weights, hardcoded `N=11` rosters, single-value sweep filters, and `agg_sim -> fishing_sim` namespace coupling cluttered the upcoming fork. | Extracted `src/a2a_core/` (zero `fishing_sim` imports in `agg_sim`), trimmed to 4-rule `Rule A..D` + `{5%, 15%, 25%, 40%}` + `5%–45%` band, added dynamic `--num-agents N`, multi-value `--voting-rule`/`--weight-regime`, `total_cells_in_manifest`, data-driven report conclusions, and trimmed `.agents/` to 2 rules + 5 core/constitutional skills. |

---

## 3. Roadmap Status (Priorities 1–4 Complete; Ready for Next Repo)

- **Priority 1 — Library-Primitive Reuse (Rule of Three):** Validated by building `src/agg_sim/` cleanly atop `fishing_sim`'s `a2a/`, `llm/`, `logging/audit.py`, and `cli.py` primitives without a rigid `BaseGameRunner` inheritance hierarchy.
- **Priority 2 — Paper-Grade Provenance & Structured Beliefs:** Implemented across both `fishing_sim` and `agg_sim` (`config_snapshot.json` SHA-256 provenance, toggleable `belief` + `subjective_memory`, Belief Calibration / Persuasion telemetry, standalone CSV exporter).
- **Priority 3 — Scale, Rate Limiting & Progressive Checkpoints:** Implemented (`TokenBucketRateLimiter`, atomic `checkpoint.json` + `--resume`, `budget_ledger.jsonl`, `wire_log_mode`, idempotent `fishing-sim sweep` & `agg-sim sweep`, standalone supervisor PDF generators).
- **Priority 4 — Repository & CI Hygiene:** Implemented (`ruff`, `mypy`, `pytest` CI across Python 3.11/3.13, `runs/` ignored in `.gitignore`, contributor skill index in [`.agents/README.md`](../.agents/README.md)).
- **Next Repository Evolution:** See [NEXT_REPO_CONSTITUTIONAL_LEARNING_SPEC.md](./NEXT_REPO_CONSTITUTIONAL_LEARNING_SPEC.md) for the **Iterative Constitutional Learning (`episodic` & `windowed`)** architecture and 6 follow-up ablations.
