---
name: fishing-sim-game-scaffolder
description: >-
  Guides scaffolding seasonal/iterated interactive A2A multi-agent game-theory
  environments, ReAct agents, deterministic payoff engines, and offline mock
  test suites (Fishery CPR, Prisoner's Dilemma, Chicken, Volunteer's Dilemma,
  Global Public Goods provision). Use when building round-by-round action games;
  for Veil-of-Ignorance constitutional governance or iterative rule-switching,
  use agg-sim-constitutional-lab instead.
---

# Seasonal A2A Multi-Agent Game Scaffolder (`fishing-sim` Track)

Use this runbook to scaffold round-by-round interactive games where agents negotiate and commit operational actions every period. *(For Veil-of-Ignorance constitutional debates and Iterative Constitutional Learning, use [agg-sim-constitutional-lab](../agg-sim-constitutional-lab/SKILL.md).)*

## Reference Game Blueprints

- [Iterated / One-Shot Prisoner's Dilemma](./references/prisoners_dilemma.md)
- [Chicken / Hawk-Dove Brinkmanship Game](./references/chicken_game.md)
- [N-Player Volunteer's Dilemma](./references/volunteers_dilemma.md)
- [Global Public Goods Provision Engine](./references/global_public_goods.md)

## Step-by-Step Scaffolding Procedure

### 1. Define Pure Deterministic Environment Physics (`env/<game>.py`)
Create an immutable config dataclass, round-resolution dataclass, and pure engine class with **zero LLM or transport imports**:
- Validate all action inputs strictly (type checks, numeric bounds, reject `bool` where `int` is expected).
- Implement `resolve_round(actions) -> RoundResolution` using seeded `random.Random(seed)` for tie-breaking/stochasticity.
- Separate public state from private per-agent outcomes (`record_round_outcome`).
- Implement `export_state()` / `restore_state()` (including exact `random.Random` state tuple) for lossless atomic `checkpoint.json` resume.

### 2. Design Strict JSON Output, Honest Local Tools & Private Memory (`agents/`)
- Emit strict JSON with toggleable `belief` (`capture_belief`) and `memory_note` (`subjective_memory`) fields:
  ```json
  {
    "thought": "Private step-by-step reasoning (never shared with peers)",
    "belief": {"optional_structured_prediction": "..."},
    "memory_note": "Optional concise private hypothesis carried across rounds",
    "action": "<action_name>",
    "action_input": {}
  }
  ```
- Provide a deterministic local calculation tool (e.g., `simulate_pool`, `simulate_payoff`, `simulate_provision`) that returns **strictly neutral arithmetic**—never emit misleading qualitative labels (e.g., labeling negative net stock change `"Healthy regeneration"`).
- Cap ReAct steps (`max_react_steps_per_turn = 5`), verify `isinstance(action_input, dict)` + required keys in `_is_actionable()`, wire 1-shot repair (`enable_thinking_override=False`) preserving `raw_thinking`, and keep private history compact (`~15–40` tokens/round).

### 3. Wire A2A Isolation, Shared LLM Layer & Progressive Governance
- Reuse `InProcessA2ATransport(enforce_privacy_guard=True, wire_log_mode=...)`, `CommonRoom`, `LLMConfig`, `OpenAICompatLLMClient`, `TokenBucketRateLimiter`, and `install_windows_proactor_disconnect_filter()` directly—never duplicate HTTP adapters per game.
- Dispatch simultaneous commitment turns via `asyncio.gather(...)` and enforce progressive `--max-cost-usd`, `--max-total-tokens`, and `--pause-on-truncation` strictly between rounds via atomic `checkpoint.json` + `budget_ledger.jsonl`.

### 4. Offline Mock Client & Mandatory Verification Tests
Implement a deterministic mock `LLMClient` for `--mock` dry runs, and add offline unit tests verifying:
1. Exact payoff math, boundary clamping, and invalid-input rejection.
2. Zero A2A privacy leakage (`a2a_wire.jsonl` never contains `raw_thinking`, `thought`, `belief`, `memory_note`, or hidden peer moves).
3. Malformed `action_input` and `finish_reason="length"` 1-shot repair preserving `raw_thinking`.
4. Exact checkpoint pause/resume continuity (`export_state` / `restore_state`) and end-to-end `--mock` CLI smoke test.
5. `ruff check src tests`, `mypy src`, and `pytest -v` all pass offline.
