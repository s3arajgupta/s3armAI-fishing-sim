# Google AI Studio (Gemini) Integration Reference

Ideal for fast, low-cost prototyping and small-to-medium game-theory runs (`N = 2..6` agents) while preserving explicit thought summaries.

## 1. Endpoint & Authentication
- **Provider preset:** `provider: google_ai_studio`
- **Base URL:** `https://generativelanguage.googleapis.com/v1beta/openai`
- **API key env:** `GEMINI_API_KEY` (automatically falls back to `GOOGLE_API_KEY`).

## 2. How Thinking & Thought Summaries Work
Our `gemini` dialect (`_apply_gemini_reasoning` in `src/fishing_sim/llm/openai_compat.py`) sends:
- **When `reasoning_budget` is set (best for `gemini-2.5-flash` / `gemini-2.5-pro`):**
  ```json
  {
    "google": {
      "thinking_config": {
        "include_thoughts": true,
        "thinking_budget": 4096
      }
    }
  }
  ```
- **When `reasoning_effort` is set (cross-generation, including newer Gemini 3/4 models):**
  ```json
  {
    "reasoning_effort": "high",
    "google": {
      "thinking_config": {
        "include_thoughts": true
      }
    }
  }
  ```
- **Important Response Detail:** On the OpenAI compatibility endpoint, Gemini prepends thought summaries inside **`<thought>...</thought>`** tags in `message.content`. `split_think_tags()` in `src/fishing_sim/llm/base.py` automatically strips both closed and truncated `<thought>` blocks into `raw_thinking`.
- **Safe 1-Shot Repair Behavior:** Some Gemini tiers (`gemini-2.5-pro`, Gemini 3/4) reject `thinking_budget: 0` or `reasoning_effort: "none"`. Therefore, on repair calls (`enable_thinking_override=False`), the adapter sets `include_thoughts: false` with a safe tiny budget (`256`) or `"low"` effort and gives `repair_max_tokens = 2048`.

## 3. Ready-to-Run Example
```bash
# Put GEMINI_API_KEY=... in .env, then run:
fishing-sim run --scenario configs/scenarios/sustainable_google_ai_studio.yaml

# Or switch any existing scenario to Gemini from CLI:
fishing-sim run --scenario configs/scenarios/overexploit_nim.yaml \
  --provider google_ai_studio --model gemini-2.5-flash --reasoning-budget 4096
```

## 4. Rate Limit Tip for Free / Tier-1 AI Studio Keys
`configs/scenarios/sustainable_google_ai_studio.yaml` pre-configures `max_concurrency: 2`, `rpm_limit: 15`, `tpm_limit: 250000`, and `rate_limit_retries: 8`, backed by a shared `TokenBucketRateLimiter` so parallel agents and multi-seed sweeps smoothly coordinate cooldowns on any HTTP `429` burst without failing runs.
