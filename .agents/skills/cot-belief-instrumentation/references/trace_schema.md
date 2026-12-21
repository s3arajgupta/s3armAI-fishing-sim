# Canonical Research Trace, Belief & Provenance Schema

## 1. Common Per-Step Trace Fields (`runs/<run>/agents/<agent_id>_traces.jsonl`)

Every LLM turn emits one JSON object per line sharing these core fields across `fishing-sim`, `agg-sim`, and next-repo iterative Constitutional Learning runs:

| Field | Type | Meaning |
| :--- | :--- | :--- |
| `timestamp` | ISO-8601 UTC string | Wall-clock completion timestamp |
| `agent_id` | string | Unique agent identifier (`fisher_1`, `participant_11`, `agent_aggressive_1`) |
| `persona` / `profile` | string | Persona label or frozen capability tier (`neutral`, `steward`, `tier_4`, `aggressive`) |
| `provider` | string | Configured provider (`google_ai_studio`, `openrouter`, `nvidia_nim`, `vllm`, etc.) |
| `served_by_provider` | string (optional) | Upstream serving host reported by routers (e.g., OpenRouter `DeepInfra`) |
| `model` | string | Model string returned by endpoint |
| `phase` | string | e.g., `negotiate`, `decide_harvest` (`fishing-sim`); `roll_call`, `debate` (`agg-sim`) |
| `raw_thinking` | string | Native pre-output CoT (`reasoning_content`, `reasoning_details`, `<think>`, `<thought>`) |
| `thought` | string | Self-reported JSON `"thought"` string |
| `belief` | object (optional) | Structured machine-readable beliefs (domain-specific schema below) |
| `memory_note` | string (optional) | Concise private evolving hypothesis persisted across seasons/cycles/epochs |
| `action` / `action_input` | string / object | Executed tool or terminal action + validated dict parameters |
| `finish_reason` / `primary_finish_reason` | string | Endpoint finish reason before/after 1-shot repair |
| `truncated_by_budget` / `repaired` | bool | Whether `finish_reason == "length"` or 1-shot repair triggered |
| `prompt_tokens`, `completion_tokens`, `total_tokens`, `reasoning_tokens` | int | API-reported token usage |
| `configured_max_tokens`, `configured_reasoning_budget`, `configured_reasoning_effort` | int \| str \| null | Active turn budget/effort configuration |
| `latency_ms` / `cost_usd` | float (optional) | HTTP round-trip latency and USD cost when available |

---

## 2. Mode-Specific Trace & Belief Schemas

### A. Seasonal Interactive Games (`fishing-sim`)
- **Period keys:** `season` (int), `negotiation_round` (int), `react_step` (int), `observation` (local tool output or null).
- **`belief` schema:** `{"expected_total_peer_catch": int, "projected_pool_after_season": int, "peer_compliance_prob": float [0..1]}`.
- **CSV export (`traces.csv`, `seasons.csv`):** Joins unpacked `belief_*` against realized `actual_peer_catch` and `actual_pool_end`.

### B. Constitutional Aggregation & Iterative Learning (`agg-sim`)
- **Period keys:** `epoch` (int, default `1` in `static` mode; `1..E` in `episodic`/`windowed` learning), `cycle` (int), `turn_index` (int).
- **`belief` schema:**
  ```json
  {
    "preferred_rule": "weighted_sum",
    "confidence": 0.85,
    "rule_scores": {"weakest_link": 0.10, "average": 0.60, "weighted_sum": 0.88, "best_shot": 0.45, "summation": 0.02},
    "peer_trust": {"participant_01": 0.90},
    "opt_out_inclination": 0.02
  }
  ```
- **Public discourse log (`phase2_discourse.jsonl`):** Records `epoch`, `cycle`, `turn_index`, `agent_id`, `action`, `proposed_rule`, `proposed_rule_label`, `message`, `reason`, and `parameter_disclosure_redacted` (bool).
- **CSV export (`traces.csv`, `discourse.csv`, `oracle_worlds.csv`):** Unpacks `belief_score_*`, `belief_peer_trust_mean`, `allow_parameter_disclosure`, `amendment_mode`, `epoch`, and `parameter_disclosure_redacted`.

---

## 3. Budget Ledger & Run Provenance

- **`budget_ledger.jsonl`:** Appended at every season / phase / epoch boundary with `cumulative_totals`, `per_agent_cumulative` (`calls`, tokens, `truncations`, `latency_ms`, `cost_usd`), and active progressive `limits`.
- **`config_snapshot.json` -> `provenance`:** Always records `package_version`, `git_commit`, `git_dirty`, and `prompt_sha256_by_agent`. Never persist resolved API keys or `Authorization` headers.
