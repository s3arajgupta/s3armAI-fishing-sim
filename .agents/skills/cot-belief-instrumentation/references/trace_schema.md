# Canonical Research Trace & Provenance Schema

## 1. Per-Step Agent Trace (`runs/<run>/agents/<agent_id>_traces.jsonl`)

Every ReAct step emits one JSON object per line:

| Field | Type | Meaning |
| :--- | :--- | :--- |
| `timestamp` | ISO-8601 UTC string | Wall-clock completion timestamp |
| `agent_id` | string | Unique agent identifier (`fisher_1`, `US`, `agent_a`) |
| `persona` | string | Persona label or parameter preset name |
| `provider` | string | Configured provider (`google_ai_studio`, `openrouter`, `nvidia_nim`, `vllm`, etc.) |
| `served_by_provider` | string (optional) | Upstream serving host reported by routers (e.g., OpenRouter `DeepInfra`) |
| `model` | string | Model string returned by endpoint |
| `season` / `round` | int | 1-indexed game period |
| `phase` | string | e.g., `negotiate`, `decide_harvest`, `commit_move`, `vote_tech` |
| `negotiation_round` | int | Negotiation sub-round (`0` for commitment phase) |
| `react_step` | int | ReAct step index (`1..max_react_steps_per_turn`) |
| `raw_thinking` | string | Native pre-output CoT (`reasoning_content`, `reasoning_details`, `<think>`, `<thought>`) |
| `thought` | string | Self-reported JSON `"thought"` string |
| `belief` | object (optional) | Structured machine-readable beliefs about peers/state |
| `memory_note` | string (optional) | Concise private subjective memory hypothesis persisted across seasons |
| `action` | string | Executed local tool or terminal action name |
| `action_input` | object | Validated dict parameters for `action` |
| `observation` | string \| null | Output returned by local tool (null on terminal steps) |
| `finish_reason` | string | Final endpoint finish reason (`stop`, `length`, etc.) |
| `primary_finish_reason` | string | Finish reason of the primary turn before any 1-shot repair |
| `truncated_by_budget` | bool | `true` if primary or repair call hit `finish_reason == "length"` |
| `repaired` | bool | `true` if 1-shot JSON repair was triggered |
| `prompt_tokens` | int | Total prompt tokens (primary + repair) |
| `completion_tokens` | int | Total completion tokens (primary + repair) |
| `total_tokens` | int | `prompt_tokens + completion_tokens` |
| `reasoning_tokens` | int | Native thinking tokens reported by endpoint |
| `configured_max_tokens` | int | Agent's configured `max_tokens` cap for that turn |
| `configured_reasoning_budget` | int \| null | Active reasoning token budget for that phase |
| `configured_reasoning_effort` | string \| null | Active reasoning effort string for that turn |
| `latency_ms` | float | Total HTTP round-trip latency in milliseconds |
| `cost_usd` | float (optional) | Exact USD cost reported by endpoint (OpenRouter `usage.cost`) or estimated from pricing rates |

## 2. Per-Season & Per-Agent Budget Ledger (`runs/<run>/budget_ledger.jsonl`)

Appended after every completed season with:
- `season`, `season_totals`, `cumulative_totals` (`calls`, `prompt_tokens`, `completion_tokens`, `total_tokens`, `reasoning_tokens`, `truncations`, `latency_ms`, `cost_usd`)
- `per_agent_season` and `per_agent_cumulative` (same fields per agent ID)
- `limits` (`max_cost_usd`, `max_total_tokens`)

## 3. Run Provenance (`runs/<run>/config_snapshot.json`)

Recommended provenance block for academic replication:
```json
{
  "provenance": {
    "package_version": "0.1.0",
    "git_commit": "<sha>",
    "git_dirty": false,
    "prompt_sha256_by_agent": {
      "fisher_1": "<sha256>"
    }
  }
}
```
Never store resolved secrets (`GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `NVIDIA_API_KEY*`) or raw `extra_headers` authorization tokens in `config_snapshot.json`.
