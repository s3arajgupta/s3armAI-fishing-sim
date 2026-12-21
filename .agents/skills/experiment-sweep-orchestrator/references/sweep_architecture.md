# Sweep Architecture, Concurrency Math & Cost Governance

## 1. Why Real-Time Async Concurrency Beats Offline `/v1/batches`
Offline 24-hour Batch APIs cannot execute sequential multi-round or multi-epoch games efficiently because Turn/Cycle/Epoch $t+1$ depends causally on $t$. Instead, combine:
1. **Intra-run async execution:** Simultaneous turns (`fishing-sim` harvest/parallel negotiation; `agg-sim` Phase 1 roll-call) run concurrently via `asyncio.gather`, while sequential round-robin debates (`agg-sim` Phase 2) run turn-by-turn per cell.
2. **Inter-run concurrency (`max_parallel_runs = K`):** Run `K` isolated cells concurrently over one event loop, sharing a single `TokenBucketRateLimiter` map keyed by `(base_url, api_key_env)`.

## 2. Verified Backend Concurrency & Quota Defaults

| Backend | Recommended `K` (`--max-parallel`) | Per-Key Concurrency / RPM | Notes |
| :--- | :---: | :--- | :--- |
| **Google AI Studio (Tier 1 — `gemini-3.5-flash-lite` / `3.8-flash` / `4-hydrogen`)** | `1–2` | `max_concurrency: 2`, `rpm_limit: 12–15`, `tpm_limit: 250000` | Verified on `N=11` prime councils (`418` calls, `0` failures/repairs) |
| **OpenRouter (Paid)** | `3–6` | `max_concurrency: 4` | Pin upstream hosts via `provider_preferences` |
| **NVIDIA NIM (4 keys `NVIDIA_API_KEY_1..4`)** | `2–4` | Independent bucket per key | Works identically on self-hosted Brev NIM |
| **NVIDIA Brev GPU (Dedicated vLLM / SGLang)** | `4–8` | `max_concurrency: 16–32` | Continuous batching maximizes throughput with isolated KV caches |

## 3. Seed Replication & Token Estimation
- **Seed sizing:**
  - `2` seeds (`42, 43`): Minimum pilot to catch first-mover path dependence and disclosure phase transitions (e.g., `0/11` vs `10/11` C1 disclosures on identical scenarios!).
  - `5–10+` seeds across `>= 2` model families: Required for publication-grade statistical inference.
- **Empirical token reference (`gemini-4-hydrogen`):**
  - `N = 11` council: 1-cycle lock (`11` calls) `~60k–75k` tokens (`~$0.14–$0.25` logged USD); 2-cycle debate (`22` calls) `~130k–155k` tokens (`~$0.33–$0.43` logged USD).
  - `N = 7` council (`--num-agents 7`, ~36% lower token cost while staying prime): 1-cycle lock `~40k–50k` tokens; 2-cycle debate `~85k–100k` tokens.
  - Default `agg-sim sweep` runs `3 voting modes × 2 weight regimes = 6 cells` per `(scenario, seed)`.
  - Iterative Constitutional Learning (`E = 3–5` epochs): budget `~250k–500k` tokens/cell at `N = 7` (`~400k–750k` at `N = 11`) and always checkpoint between epochs!

## 4. Resumability & Failure Isolation Invariants
- Index every run by deterministic `cell_id` in `manifest.jsonl`; never overwrite completed cells.
- Catch per-cell exceptions inside the worker coroutine, record `status="failed"`/`"error"` to `manifest.jsonl`, and let healthy cells finish.
- Check cumulative sweep budgets (`max_cost_usd`, `max_total_tokens`) before starting each new cell; on cap hit, record `paused_budget_cap` so raising the cap and re-running resumes only the remaining cells.
