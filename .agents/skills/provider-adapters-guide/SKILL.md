---
name: provider-adapters-guide
description: >-
  Guides choosing, configuring, and extending LLM providers across Google AI
  Studio (Gemini), OpenRouter, NVIDIA NIM, OpenAI, NVIDIA Brev GPU (vLLM or
  SGLang), and local Ollama inside this provider-agnostic client architecture.
  Use when switching endpoints, capturing native thinking traces, controlling
  token budgets, or adding a new model provider adapter.
---

# Multi-Provider LLM Adapters Guide

Use this skill when selecting an inference backend for a given experiment size or adding a new OpenAI-compatible provider dialect cleanly without leaking vendor logic into agents.

## Provider Selection Matrix

| Experiment Tier | Recommended Provider | Preset Key | Native CoT Visible? | Best Use Case |
| :--- | :--- | :--- | :--- | :--- |
| **Small / Rapid Prototyping** | **Google AI Studio (Gemini)** | `google_ai_studio` | Yes (`<thought>` via `include_thoughts: true`) | Fast, low-cost 2–4 agent games (PD, Chicken, Volunteer's Dilemma, pilot debugging) |
| **Cross-Model Research Papers** | **OpenRouter** | `openrouter` | Yes (`reasoning` / `reasoning_details` on DeepSeek-R1, Qwen3, Claude, Gemini) | Mixing heterogeneous model families per agent + exact `usage.cost` tracking |
| **Large Global Public Goods / World Models** | **NVIDIA NIM** (Cloud or Self-Hosted) | `nvidia_nim` | Yes (`reasoning_content`) | Multi-key parallel NIM quotas (`NVIDIA_API_KEY_1..4`) or dedicated NIM containers |
| **Many Agents (`N >= 8`) / Frozen Weights** | **NVIDIA Brev GPU (vLLM / SGLang)** | `vllm` | Yes (`<think>` / `reasoning_content`) | High continuous-batching throughput on rented H100/H200/L40S with zero per-token fees |
| **Offline / Free Local Dev** | **Ollama / llama.cpp** | `openai_compatible` | Yes (`<think>`) | Single-GPU local 14B tests (`max_concurrency: 1`, proxy bypass) |

## Detailed Provider References

- [Google AI Studio (Gemini) Setup & Thinking Config](./references/google_ai_studio.md)
- [OpenRouter, NVIDIA NIM & Brev GPU (vLLM/SGLang) Guide](./references/openrouter_nim_brev.md)

## Procedure: Adding a New Provider Preset or Reasoning Dialect

1. **Add preset metadata** in `_PROVIDER_PRESETS` inside `src/fishing_sim/config/workflow_loader.py` (`default_base_url`, `default_api_key_env`, `fallback_api_key_envs`, `default_model`, `default_reasoning_dialect`, `require_api_key_on_default_host`).
2. **Add a dialect adapter** (only if payload shape differs from `nim`, `openrouter`, `openai`, `gemini`, `chat_template`, or `none`) in `_REASONING_ADAPTERS` inside `src/fishing_sim/llm/openai_compat.py`.
3. **Verify CoT extraction** in `src/fishing_sim/llm/base.py`: ensure `extract_reasoning_text()` or `split_think_tags()` captures both normal and `finish_reason="length"` truncated thinking output.
4. **Update CLI choices** in `src/fishing_sim/cli.py` (`--provider`) and `.env.example`.
5. **Write offline `httpx.MockTransport` tests** in `tests/test_provider_agnostic.py` verifying headers, request payload, repair step (`enable_thinking_override=False`), missing-key guard, and thinking extraction.
