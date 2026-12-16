---
trigger: always_on
description: Core architectural invariants, A2A isolation rules, provider-agnostic LLM guidelines, and research-grade CoT testing standards for the seasonal interactive fishing-sim multi-agent game simulations.
---

# Fishing-Sim Agent Engineering Rules (`.agents/rules/fishing-sim-agents.md`)

Follow these invariants whenever modifying `fishing_sim` or scaffolding new A2A multi-agent games (Prisoner's Dilemma, Chicken, Volunteer's Dilemma, Common-Pool Resources, or Global Public Goods) in this workspace.

## 1. Strict A2A Isolation & Zero Leakage
- **No shared mutable state between agents:** Every message crossing between the orchestrator/environment and an agent MUST pass through the A2A JSON-RPC boundary (`InProcessA2ATransport` or HTTP A2A), performing a full `json.loads(json.dumps(...))` serialization round-trip.
- **No private CoT or private action leakage:** Never include an agent's `raw_thinking`, JSON `thought`, structured `belief`, `memory_note`, or hidden private actions (e.g., individual `fish_taken`, secret `defect`/`cooperate` choices before resolution) in public `CommonRoom` snapshots or another agent's A2A payload. Keep `InProcessA2ATransport(enforce_privacy_guard=True)` enabled so forbidden outbound keys fail fast with `A2APrivacyViolationError`.
- **Independent stateless LLM contexts:** Each agent builds its own `[system, user]` message list from its own private history and public snapshots. Never batch multiple agents into a single shared prompt or share KV context across agents.
- **Simultaneous rounds by default:** Simultaneous action phases (e.g., harvest, matrix-game move selection, contribution deposits) MUST run concurrently via `asyncio.gather(...)` so no agent observes another agent's simultaneous choice. Negotiation rounds should rotate first-mover offsets across rounds/seasons to eliminate fixed turn-order bias.

## 2. Environment Physics & Decoupling
- **Pure deterministic game engines:** Environment classes (under `env/`) MUST NOT import LLM clients, prompts, or transport layers. Game resolution must be pure deterministic math with explicit `seed` handling for tie-breaking or stochasticity.
- **Bounded prompt context:** Never dump unbounded multi-round transcripts into `STATE_JSON`. Use compact private per-round ledgers (~15 tokens/round) and sliding windows on public messages/polls so long horizons (`T >= 10`) do not cause quadratic token blowup or context rot.

## 3. Provider-Agnostic LLM Engineering
- **No hardcoded provider conditionals inside agents or game runners:** Agents and orchestrators interact only with the `LLMClient` protocol (`complete(...)`).
- **Centralize provider differences in two places only:**
  1. `_PROVIDER_PRESETS` in `src/fishing_sim/config/workflow_loader.py` (default `base_url`, `api_key_env`, fallbacks, default model, default `reasoning_dialect`).
  2. `_REASONING_ADAPTERS` in `src/fishing_sim/llm/openai_compat.py` (request payload shaping per dialect: `nim`, `openrouter`, `openai`, `gemini`, `chat_template`, `none`).
- **Allow heterogeneous models per agent:** Every agent workflow YAML must be able to bind a different provider, model, API key env var, and thinking budget independently.
- **Never commit or log secrets:** `config_snapshot.json` and traces may log `api_key_env` names (e.g., `GEMINI_API_KEY`, `OPENROUTER_API_KEY`), NEVER resolved secret values or raw `Authorization` headers.

## 4. Chain-of-Thought (CoT) Integrity & Experimental Validity
- **Separate native thinking from self-reported thought:** Always log native model reasoning (`raw_thinking` from `reasoning_content`, `reasoning`, `reasoning_details`, `<think>`, or `<thought>`) separately from the agent's JSON `"thought"` key.
- **Never wrap behavioral research agents in refusal/safety guardrails:** Guardrails that suppress strategic defection, bluffing, or self-interest contaminate game-theory experiments.
- **Validate action JSON strictly with 1-shot repair:** Always check that `action_input` is a `dict` with required keys before executing. On malformed or length-truncated output, invoke 1-shot repair (`enable_thinking_override=False`) while preserving the original turn's `raw_thinking` in the trace log, and fall back safely rather than crashing mid-run.
- **Never truncate reasoning mid-turn for budget control:** Always preserve full native CoT traces on every turn. Enforce progressive budgets (`--max-cost-usd`, `--max-total-tokens`, `--pause-on-truncation`) strictly at season boundaries via atomic `checkpoint.json` + `--resume` for human-in-the-loop review.
- **Watch for hidden-CoT models:** Direct OpenAI reasoning Chat Completions hide raw thinking text. When full native CoT inspection is required for a paper, prefer transparent-thinking models (Google AI Studio Gemini with `include_thoughts=True`, OpenRouter DeepSeek-R1/Qwen3/Claude, NVIDIA NIM Nemotron, or Brev vLLM open-weights).

## 5. Verification & Testing Standards
- Every new game engine, agent action, provider dialect, or trace field MUST include deterministic offline unit tests (using `MockReasoningLLMClient` and `httpx.MockTransport`) requiring zero network calls or live API keys.
- Every new game MUST include an automated **privacy isolation test** asserting that outbound `a2a_wire.jsonl` payloads for Agent A never contain `raw_thinking` or hidden private decisions of Agent B.
- Verify changes with `ruff check src tests`, `mypy src`, and `pytest -v` (matching `.github/workflows/ci.yml`) before concluding work.

## 6. Available Workspace Skills
Load these modular skills under `.agents/skills/` on demand:
- `fishing-sim-game-scaffolder` — Build new isolated seasonal A2A game-theory environments and ReAct agents (Prisoner's Dilemma, Chicken, Volunteer's Dilemma, Global Public Goods).
- `cot-belief-instrumentation` — Add research-grade structured `belief` fields, counterfactual faithfulness interventions, provenance metadata, and CSV trace exports.
- `provider-adapters-guide` — Configure or extend Google AI Studio (Gemini), OpenRouter, NVIDIA NIM, OpenAI, and NVIDIA Brev GPU (vLLM/SGLang) endpoints.
- `experiment-sweep-orchestrator` — Scale factorial experiment sweeps (`arms × seeds × models`) concurrently with rate limiting, resumability, and USD budget caps.
- `fishing-sim-supervisor-report` — Generate professor-ready Markdown, HTML, and print-ready PDF research briefings with DP optimal benchmarks, inline SVG trajectory/efficiency charts, curated CoT highlights, and token/USD rate breakdowns.
