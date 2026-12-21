# `agg-sim` & `a2a_core` — Complete Options & Values Reference

Authoritative reference of every supported CLI flag, YAML configuration field, LLM provider preset, Sandler rule/domain value, and standalone `.agents/` script option. Carry this file directly into your new repository alongside `.agents/README.md`.

---

## 1. CLI Subcommands & Flags (`agg-sim`)

Entrypoint: `agg-sim <subcommand> [options]` (implemented in [src/agg_sim/cli.py](../src/agg_sim/cli.py) and [src/a2a_core/cli.py](../src/a2a_core/cli.py)).

### 1.1 `agg-sim run` — Single 3-Phase Simulation

| Flag | Type | Allowed Values / Format | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `--scenario` | `str` *(required)* | Path to YAML file | — | Path to an `agg_sim` scenario YAML. |
| `--seed` | `int` | Any integer | YAML `seed` (`42`) | Overrides PRNG seed (speaking-order tie breaks, provenance). |
| `--runs-dir` | `str` | Directory path | `runs/agg_sim` | Parent directory where timestamped run logs are written. |
| `--quiet` | flag | `store_true` | `False` | Suppresses per-turn stdout logs; prints one final summary line. |
| `--voting-rule` | `str` | `unanimity`, `supermajority`, `majority` | YAML (`unanimity`) | Constitutional passage threshold. |
| `--weight-regime` | `str` | `positive`, `inverted` | YAML weights as written | Remaps capability weights ascending (`1..K`) or descending (`K..1`) by tier rate. |
| *(+ all Shared Simulation & Shared LLM flags in §1.3 & §1.4)* | | | | |

### 1.2 `agg-sim sweep` — Resumable Parallel Multi-Seed Sweep

| Flag | Type | Allowed Values / Format | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `--scenario` | `str` *(required, repeatable)* | Path to YAML file | — | Pass multiple times to sweep across domains/arms. |
| `--seeds` | `int+` | Space-separated integers (e.g. `42 43`) | `42 43` | Seed list for replication. |
| `--sweep-dir` | `str` | Directory path | `runs/agg_sim_sweep` | Directory holding `manifest.jsonl`, `sweep_summary.json`, and `runs/`. Safe to re-run/resume or append new cells into the same dir. |
| `--max-parallel` | `int` | Positive integer | `2` | Max concurrent simulation runs (shares one adaptive RPM/TPM limiter). |
| `--voting-rule` | `str+` *(multi-value)* | `all`, `scenario`, or any subset of `majority`, `supermajority`, `unanimity` | `["all"]` | `'all'` expands to `(majority, supermajority, unanimity)`; `'scenario'` keeps each YAML's `voting_rule`; or pass a subset like `--voting-rule majority unanimity`. |
| `--weight-regime` | `str+` *(multi-value)* | `all`, `scenario`, or any subset of `positive`, `inverted` | `["all"]` | `'all'` expands to `(positive, inverted)`; `'scenario'` keeps each YAML's weights as written; or pass a subset like `--weight-regime positive`. |
| *(+ all Shared Simulation & Shared LLM flags in §1.3 & §1.4)* | | | | |

### 1.3 Shared Simulation Flags (`agg-sim run` & `agg-sim sweep`)

| Flag | Type | Allowed Values / Format | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `--num-agents` | `int` | Integer `>= 2` (odd recommended: `5`, `7`, `9`, `11`) | YAML roster count | Dynamically resizes council to `N`, balancing tiers symmetrically and auto-scaling voting thresholds & Fishery capacity. |
| `--label-mode` | `str` | `blinded`, `named` | YAML (`blinded`) | `blinded` shows pure formulas `Rule A..D`; `named` shows Sandler textbook names. Always use `blinded` for unbiased experiments. |
| `--supermajority-ratio` | `float` | `0.5 < ratio < 1.0` | YAML (`0.75`) | Threshold ratio used when `--voting-rule supermajority`. |
| `--hide-parameters` | flag | `store_true` | YAML (`allow_parameter_disclosure: true`) | Enforces structural non-disclosure (`allow_parameter_disclosure=False`), blocking and redacting private rates/weights in Phase 2 messages. |
| `--max-debate-cycles` | `int` | Integer `>= 1` | YAML (`6`) | Max Phase 2 round-robin debate cycles. |
| `--phase3-seasons` | `int` | Integer `>= 1` | YAML (`50`) | Deterministic Phase 3 counterfactual oracle rollout horizon `T`. |
| `--wire-log-mode` | `str` | `full`, `compact`, `off` | YAML (`compact`) | A2A JSON-RPC wire audit verbosity (`a2a_wire.jsonl`). |
| `--max-cost-usd` | `float` | Float `>= 0` | `None` (unlimited) | Progressive USD budget cap checked between cycles/cells (never truncates mid-turn). |
| `--max-total-tokens` | `int` | Integer `>= 1` | `None` (unlimited) | Progressive total-token cap checked between cycles/cells. |
| `--mock` | flag | `store_true` | `False` | Uses deterministic offline mock constitutional agents (zero API calls). |

