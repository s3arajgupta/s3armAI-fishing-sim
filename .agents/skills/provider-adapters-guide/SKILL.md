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

Select an inference backend or add a new OpenAI-compatible provider dialect cleanly without leaking vendor conditionals into agents or runners.

## Provider Selection Matrix

| Experiment Tier | Recommended Provider | Preset Key | Native CoT Visible? | Best Use Case |
| :--- | :--- | :--- | :--- | :--- |
| **Prototyping & `N=4..11` Studies** | **Google AI Studio (Gemini)** | `google_ai_studio` | Yes (`<thought>` via `include_thoughts: true`) | Fast, low-cost `gemini-3.5-flash-lite`, `gemini-3.8-flash`, `gemini-4-hydrogen` pilots & `N=11` sweeps |
| **Cross-Model Research Papers** | **OpenRouter** | `openrouter` | Yes (`reasoning` / `reasoning_details` on DeepSeek-R1, Qwen3, Claude, Gemini) | Mixing heterogeneous model families + exact `usage.cost` tracking |
| **Large Multi-Key Workloads** | **NVIDIA NIM** (Cloud or Self-Hosted) | `nvidia_nim` | Yes (`reasoning_content`) | Multi-key parallel NIM quotas (`NVIDIA_API_KEY_1..4`) or dedicated NIM containers |
| **High-N (`N >= 12`) / Frozen Weights** | **NVIDIA Brev GPU (vLLM / SGLang)** | `vllm` | Yes (`<think>` / `reasoning_content`) | High continuous-batching throughput on rented GPUs with zero per-token fees |
| **Offline / Local Dev** | **Ollama / llama.cpp** | `openai_compatible` | Yes (`<think>`) | Single-GPU local 14B tests (`max_concurrency: 1`, automatic local proxy bypass) |

## Detailed Provider References

- [Google AI Studio (Gemini) Setup, Thinking Config & Gotchas](./references/google_ai_studio.md)
- [OpenRouter, NVIDIA NIM & Brev GPU (vLLM/SGLang) Guide](./references/openrouter_nim_brev.md)

## Procedure: Adding a New Provider Preset or Reasoning Dialect

1. **Add preset metadata** to `_PROVIDER_PRESETS` in `src/fishing_sim/config/workflow_loader.py` (CLI `--provider` choices in both `fishing-sim` and `agg-sim` derive automatically from `PROVIDER_CHOICES = tuple(_PROVIDER_PRESETS.keys())`).
2. **Add a dialect adapter** (only if payload shape differs from `nim`, `openrouter`, `openai`, `gemini`, `chat_template`, or `none`) to `_REASONING_ADAPTERS` in `src/fishing_sim/llm/openai_compat.py`.
3. **Verify CoT extraction** in `src/fishing_sim/llm/base.py`: ensure `extract_reasoning_text()` or `split_think_tags()` captures both normal and `finish_reason="length"` truncated thinking output.
4. **Update `.env.example`** and write offline `httpx.MockTransport` tests in `tests/test_provider_agnostic.py` verifying headers, payload, 1-shot repair (`enable_thinking_override=False`), missing-key guard, and thinking extraction.
