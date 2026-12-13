# OpenRouter, NVIDIA NIM & Brev GPU (vLLM/SGLang) Reference

## 1. OpenRouter (`provider: openrouter`)
Best for **cross-model replication** and **heterogeneous multi-model societies** under one API key (`OPENROUTER_API_KEY`):
- Uses unified `"reasoning": {...}` object (`max_tokens` OR `effort` — never both, and never paired with top-level `reasoning_effort`, which triggers HTTP 400).
- Captures native CoT from `reasoning`, `reasoning_content`, and `reasoning_details` (`reasoning.text` and `reasoning.summary`), plus exact `usage.cost` (USD) and `data.provider` (upstream host).
- **Reproducibility Best Practice:** Always pin upstream providers via `provider_preferences` in YAML so open-weight models do not silently switch quantization hosts mid-experiment:
  ```yaml
  provider_preferences:
    order: ["deepinfra", "together"]
    allow_fallbacks: false
  ```
- **Model Caveat:** Never select models under OpenRouter's `Decisions` tab (`output_modalities=decisions`) for autonomous game agents—those are System One classifier/router endpoints (`/api/alpha/decisions`) that do not generate reasoning text. Always pick from **`Text`** models with Reasoning support.

## 2. NVIDIA NIM (`provider: nvidia_nim`)
Best for **large Global Public Goods / world-model experiments** with dedicated multi-key concurrency:
- Supports per-agent keys (`NVIDIA_API_KEY_1..4` with `NVIDIA_API_KEY` fallback). Each distinct `api_key_env` gets its own semaphore bucket in `SimulationRunner`.
- Uses `chat_template_kwargs: {"enable_thinking": true/false}` + `reasoning_budget` (`max_tokens` must strictly exceed `reasoning_budget`).
- Works identically against **self-hosted NIM containers on Brev** (`--provider nvidia_nim --base-url "$BREV_LLM_BASE_URL"`): when the hostname is not `integrate.api.nvidia.com`, API key enforcement relaxes automatically.

## 3. NVIDIA Brev GPU Running vLLM / SGLang (`provider: vllm`)
Best when scaling to **many agents (`N = 8..50`)** or **100+ simulation runs** where GPU-hour rental beats per-token billing:
1. Spin up an instance on `https://brev.nvidia.com/environment/new` and launch vLLM/SGLang with OpenAI `/v1` API (e.g., `Qwen/Qwen3-32B` or `DeepSeek-R1-Distill` with `--enable-reasoning`).
2. Expose or SSH-tunnel port `8000` and set:
   ```bash
   export BREV_LLM_BASE_URL="http://localhost:8000/v1"
   export BREV_LLM_MODEL="Qwen/Qwen3-32B"
   fishing-sim run --scenario configs/scenarios/sustainable_brev_vllm.yaml
   ```
3. `vllm` preset uses the `chat_template` dialect (`chat_template_kwargs: {"enable_thinking": ...}` without NIM-only `reasoning_budget`), and vLLM's internal continuous batching automatically accelerates parallel agent requests while keeping every prompt's KV cache isolated.

## 4. Direct OpenAI (`provider: openai`) Caveat
Direct OpenAI reasoning models (`o4-mini`, `o3`, `gpt-5`) use `max_completion_tokens` + `reasoning_effort` (set `temperature: null` and `top_p: null` in YAML), **but do NOT expose raw `reasoning_content` on Chat Completions**. Use them as action-level comparison controls rather than raw-CoT inspection targets.
