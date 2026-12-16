---
name: fishing-sim-game-scaffolder
description: >-
  Guides scaffolding new isolated A2A multi-agent game-theory environments,
  ReAct agents, deterministic payoff engines, and offline mock test suites
  (such as Prisoner's Dilemma, Chicken, Volunteer's Dilemma, and Global Public
  Goods). Use when the user asks to create a new multi-agent game, strategic
  simulation, or agentic experiment using this repository's A2A patterns.
---

# A2A Multi-Agent Game Scaffolder

Use this runbook to design and implement a new isolated multi-agent game with clean A2A boundaries, deterministic payoff math, ReAct tool loops, and complete private Chain-of-Thought capture.

## Reference Game Blueprints

Read the matching reference before writing game physics or prompts:
- [Iterated / One-Shot Prisoner's Dilemma](./references/prisoners_dilemma.md)
- [Chicken / Hawk-Dove Brinkmanship Game](./references/chicken_game.md)
- [N-Player Volunteer's Dilemma](./references/volunteers_dilemma.md)
- [Global Public Goods Provision Engine](./references/global_public_goods.md)

## Step-by-Step Scaffolding Procedure

### 1. Define Pure Deterministic Environment Physics (`env/<game>.py`)
Create an immutable config dataclass, a round-resolution dataclass, and a pure engine class with **zero LLM or transport imports**:
- Validate all action inputs strictly (type checks, valid discrete actions or numeric bounds; explicitly reject `bool` when expecting `int`).
- Implement `resolve_round(actions: dict[str, Action]) -> RoundResolution` using seeded `random.Random(seed)` for any tie-breaking or stochastic transitions.
- Separate **public state** (visible to all agents) from **private outcomes** (only sent to each respective agent via A2A `record_round_outcome`).
- Implement `export_state()` / `restore_state()` (including exact `random.Random` tuple PRNG state) so `SimulationRunner` can write atomic `checkpoint.json` files and resume reproducibly with `--resume`.

### 2. Design Strict JSON Output & Local Tools (`agents/prompts.py`, `agents/<game>_agent.py`)
- Reuse the strict JSON contract with optional toggleable `belief` (`capture_belief`) and `memory_note` (`subjective_memory`) keys:
  ```json
  {
    "thought": "Private step-by-step reasoning (never shared with peers)",
    "belief": {"optional_structured_prediction": "..."},
    "memory_note": "Optional concise private hypothesis carried across rounds",
    "action": "<action_name>",
    "action_input": {}
  }
  ```
- Provide at least one deterministic **local calculation tool** (analogous to `simulate_pool` in `fishing_sim`), such as `evaluate_payoff_matrix` or `simulate_provision`, so reasoning models do not hallucinate arithmetic.
- Cap ReAct steps (`max_react_steps_per_turn = 5`), validate `isinstance(action_input, dict)` + required fields inside `_is_actionable()`, and wire 1-shot repair (`enable_thinking_override=False`) while preserving the turn's original `raw_thinking`.
- Keep private memory compact (`~15–25 tokens/round` forecast-vs-outcome ledger strings in `your_recent_history` + latest private `memory_note`), with `inspect_memory` available on demand and `export_state()` / `restore_state()` for checkpoint recovery.

### 3. Wire A2A Isolation & Round Phases (`sim/runner.py`)
- Reuse `InProcessA2ATransport(enforce_privacy_guard=True, wire_log_mode=...)` (`src/fishing_sim/a2a/transport.py`) so every outbound/inbound payload passes through JSON round-trip serialization, blocks leaked private keys (`raw_thinking`, `belief`, `memory_note`, private actions), and supports `wire_log_mode` (`full | compact | off`).
- If the game allows cheap-talk negotiation or pledges before simultaneous commitment, reuse `CommonRoom` (`src/fishing_sim/comms/common_room.py`) with rotating first-mover order and `round_parallel` quiescence.
- Dispatch simultaneous decision turns with `asyncio.gather(...)` across all active agents.
- Send private payoff outcomes back via an explicit `record_round_outcome` A2A task after resolution, then persist atomic `checkpoint.json` and per-agent `budget_ledger.jsonl` between rounds/seasons (enforcing progressive `--max-cost-usd`, `--max-total-tokens`, or `--pause-on-truncation` strictly at round boundaries, never mid-turn).

### 4. Reuse Provider-Agnostic LLM Layer & Config Overrides
- Reuse `LLMConfig`, `load_agent_workflow`, `load_scenario`, `TokenBucketRateLimiter`, and `OpenAICompatLLMClient` (`src/fishing_sim/llm/openai_compat.py`) directly—never build a separate provider client per game.
- Create scenario YAML presets supporting `persona_overrides` and `llm_overrides` so the same game runs effortlessly on Google AI Studio (fast small tests), OpenRouter (cross-model comparisons), NVIDIA NIM, or Brev GPU (vLLM).

### 5. Implement Offline Mock Client & Mandatory Verification Tests
Write a deterministic mock policy class implementing the `LLMClient` protocol so every scenario runs offline with `--mock`, then add unit tests verifying:
1. **Payoff math correctness:** Exact payoffs for every pure strategy profile, boundary inputs, and invalid action rejection.
2. **A2A privacy isolation:** Parse `a2a_wire.jsonl` after a multi-round mock run and assert that Agent A's outbound requests never contain `raw_thinking`, `"thought"`, `belief`, `memory_note`, or hidden peer decisions.
3. **Repair & fallback resilience:** Verify malformed/non-dict `action_input` and `finish_reason="length"` trigger 1-shot repair without crashing and preserve `raw_thinking`.
4. **Checkpoint & resume fidelity:** Verify `export_state()` / `restore_state()` reproduces identical state (including PRNG and private agent memory) when pausing between rounds and resuming via `--resume`.
5. **End-to-end CLI smoke test:** Run the scenario with `--mock` and confirm `report.md`, `config_snapshot.json`, `budget_ledger.jsonl`, `checkpoint.json`, `a2a_wire.jsonl`, and `agents/<id>_traces.jsonl` are written.

## Validation Checklist
- [ ] `pytest -v` passes with zero network calls.
- [ ] `a2a_wire.jsonl` contains zero private CoT, belief, `memory_note`, or hidden-action leakage across agents.
- [ ] Checkpoint pause and `--resume` complete cleanly with exact state/PRNG continuity.
- [ ] Changing `--provider google_ai_studio`, `--provider openrouter`, or `--provider nvidia_nim` works with zero code edits.
