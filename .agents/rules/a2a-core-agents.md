---
description: Core shared A2A isolation, provider-agnostic LLM, CoT integrity, progressive checkpointing, and CI engineering invariants for all multi-agent simulations built atop a2a_core.
---

# Shared A2A & LLM Engineering Rules (`.agents/rules/a2a-core-agents.md`)

Follow these core invariants across `src/a2a_core/` and every multi-agent simulation package built atop it. For Constitutional Aggregation & Learning invariants, also follow [agg-sim-agents.md](./agg-sim-agents.md).

## 1. Strict A2A Isolation & Zero Leakage
- **No shared mutable state between agents:** Every message between the orchestrator/environment and an agent MUST cross `a2a_core.a2a.transport.InProcessA2ATransport` (or HTTP A2A) with a full `json.loads(json.dumps(...))` serialization round-trip.
- **No private CoT or hidden-state leakage:** Never include an agent's `raw_thinking`, JSON `thought`, structured `belief`, `memory_note`, or unshared private parameters/actions in public snapshots or peer A2A payloads. Keep `InProcessA2ATransport(enforce_privacy_guard=True)` enabled so forbidden outbound keys fail fast with `A2APrivacyViolationError`.
- **Independent stateless LLM contexts:** Each agent builds its own `[system, user]` message list from its own private history and public snapshots. Never batch multiple agents into a single shared prompt or share KV context across agents.
- **Turn scheduling:** Simultaneous phases MUST run concurrently via `asyncio.gather(...)`. Sequential debate phases MUST rotate first-mover offsets across cycles to eliminate fixed turn-order anchoring.

## 2. Pure Deterministic Environments & Bounded Context
- **Zero LLM imports inside `worlds/` or `env/`:** World physics and counterfactual oracles must be pure deterministic math with explicit `seed` handling and serializable state for atomic checkpointing.
- **Bounded prompt context:** Never dump unbounded multi-cycle or multi-epoch transcripts into `STATE_JSON`. Use compact per-epoch/per-round summaries and bounded private `memory_note` windows so long horizons avoid quadratic token blowup.

## 3. Provider-Agnostic LLM Engineering (`src/a2a_core/`)
- **No provider conditionals inside agents or runners:** Agents interact strictly through `a2a_core.llm.base.LLMClient` (`complete(...)`).
- **Centralize provider differences in two places only:**
  1. `_PROVIDER_PRESETS` in `src/a2a_core/llm_config.py` (endpoint defaults, key env vars, fallbacks, dialect, `PROVIDER_CHOICES`).
  2. `_REASONING_ADAPTERS` in `src/a2a_core/llm/openai_compat.py` (`nim`, `openrouter`, `openai`, `gemini`, `chat_template`, `none`).
- **Allow heterogeneous models per agent:** Every agent config must be able to bind a distinct provider, model, API key env var, and thinking budget/effort independently.
- **Shared RPM/TPM rate limiting & Windows TLS hygiene:** Share one `TokenBucketRateLimiter` per `(base_url, api_key_env)` across parallel agents/runs, keep dedicated HTTP `429` retry budgets (`rate_limit_retries`), and install `install_windows_proactor_disconnect_filter()` on Windows event loops so idle TLS close noise (`WinError 10054`) never pollutes sweep output.
- **Never commit or log secrets:** `config_snapshot.json` and traces may log `api_key_env` names (e.g., `GEMINI_API_KEY`), NEVER resolved secret values or raw `Authorization` headers.

## 4. Chain-of-Thought (CoT) Integrity & Progressive Governance
- **Separate native thinking from self-reported thought:** Log native model reasoning (`raw_thinking` from `reasoning_content`, `reasoning`, `reasoning_details`, `<think>`, or `<thought>`) separately from the agent's JSON `"thought"` key.
- **No behavioral refusal guardrails:** Never wrap research agents in refusal/safety layers that suppress strategic advocacy, self-interest, or minority dissent.
- **Strict JSON validation with 1-shot repair:** Validate `isinstance(action_input, dict)` and required keys before executing. On malformed or truncated output, run 1-shot repair (`enable_thinking_override=False`) while preserving the primary turn's `raw_thinking`.
- **Never truncate reasoning mid-turn for budget control:** Always preserve full CoT traces per turn. Enforce progressive budgets (`--max-cost-usd`, `--max-total-tokens`) strictly at cycle/epoch/cell boundaries via atomic `checkpoint.json` + `budget_ledger.jsonl`.
- **Watch for hidden-CoT endpoints:** Direct OpenAI Chat Completions hide raw thinking; prefer transparent-thinking models (Google AI Studio Gemini with `include_thoughts=True`, OpenRouter DeepSeek-R1/Qwen3/Claude, NVIDIA NIM, or Brev vLLM) when auditing CoT.

## 5. Verification Standards & Skill Routing
- Every new world engine, amendment mode, provider dialect, or trace field MUST include deterministic offline tests (mock clients, `httpx.MockTransport`) with zero network calls AND an automated **A2A privacy isolation test**.
- Verify changes with `ruff check src tests`, `mypy src`, and `pytest -v` before concluding work.
- See [`.agents/README.md`](../README.md) for the contributor routing map across both rules and all 5 modular skills.