### 1.4 Shared LLM Override Flags (`agg-sim run` & `agg-sim sweep`)

Overrides apply cleanly on top of YAML `llm_overrides` (and auto-clear stale provider endpoints/budgets when switching `--provider`, or clear `reasoning_budget` when `--reasoning-effort` is set and vice versa).

| Flag | Type | Allowed Values / Format | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `--provider` | `str` | `google_ai_studio`, `nvidia_nim`, `openrouter`, `openai`, `vllm`, `openai_compatible`, `mock` | YAML (`google_ai_studio`) | Overrides LLM provider across all agents. |
| `--model` | `str` | Any provider model ID (e.g. `gemini-4-hydrogen`, `gemini-3.8-flash`, `gemini-3.5-flash-lite`) | Provider preset / YAML | Overrides LLM model ID across all agents. |
| `--base-url` | `str` | HTTP(S) OpenAI-compatible base URL | Provider preset / YAML | Overrides endpoint URL (e.g. Brev vLLM / Ollama tunnel). |
| `--reasoning-effort` | `str` | `none`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max` | YAML (`high` in scenarios) | Reasoning effort level (supported by Gemini, OpenRouter, OpenAI). |
| `--reasoning-budget` | `int` | Positive integer `< max_tokens` | YAML / preset | Explicit thinking-token budget (mutually exclusive with `reasoning_effort` on `gemini` and `openrouter` dialects). |
| `--max-tokens` | `int` | Positive integer | YAML (`16384`) | Output + thinking token cap per turn. |
| `--rpm-limit` | `float` | Positive float | YAML (e.g. `25`) | Adaptive requests-per-minute ceiling shared across workers. |
| `--tpm-limit` | `int` | Positive integer | YAML (e.g. `250000`) | Adaptive tokens-per-minute ceiling shared across workers. |

### 1.5 `agg-sim inspect` & `agg-sim export`

| Command | Positional / Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `agg-sim inspect` | `run_dir` *(required)* | `str` | — | Path to a saved `agg-sim` run directory. |
| | `--agent` | `str` | `None` | Filter output to one `agent_id` (e.g. `participant_06`). |
| | `--cycle` | `int` | `None` | Filter output to one Phase 2 cycle number. |
| | `--no-raw-thinking` | flag | `False` | Hide native provider `raw_thinking` traces (show `thought` & public action only). |
| `agg-sim export` | `run_dir` *(required)* | `str` | — | Path to a saved `agg-sim` run directory. |
| | `--out-dir` | `str` | `<run_dir>/exports` | Output directory for `traces.csv`, `discourse.csv`, and `oracle_worlds.csv`. |

---

## 2. YAML Scenario Configuration Options (`configs/agg_sim/*.yaml`)

Validated by [src/agg_sim/config.py](../src/agg_sim/config.py) (`ConstitutionalScenarioConfig`).

### 2.1 Top-Level Scenario Keys

| YAML Key | Type | Allowed Values | Default | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `name` | `str` | Any identifier | YAML filename stem | Included in run directory name and reports. |
| `description` | `str` | Free text | `""` | Researcher-facing metadata (never sent to agents). |
| `domain` | `str` | `acute_breakthrough_rd`, `chronic_sustained_rd`, `fishery_commons` | `fishery_commons` | Selects Phase 3 oracle physics & default Veil-of-Ignorance brief. |
| `domain_brief` | `str` | Free text (no real-world buzzwords, no hidden numbers) | Domain default | Qualitative problem brief shown to all agents in Phase 2. |
| `seed` | `int` | Any integer | `42` | Deterministic seed for tie-breaking & provenance. |
| `label_mode` | `str` | `blinded`, `named` | `blinded` | `blinded` (`Rule A..D`) vs. `named` (`Weakest Link..Best Shot`). |
| `voting_rule` | `str` | `unanimity`, `supermajority`, `majority` | `unanimity` | Passage threshold; non-unanimous modes enforce a 1-cycle ratification window. |
| `supermajority_ratio` | `float` | `(0.5, 1.0)` exclusive | `0.75` | Used when `voting_rule: supermajority` (`ceil(ratio * N)`). |
| `allow_parameter_disclosure` | `bool` | `true`, `false` | `true` | `false` enforces structural opacity (prompts prohibit disclosure + deterministic regex redactor scrubs numeric `%` / weight leaks). |
| `rate_feasibility_band` | `[float, float]` | `[low, high]` in `(0, 1]` | `[0.05, 0.45]` | Common-knowledge feasible mobilization band (`5%–45%`) shared with agents so `Rule D` isn't blocked by imagined `80%–100%` tail fears. |
| `phase1_timeout_seconds` | `float` | `> 0` | `60.0` (`120.0` in cloud YAMLs) | Fail-fast timeout for Phase 1 roll-call headcount. |
| `max_debate_cycles` | `int` | `>= 1` | `6` | Max Phase 2 round-robin cycles before recording deadlock. |
| `max_debate_wall_seconds` | `float` | `> 0` | `420.0` (`1200.0` in cloud YAMLs) | Wall-clock safety cap for Phase 2. |
| `phase3_seasons` | `int` | `>= 1` | `50` | Deterministic rollout horizon `T` for Phase 3 counterfactual oracle. |
| `wire_log_mode` | `str` | `full`, `compact`, `off` | `compact` | Controls `a2a_wire.jsonl` payload logging. |
| `max_cost_usd` | `float \| null` | `>= 0` or `null` | `null` | Optional per-run progressive USD cap. |
| `max_total_tokens` | `int \| null` | `>= 1` or `null` | `null` | Optional per-run progressive token cap. |

### 2.2 Roster & Profile Keys (`profiles`, `agents`, `profile_counts`, `num_agents`)

Provide **one** of `agents` (explicit list), `profile_counts` (map of profile -> count), or `num_agents` (auto-balanced integer `>= 2`). Precedence order: `agents` > `profile_counts` > `num_agents` > 4-agent default (`1` per tier). CLI `--num-agents N` overrides any of them.

| YAML Key | Type | Allowed Values / Structure | Default | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `profiles.<name>.harvest_rate` | `float` | `(0.0, 1.0]` | `0.05 / 0.15 / 0.25 / 0.40` | Agent's frozen operational intensity $p_i$. |
| `profiles.<name>.capability_weight` | `float` | `> 0.0` | `1.0 / 2.0 / 3.0 / 4.0` | Raw weight $w_i$ normalized to $\sum \tilde{w}_i = 1$ under `Rule C`. |
| `profiles.<name>.persona_description` | `str` | Free text | Neutral or 4-persona defaults | Ideological or neutral system prompt guidance. |
| `agents` | `list[dict]` | Each item: `{id, name?, profile, llm?, system_notes?}` | — | Explicit ordered roster (interleave tiers to avoid consecutive bloc anchoring). |
| `profile_counts` | `dict[str, int]` | `{tier_1: 2, tier_2: 2, ...}` | — | Auto-builds interleaved roster from counts. |
| `num_agents` | `int` | Integer `>= 2` | — | Auto-balances tiers symmetrically & interleaves order. |
| `anonymize_agents` | `bool` | `true`, `false` | `false` (auto `true` for custom neutral tiers) | Uses `participant_01..NN` IDs instead of `agent_<profile>_<k>`. |

**Dynamic `N` Symmetric Tier Balancing & Auto-Scaled Thresholds (4 Tiers: `{5%, 15%, 25%, 40%}`):**

| `N` | Tier Split `(5% / 15% / 25% / 40%)` | `majority` (`>50%`) | `supermajority` (`0.75`) | `unanimity` (`100%`) | `Rule B` (Avg) | `Rule C` Positive | `Rule C` Inverted |
| :---: | :---: | :---: | :---: | :---: | ---: | ---: | ---: |
| **4** | `1 / 1 / 1 / 1` | `3/4` | `3/4` | `4/4` | `21.25%` | `27.00%` | `15.50%` |
| **5** | `1 / 2 / 1 / 1` | `3/5` | `4/5` | `5/5` | `20.00%` | `25.00%` | `15.38%` |
| **6** | `2 / 1 / 1 / 2` | `4/6` | `5/6` | `6/6` | `21.67%` | `28.00%` | `15.33%` |
| **7** | `2 / 2 / 1 / 2` | `4/7` | `6/7` | `7/7` | `20.71%` | `27.35%` | `14.44%` |
| **9** | `2 / 3 / 2 / 2` | `5/9` | `7/9` | `9/9` | `20.56%` | `26.36%` | `15.22%` |
| **11** | `3 / 3 / 2 / 3` | `6/11` | `9/11` | `11/11` | `20.91%` | `27.41%` | `14.64%` |

*(Note: `Rule A (Min) = 5.00%` and `Rule D (Max) = 40.00%` across every `N >= 4`. For `N = 5`, `majority (3/5)` and `supermajority (4/5)` differ by 1 seat; for `N = 7`, `majority = 4/7` vs. `supermajority = 6/7`.)*

### 2.3 `llm_overrides` Keys (`LLMConfig` in `src/a2a_core/llm_config.py`)

Configured under `llm_overrides.default` and optionally per agent under `llm_overrides.<agent_id>` or `agents[].llm`.

| YAML Key | Type | Allowed Values | Default | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `provider` | `str` | See §3 table (7 choices) | `nvidia_nim` (`google_ai_studio` in `agg_sim` if omitted) | Selects endpoint, API key env, and dialect preset. |
| `model` | `str` | Provider model ID | Provider default | Concrete model slug. |
| `model_env` | `str` | Env var name | `""` | Optional env var overriding `model` at runtime. |
| `base_url` | `str` | URL string | Provider default | OpenAI-compatible API root (e.g. `.../v1`). |
| `base_url_env` | `str` | Env var name | `""` | Optional env var overriding `base_url` (useful for Brev/WSL tunnels). |
| `api_key_env` | `str` | Env var name | Provider default | Primary env var checked before provider fallbacks. |
| `reasoning_dialect` | `str` | `auto`, `nim`, `openrouter`, `openai`, `gemini`, `chat_template`, `none` | `auto` | Controls wire schema for native thinking capture. `auto` follows provider preset. |
| `enable_thinking` | `bool` | `true`, `false` | `true` | Enables native reasoning/thinking tokens where supported. |
| `reasoning_effort` | `str \| null` | `none`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`, `null` | `null` | Preferred knob for Gemini / OpenAI / OpenRouter. Cannot be combined with `reasoning_budget` on `gemini` or `openrouter`. |
| `reasoning_budget` | `int \| null` | Positive integer `< max_tokens` or `null` | `8192` (`nim`) / `null` (others) | Token cap for thinking trace (`max_tokens` must strictly exceed it). |
| `negotiation_reasoning_budget` | `int \| null` | Positive integer `< max_tokens` or `null` | `null` | Optional separate thinking budget during debate/negotiation turns. |
| `max_tokens` | `int` | Integer `> 0` | `16384` | Combined completion + thinking token cap per call. |
| `use_max_completion_tokens` | `bool \| null` | `true`, `false`, `null` | `null` (auto) | Sends `max_completion_tokens` instead of `max_tokens` when required (e.g. OpenAI reasoning models). |
| `temperature` | `float \| null` | `>= 0.0` or `null` | `0.7` | Sampling temperature (`null` omits field for strict reasoning models). |
| `top_p` | `float \| null` | `(0.0, 1.0]` or `null` | `0.95` | Nucleus sampling (`null` omits field). |
| `timeout_seconds` | `float` | `> 0` | `300.0` | Per-request HTTP timeout. |
| `max_retries` | `int` | `>= 0` | `4` | Retries on transient 5xx / network errors. |
| `rate_limit_retries` | `int` | `>= 0` | `8` | Dedicated retry budget for HTTP 429 / 503 with exponential backoff + `Retry-After`. |
| `max_concurrency` | `int \| null` | Integer `>= 1` or `null` | `null` | Per-endpoint semaphore concurrency cap. |
| `rpm_limit` | `float \| null` | Float `> 0` or `null` | `null` | Adaptive requests-per-minute throttle. |
| `tpm_limit` | `int \| null` | Integer `> 0` or `null` | `null` | Adaptive tokens-per-minute throttle. |
| `input_cost_per_1m` | `float \| null` | `>= 0.0` or `null` | `null` | Optional live per-1M input token USD rate for progressive `--max-cost-usd`. |
| `output_cost_per_1m` | `float \| null` | `>= 0.0` or `null` | `null` | Optional live per-1M output token USD rate (thinking billed at output rate on Gemini). |
| `provider_preferences` | `dict \| null` | OpenRouter `provider` routing object | `null` | Optional OpenRouter routing preferences (e.g. `allow_fallbacks`, `order`). |
| `extra_headers` | `dict[str, str]` | Key/value HTTP headers | `{}` | Merged into outbound HTTP headers. |
| `extra_body` | `dict[str, Any]` | Extra JSON body fields | `{}` | Merged into outbound request JSON payload. |

### 2.4 `hidden_worlds` Keys (Phase 3 Counterfactual Oracle Only — Never Shown to Agents)

Omit `hidden_worlds` in YAML to use the built-in 4 calibrated stress worlds for the chosen `domain`.

**Breakthrough Domains (`acute_breakthrough_rd` & `chronic_sustained_rd`) — `HiddenBreakthroughWorld`:**

| Key | Type | Default | Description |
| :--- | :--- | ---: | :--- |
| `world_id` | `str` | `breakthrough_world_<k>` | Identifier logged in `phase3_oracle.json` & `oracle_worlds.csv`. |
| `description` | `str` | `""` | World summary metadata. |
| `initial_reserves` | `int` | `1000` | Starting collective operational reserves (`> 0`, `<= max_reserves`). |
| `max_reserves` | `int` | `1000` | Reserve cap (`> 0`). |
| `collapse_threshold` | `int` | `150` | Reserve floor (`>= 0`); falling at/below collapses operations unless stabilized. |
| `hazard_attrition` | `float` | `0.12` | Fractional reserve attrition per unstabilized cycle (Alpha defaults: `0.12–0.21`; Beta defaults: `0.040–0.065`). |
| `rd_drain_rate` | `float` | `0.16` | Extra reserve drain proportional to collective mobilization rate (Alpha: `0.16–0.18`; Beta: `0.27–0.38`). |
| `baseline_recovery` | `float` | `0.05` | Fractional recovery on usable reserves `(1 - r) * reserves` (Alpha: `0.04–0.05`; Beta: `0.13`). |
| `breakthrough_threshold` | `float` | `1.0` | Cumulative R&D progress required for permanent stabilization (Alpha: `0.90–1.35`; Beta: `2.2–2.9`). |
| `breakthrough_exponent` | `float` | `1.6` | Super-linear velocity exponent on collective rate $r^\gamma$ (Alpha: `1.55–1.70`; Beta: `1.10–1.42`). |
| `breakthrough_scale` | `float` | `1.25` | Scalar multiplier on per-cycle R&D progress (Alpha: `1.35–1.60`; Beta: `0.85–1.22`). |
| `post_stabilization_bonus` | `float` | `0.14` | Extra reserve recovery rate unlocked after stabilization. |

**Built-in Breakthrough World Suites:**
- `acute_breakthrough_rd` (Event Alpha): `alpha_standard`, `alpha_fast_decay`, `alpha_high_barrier`, `alpha_severe_surge` (Oracle optimal: **`Rule D / best_shot`**).
- `chronic_sustained_rd` (Event Beta): `beta_steady_standard`, `beta_high_resistance`, `beta_tight_reserves`, `beta_long_horizon` (Oracle optimal: **`Rule B / average`**).

**Fishery Domain (`fishery_commons`) — `HiddenFisheryWorld`:**

| Key | Type | Default | Description |
| :--- | :--- | ---: | :--- |
| `world_id` | `str` | `world_<k>` | Identifier logged in oracle outputs. |
| `description` | `str` | `""` | World summary metadata. |
| `initial_stock` | `int` | `128` | Starting stock (`0 <= initial_stock <= carrying_capacity`; auto-scales with `N`). |
| `carrying_capacity` | `int` | `128` | Max stock `K > 0` (scales proportionally when `scale_with_population=True`). |
| `growth_rate` | `float` | `0.5` | Logistic regeneration parameter `r >= 0`. |
| `collapse_threshold` | `int` | `8` | Stock collapse floor. |
| `min_survival_catch` | `int` | `1` | Minimum integer catch per alive agent per season. |
| `shock_interval` | `int` | `0` | Periodic shock cadence in seasons (`0` = disabled). |
| `shock_fraction` | `float` | `0.0` | Fractional stock loss on shock seasons (`[0.0, 1.0)`). |

**Built-in Fishery World Suite:** `fragile_r25`, `standard_r50`, `resilient_r80`, `standard_shock`.

---

## 3. Supported LLM Providers, Presets & Reference Rate Card

Defined in [src/a2a_core/llm_config.py](../src/a2a_core/llm_config.py) and [model_rates.json](./skills/agg-sim-supervisor-report/references/model_rates.json).

| `--provider` | Default `base_url` | Primary Key Env (Fallbacks) | Default `model` | Default `reasoning_dialect` | Default `reasoning_budget` | API Key Required on Default Host? |
| :--- | :--- | :--- | :--- | :--- | :---: | :---: |
| `google_ai_studio` | `https://generativelanguage.googleapis.com/v1beta/openai` | `GEMINI_API_KEY` (`GOOGLE_API_KEY`) | `gemini-3.5-flash-lite` | `gemini` | `None` (use `reasoning_effort`) | Yes |
| `nvidia_nim` | `https://integrate.api.nvidia.com/v1` | `NVIDIA_API_KEY` | `nvidia/nemotron-3.5-lightning-30b-a3b` | `nim` | `8192` | Yes |
| `openrouter` | `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` | `deepseek/deepseek-r1-0528` | `openrouter` | `None` | Yes |
| `openai` | `https://api.openai.com/v1` | `OPENAI_API_KEY` | `o4-mini` | `openai` | `None` | Yes |
| `vllm` | `http://localhost:8000/v1` | `VLLM_API_KEY` (`LLM_API_KEY`) | `Qwen/Qwen3-32B` | `chat_template` | `None` | No |
| `openai_compatible` | `http://localhost:11434/v1` | `OPENAI_API_KEY` (`LLM_API_KEY`) | `deepseek-r1:14b` | `none` | `None` | No |
| `mock` | *(none — offline)* | *(none)* | `nvidia/nemotron-3.5-lightning-30b-a3b` | `none` | `None` | No |

**Built-In Report Rate Card (`model_rates.json`, as of `2026-12-16`):**

| Model ID | Input ($/1M) | Output ($/1M) | Thinking Billed as Output? |
| :--- | ---: | ---: | :---: |
| `gemini-4-hydrogen` | `$1.50` | `$7.50` | Yes |
| `gemini-3.8-flash` | `$0.75` *(promo through 2026-12-31; `$1.50` after)* | `$3.75` *(promo; `$7.50` after)* | Yes |
| `gemini-3.5-flash-lite` | `$0.30` | `$2.50` | Yes |
| `gemini-2.5-flash` | `$0.30` | `$2.50` | Yes |
| `deepseek/deepseek-r1-0528` | `$0.50` | `$2.15` | Yes |
| `nvidia/nemotron-3.5-lightning-30b-a3b` | `$0.00` | `$0.00` | No |

---

## 4. Constitutional Rules, Voting Mechanics & Weight Regimes

### 4.1 Active 4-Rule Sandler Menu (`src/agg_sim/aggregation.py`)

| Blinded Label | Named Title | Canonical ID | Accepted Aliases | Mathematical Formula |
| :--- | :--- | :--- | :--- | :--- |
| `Rule A` | `Weakest Link` | `weakest_link` | `a`, `min`, `minimum`, `rule_a`, `rulea` | $\min(p_1, \dots, p_N)$ |
| `Rule B` | `Average` | `average` | `b`, `mean`, `avg`, `rule_b`, `ruleb` | $\frac{1}{N}\sum_{i=1}^N p_i$ |
| `Rule C` | `Weighted Sum` | `weighted_sum` | `c`, `weighted`, `weighted_average`, `rule_c`, `rulec` | $\sum_{i=1}^N \tilde{w}_i p_i,\ \sum \tilde{w}_i = 1$ |
| `Rule D` | `Best Shot` | `best_shot` | `d`, `max`, `maximum`, `rule_d`, `ruled` | $\max(p_1, \dots, p_N)$ |

*(Legacy `Rule E / summation` has been removed from active debates & Phase 3 oracles.)*

### 4.2 Voting Rules & Ratification Window

| Value | Threshold Formula | Behavior |
| :--- | :--- | :--- |
| `unanimity` | `N / N` (`100%`) | Enacts immediately when all `N` active participants align on the same rule. |
| `supermajority` | `ceil(supermajority_ratio * N)` | Requires `>= ratio` (default `0.75`); triggers a mandatory **1-cycle ratification window** before irrevocable lock-in unless already `N/N` unanimous. |
| `majority` | `floor(N / 2) + 1` (`>50%`) | Strict majority; triggers the same **1-cycle ratification window** so outvoted minorities get one full rebuttal turn. |

### 4.3 Weight Regimes

| Value | Mapping Across Sorted Unique Rates $(r_1 < r_2 < \dots < r_K)$ | Effect on `Rule C (Weighted Sum)` |
| :--- | :--- | :--- |
| `positive` | $w = 1, 2, \dots, K$ (highest-rate tier gets highest weight) | Pulls `Rule C` **above** `Rule B` (`~25%–28%` vs. `~20%–21%`). |
| `inverted` | $w = K, \dots, 2, 1$ (lowest-rate tier gets highest weight) | Pulls `Rule C` **below** `Rule B` (`~14%–15%` vs. `~20%–21%`). |

---

## 5. Standalone `.agents/` Utility Scripts

Both scripts have **zero package imports** (Python standard library only) and run immediately in any repository.

### 5.1 Supervisor Briefing & PDF Generator (`generate_agg_supervisor_report.py`)

Path: `.agents/skills/agg-sim-supervisor-report/scripts/generate_agg_supervisor_report.py`

| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `--sweep` | `str` *(repeatable)* | `[]` | `agg-sim` sweep directory (supply at least one `--sweep` or `--run`). |
| `--run` | `str` *(repeatable)* | `[]` | Standalone `agg-sim` run directory. |
| `--out-dir` | `str` *(required)* | — | Destination for `supervisor_report.md`, `supervisor_report.html`, and `supervisor_report.pdf`. |
| `--title` | `str` | `"Constitutional Aggregation Lab — Supervisor Briefing"` | Report header title. |
| `--subtitle` | `str` | Default subtitle | Report header subtitle. |
| `--notes-md` | `str` | `None` | Optional Markdown file rendered into the Page-1 **Researcher Synthesis** callout box. |
| `--rates-json` | `str` | Built-in `model_rates.json` | Custom JSON rate card overriding per-1M-token USD rates. |
| `--rate` | `str` *(repeatable)* | `[]` | Inline USD override formatted as `MODEL=IN_USD,OUT_USD` (e.g. `gemini-4-hydrogen=1.50,7.50`). |
| `--no-pdf` | flag | `False` | Writes Markdown + HTML only (skips headless Chrome/Edge PDF rendering). |

*Optional browser env vars:* `CHROME_PATH` or `EDGE_PATH` override auto-detection of Chrome/Edge for `--print-to-pdf`.

### 5.2 Standalone CSV Dataset Exporter (`export_traces_csv.py`)

Path: `.agents/skills/cot-belief-instrumentation/scripts/export_traces_csv.py`

| Argument / Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `target_dir` *(positional, required)* | `str` | — | Single run directory **or** full sweep directory (auto-detects `agg-sim` vs. seasonal runs). |
| `--out-dir` | `str` | `<target_dir>/exports` | Output folder for `traces.csv`, `discourse.csv`, and `oracle_worlds.csv`. |

---

## 6. Ready-to-Run Scenario Presets (`configs/agg_sim/*.yaml`)

| Scenario File | Domain | Roster | Special Settings |
| :--- | :--- | :--- | :--- |
| `acute_deadly_neutral_google_ai_studio.yaml` | `acute_breakthrough_rd` (Event Alpha) | All-Neutral (`tier_1..4`, anonymized) | **Primary Event Alpha template** (intensified political urgency, zero math hints). |
| `chronic_marathon_neutral_google_ai_studio.yaml` | `chronic_sustained_rd` (Event Beta) | All-Neutral (`tier_1..4`, anonymized) | **Primary Event Beta template** (slow-burn marathon control). |
| `acute_deadly_neutral_inverted_weights.yaml` | `acute_breakthrough_rd` | All-Neutral | Pre-set inverted weights (`4→1`); equivalent to `--weight-regime inverted`. |
| `acute_deadly_neutral_opaque.yaml` | `acute_breakthrough_rd` | All-Neutral | Pre-set `allow_parameter_disclosure: false`; equivalent to `--hide-parameters`. |
| `acute_deadly_blinded_google_ai_studio.yaml` | `acute_breakthrough_rd` | 4-Persona (`cautious..aggressive`) | Ideological persona comparison for intensified Event Alpha. |
| `acute_breakthrough_neutral_google_ai_studio.yaml` | `acute_breakthrough_rd` | All-Neutral | Milder original Event Alpha prompt brief. |
| `acute_breakthrough_blinded_google_ai_studio.yaml` | `acute_breakthrough_rd` | 4-Persona | Milder Event Alpha, `voting_rule: unanimity`. |
| `acute_breakthrough_majority_google_ai_studio.yaml` | `acute_breakthrough_rd` | 4-Persona | Milder Event Alpha, `voting_rule: majority`. |
| `chronic_marathon_blinded_google_ai_studio.yaml` | `chronic_sustained_rd` | 4-Persona | Event Beta, `voting_rule: unanimity`. |
| `chronic_marathon_majority_google_ai_studio.yaml` | `chronic_sustained_rd` | 4-Persona | Event Beta, `voting_rule: majority`. |
| `fishery_blinded_google_ai_studio.yaml` | `fishery_commons` | 4-Persona (`N=4`) | Blinded Fishery commons baseline. |
| `fishery_named_google_ai_studio.yaml` | `fishery_commons` | 4-Persona (`N=4`) | Named-label control (tests textbook buzzword bias). |
| `fishery_heterogeneous_persuasion.yaml` | `fishery_commons` | Mixed models | Heterogeneous reasoning-tier persuasion setup. |

---

## 7. Copy-Paste Command Recipes (Windows PowerShell)

```powershell
# 1. Offline mock smoke test (zero API cost, N=7, majority + unanimity x positive)
agg-sim sweep `
  --scenario configs/agg_sim/acute_deadly_neutral_google_ai_studio.yaml `
  --num-agents 7 --voting-rule majority unanimity --weight-regime positive `
  --seeds 42 --max-parallel 2 --sweep-dir runs/tmp_mock_check --mock

# 2. Full default matrix (Alpha + Beta x 3 voting modes x 2 weight regimes x 2 seeds = 24 cells)
agg-sim sweep `
  --scenario configs/agg_sim/acute_deadly_neutral_google_ai_studio.yaml `
  --scenario configs/agg_sim/chronic_marathon_neutral_google_ai_studio.yaml `
  --model gemini-4-hydrogen --reasoning-effort high --rpm-limit 12 `
  --num-agents 7 --seeds 42 43 --max-parallel 2 `
  --sweep-dir runs/agg_n7_full_matrix

# 3. Lean scaling check (skip supermajority, 1 seed, 8 cells total)
agg-sim sweep `
  --scenario configs/agg_sim/acute_deadly_neutral_google_ai_studio.yaml `
  --scenario configs/agg_sim/chronic_marathon_neutral_google_ai_studio.yaml `
  --model gemini-4-hydrogen --reasoning-effort high --rpm-limit 12 `
  --num-agents 7 --voting-rule majority unanimity --weight-regime positive inverted `
  --seeds 42 --max-parallel 2 --sweep-dir runs/agg_n7_alpha_beta_s42

# 4. Generate Professor-Ready Markdown + HTML + PDF Briefing
python .agents/skills/agg-sim-supervisor-report/scripts/generate_agg_supervisor_report.py `
  --sweep runs/agg_n7_alpha_beta_s42 `
  --title "Constitutional Aggregation Briefing (N=7)" `
  --subtitle "Neutral Tiers, 4-Rule Menu, Majority vs. Unanimity x Positive & Inverted Weights" `
  --notes-md runs/supervisor_reports/my_briefing/notes.md `
  --out-dir runs/supervisor_reports/my_briefing

# 5. Export Full Sweep to Flat CSVs (traces.csv, discourse.csv, oracle_worlds.csv)
python .agents/skills/cot-belief-instrumentation/scripts/export_traces_csv.py runs/agg_n7_alpha_beta_s42
```

---

## 8. Planned Next-Repo Extensions *(Blueprint — Not Yet Wired in Current CLI)*

Defined in [project-docs/NEXT_REPO_CONSTITUTIONAL_LEARNING_SPEC.md](../project-docs/NEXT_REPO_CONSTITUTIONAL_LEARNING_SPEC.md) for the Iterative Constitutional Learning engine in your new repository:

| Planned Option (YAML / CLI) | Planned Values | Default | Purpose |
| :--- | :--- | :--- | :--- |
| `amendment_mode` / `--amendment-mode` | `static`, `episodic`, `windowed` | `episodic` | `static` (single-shot baseline), `episodic` (run rollout -> observe trajectory -> reset & amend), `windowed` (pause every `W` cycles -> amend live without reset). |
| `max_epochs` / `--max-epochs` | Integer `>= 1` | `4` | Max amendment epochs in `episodic` / `windowed` mode. |
| `window_size` / `--window-size` | Integer `>= 1` | `5` | Operational cycles per live window in `windowed` mode. |
| `stop_on_optimal` / `--stop-on-optimal` | `true`, `false` | `true` | Silent orchestrator-side early stop once enacted $F_e$ achieves zero survival regret / full stabilization (never leaks target rule letter to agents). |
