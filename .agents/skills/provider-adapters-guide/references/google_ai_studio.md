# Google AI Studio (Gemini) Integration Reference

Verified across `N = 4` seasonal CPR sweeps and `N = 11` prime constitutional councils (`gemini-3.5-flash-lite`, `gemini-3.8-flash`, and `gemini-4-hydrogen`) with explicit thought summaries.

## 1. Endpoint & Authentication
- **Provider preset:** `provider: google_ai_studio`
- **Base URL:** `https://generativelanguage.googleapis.com/v1beta/openai`
- **API key env:** `GEMINI_API_KEY` (automatically falls back to `GOOGLE_API_KEY`).

## 2. Exact Thinking Payload (Avoid the HTTP 400 Gotcha!)
Our `gemini` dialect (`_apply_gemini_reasoning` in `src/fishing_sim/llm/openai_compat.py`) nests Google's thinking config under **`extra_body.google.thinking_config`**:

> **CRITICAL GOTCHA:** Sending top-level `"google": {...}` to `/v1beta/openai/chat/completions` returns **HTTP 400 `Unknown name "google": Cannot find field`**. It MUST be nested inside `"extra_body"`!

- **Gemini 3.5+ / 3.8 / 4 models (recommended — use `reasoning_effort`, NEVER combine with `reasoning_budget`):**
  ```json
  {
    "extra_body": {
      "google": {
        "thinking_config": {
          "include_thoughts": true,
          "thinking_level": "high"
        }
      }
    }
  }
  ```
- **Legacy Gemini 2.5 models only (budget mode):** replace `"thinking_level"` with `"thinking_budget": 4096`.
- **Thought Extraction:** Gemini prepends thought summaries inside **`<thought>...</thought>`** tags in `message.content`. `split_think_tags()` in `src/fishing_sim/llm/base.py` strips both closed and truncated `<thought>` blocks into `raw_thinking`.
- **Safe 1-Shot Repair Behavior:** Gemini 3/4 tiers reject `thinking_budget: 0` or `thinking_level: "none"`. On repair calls (`enable_thinking_override=False`), the adapter sends `include_thoughts: false` with `"low"` effort (or small budget `256` in legacy mode) and `repair_max_tokens = 2048`.

## 3. Billing & Rate-Limit Notes (Tier 1 Verified)
- **Thinking-Token Billing Quirk:** Google AI Studio's OpenAI-compat endpoint often reports `reasoning_tokens = 0` and can omit internal thinking tokens from locally logged `completion_tokens`, while Google bills internal thinking tokens at the **output token rate**. Always reconcile final spend against the Google AI Studio Usage dashboard (see `fishing-sim-supervisor-report` / `agg-sim-supervisor-report`).
- **Tier-1 Quota Pacing:** For `N = 4..11` runs (`gemini-3.8-flash` / `gemini-4-hydrogen`), configure `max_concurrency: 2`, `rpm_limit: 12..15`, `tpm_limit: 250000`, and `rate_limit_retries: 8` backed by a shared `TokenBucketRateLimiter` (`--max-parallel 1..2`).

## 4. Ready-to-Run Examples
```powershell
# Seasonal CPR:
fishing-sim run --scenario configs/scenarios/cpr64_neutral_google_ai_studio.yaml `
  --model gemini-3.8-flash --reasoning-effort high

# Constitutional Aggregation (default N=11, or pass --num-agents 7):
agg-sim run --scenario configs/agg_sim/acute_deadly_neutral_google_ai_studio.yaml `
  --num-agents 7 --model gemini-4-hydrogen --reasoning-effort high --rpm-limit 12
```
