---
description: Core shared A2A isolation, provider-agnostic LLM, CoT integrity, and CI engineering invariants for all multi-agent games (fishing_sim and sibling simulations).
---

# Shared A2A Multi-Agent Engineering Rules (`.agents/rules/fishing-sim-agents.md`)

Follow these core invariants across `fishing_sim` and any sibling A2A multi-agent game (Constitutional Aggregation, Prisoner's Dilemma, Chicken, Volunteer's Dilemma, Global Public Goods). For Constitutional Aggregation & Learning-specific rules, also follow [agg-sim-agents.md](./agg-sim-agents.md).

## 1. Strict A2A Isolation & Zero Leakage
- **No shared mutable state between agents:** Every message between the orchestrator/environment and an agent MUST cross an A2A JSON-RPC boundary (`InProcessA2ATransport` or HTTP A2A) with a full `json.loads(json.dumps(...))` serialization round-trip.
- **No private CoT or private action leakage:** Never include an agent's `raw_thinking`, JSON `thought`, structured `belief`, `memory_note`, or hidden private actions (individual `fish_taken`, secret `defect`/`cooperate` choices before resolution) in public `CommonRoom` snapshots or another agent's A2A payload. Keep `InProcessA2ATransport(enforce_privacy_guard=True)` enabled so forbidden outbound keys fail fast with `A2APrivacyViolationError`.
- **Independent stateless LLM contexts:** Each agent builds its own `[system, user]` message list from its own private history and public snapshots. Never batch multiple agents into a single shared prompt or share KV context across agents.
- **Simultaneous rounds by default:** Simultaneous commitment phases MUST run concurrently via `asyncio.gather(...)`. Sequential negotiation/debate phases should rotate first-mover offsets across rounds/cycles to eliminate fixed turn-order anchoring.

## 2. Pure Deterministic Environments & Honest Local Tools
- **Zero LLM imports inside `env/` or `worlds/`:** Game physics and payoff engines must be pure deterministic math with explicit `seed` handling and `export_state()`/`restore_state()` for checkpointing.
- **Non-misleading local tool outputs:** Local calculation helpers (e.g., `simulate_pool`) MUST report strictly neutral, exact math (`net_change`, `new_pool`) and NEVER emit misleading qualitative labels (such as labeling a declining stock `"Healthy regeneration"`).
- **Bounded prompt context:** Never dump unbounded multi-round/multi-epoch transcripts into `STATE_JSON`. Use compact private per-round/per-epoch ledgers (`~15–40` tokens/period) and sliding windows on public comms so long horizons do not cause quadratic token blowup.

## 3. Provider-Agnostic LLM Engineering & Runtime Hygiene
- **No provider conditionals inside agents or game runners:** Agents interact only with the `LLMClient` protocol (`complete(...)`).
- **Centralize provider differences in two places only:**
  1. `_PROVIDER_PRESETS` in `workflow_loader.py` (endpoint defaults, key env vars, fallbacks, dialect, CLI choices).
  2. `_REASONING_ADAPTERS` in `openai_compat.py` (`nim`, `openrouter`, `openai`, `gemini`, `chat_template`, `none`).
- **Allow heterogeneous models per agent:** Every agent config must be able to bind a distinct provider, model, API key env var, and thinking budget/effort independently.
- **Shared RPM/TPM rate limiting & Windows TLS hygiene:** Share one `TokenBucketRateLimiter` per `(base_url, api_key_env)` across parallel agents/runs, keep dedicated HTTP `429` retry budgets (`rate_limit_retries`), and install `install_windows_proactor_disconnect_filter()` on Windows event loops so idle TLS close noise (`WinError 10054`) never pollutes sweep output.
- **Never commit or log secrets:** `config_snapshot.json` and traces may log `api_key_env` names (e.g., `GEMINI_API_KEY`), NEVER resolved secret values or raw `Authorization` headers.

## 4. Chain-of-Thought (CoT) Integrity & Progressive Governance
- **Separate native thinking from self-reported thought:** Log native model reasoning (`raw_thinking` from `reasoning_content`, `reasoning`, `reasoning_details`, `<think>`, or `<thought>`) separately from the agent's JSON `"thought"` key.
- **No behavioral refusal guardrails:** Never wrap research agents in refusal/safety layers that suppress strategic defection, bluffing, self-interest, or minority dissent.
- **Strict JSON validation with 1-shot repair:** Verify `isinstance(action_input, dict)` and required keys before executing. On malformed or truncated output, run 1-shot repair (`enable_thinking_override=False`) while preserving the primary turn's `raw_thinking`.
- **Never truncate reasoning mid-turn for budget control:** Always preserve full CoT traces per turn. Enforce progressive budgets (`--max-cost-usd`, `--max-total-tokens`, `--pause-on-truncation`) strictly at season/epoch/cell boundaries via atomic `checkpoint.json` + `--resume`.
- **Watch for hidden-CoT endpoints:** Direct OpenAI Chat Completions hide raw thinking; prefer transparent-thinking models (Google AI Studio Gemini with `include_thoughts=True`, OpenRouter DeepSeek-R1/Qwen3/Claude, NVIDIA NIM, or Brev vLLM) when auditing CoT.

## 5. Verification Standards & Skill Routing
- Every new game engine, agent action, provider dialect, or trace field MUST include deterministic offline tests (`MockReasoningLLMClient`, `httpx.MockTransport`) with zero network calls AND an automated **A2A privacy isolation test**.
- Verify changes with `ruff check src tests`, `mypy src`, and `pytest -v` before concluding work.
- See [`.agents/README.md`](../README.md) for the complete contributor routing map across all 7 modular skills.
