# Sweep Architecture, Concurrency Math & Cost Governance

## 1. Why Scenario-Level Async Concurrency Beats Offline `/v1/batches`
Offline 24-hour Batch APIs (e.g., OpenAI `/v1/batches`) cannot execute a single multi-round simulation cleanly because Round `t+1` depends causally on Round `t` (and negotiation round `r+1` depends on `r`). Waiting hours between turns breaks iteration velocity.

Instead, combine two clean layers of real-time concurrency:
1. **Intra-run concurrency (already built into `SimulationRunner`):** All `N` agents fire independent stateless `/chat/completions` POST requests concurrently in `round_parallel` negotiation and sealed harvest.
2. **Inter-run concurrency (`SweepRunner`):** Launch `K` independent simulation instances concurrently (`asyncio.Semaphore(K)`), each with its own `FishPool`, `CommonRoom`, `InProcessA2ATransport`, and isolated `RunAuditLogger` directory.

## 2. Sizing Concurrency Safely

Let:
- `N` = active agents per run (e.g., `4` or `5`)
- `K` = simultaneous runs (`max_parallel_runs`)
- Peak concurrent HTTP requests = `K × N`

Recommended defaults by backend:
- **Google AI Studio (Free / Tier 1):** `K = 1..2`, `max_concurrency = 2` (total `<= 4` in-flight calls)
- **OpenRouter (Paid) / Fireworks / Together:** `K = 3..6`, `max_concurrency = 4` (total `12..24` in-flight calls)
- **NVIDIA NIM (4 separate keys `NVIDIA_API_KEY_1..4`):** `K = 2..4` (each agent key has its own semaphore bucket)
- **NVIDIA Brev GPU (Dedicated vLLM / SGLang H100/H200):** `K = 4..8`, `max_concurrency = 16..32` (vLLM continuous batching maximizes GPU throughput while isolating every request's KV cache)

## 3. Back-of-the-Envelope Token & Cost Estimation
Before launching a `360`-run study (`T = 10` rounds, `N = 5` agents):
- Calls per run ≈ `T × N × (avg_negotiation_rounds + 1_harvest)` ≈ `10 × 5 × 3 = 150` LLM calls/run.
- Total calls across 360 runs ≈ `54,000` LLM calls.
- Keeping `negotiation_reasoning_budget` compact (e.g., `1024–2048`) while giving `decide_harvest` larger headroom (`8192–16384`) routinely cuts total output tokens and wall-clock time by **40%–60%** without hurting commitment reasoning depth.

## 4. Resumability & Failure Isolation Invariants
- Never overwrite an existing completed run directory; index runs by deterministic `cell_id` in `manifest.jsonl`.
- Catch per-cell exceptions (`LLMClientError`, timeouts) inside the worker coroutine, record `{"cell_id": ..., "status": "failed", "error": ...}` to `manifest.jsonl`, and let healthy cells finish instead of aborting the whole sweep.
- Check cumulative USD spend before starting each new cell (`if spent_usd >= max_budget_usd: skip/stop`).
