"""Tests for provider-agnostic LLM client dialects, scenario overrides, and cost logging."""

from __future__ import annotations

import asyncio
from dataclasses import replace
import json
from pathlib import Path

import httpx
import pytest

from fishing_sim.cli import main
from fishing_sim.config.workflow_loader import A2AConfig, AgentProfileConfig, AgentWorkflowConfig, LLMConfig, load_scenario
from fishing_sim.llm.base import LLMMessage, LLMResponse, split_think_tags
from fishing_sim.llm.openai_compat import LLMClientError, OpenAICompatLLMClient
from fishing_sim.sim.runner import SimulationRunner


def test_openrouter_reasoning_budget_effort_disable_cost_and_details(monkeypatch) -> None:
    captured_payloads: list[dict] = []
    captured_headers: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        captured_payloads.append(json.loads(request.content.decode("utf-8")))
        captured_headers.append(dict(request.headers))
        return httpx.Response(
            200,
            json={
                "model": "deepseek/deepseek-r1-0528",
                "provider": "DeepInfra",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": '{"thought": "Hold pool", "action": "pass", "action_input": {}}',
                            "reasoning_details": [
                                {"type": "reasoning.summary", "summary": "Assessed pool margin."},
                                {"type": "reasoning.text", "text": "Step-by-step MSY math."},
                            ],
                        },
                    }
                ],
                "usage": {
                    "prompt_tokens": 110,
                    "completion_tokens": 60,
                    "completion_tokens_details": {"reasoning_tokens": 35},
                    "cost": 0.00125,
                },
            },
        )

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-key")
    cfg = LLMConfig(
        provider="openrouter",
        model="deepseek/deepseek-r1-0528",
        reasoning_budget=8192,
        negotiation_reasoning_budget=2048,
        max_tokens=16384,
        provider_preferences={"order": ["deepinfra", "together"], "allow_fallbacks": True},
        extra_headers={"X-Title": "fishing-sim-test"},
    )
    async_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = OpenAICompatLLMClient(cfg, client=async_client)

    resp_full = asyncio.run(client.complete([LLMMessage(role="user", content="harvest")]))
    resp_neg = asyncio.run(
        client.complete([LLMMessage(role="user", content="negotiate")], reasoning_budget_override=2048)
    )
    asyncio.run(client.complete([LLMMessage(role="user", content="repair")], enable_thinking_override=False))
    asyncio.run(async_client.aclose())

    assert captured_headers[0]["authorization"] == "Bearer sk-or-test-key"
    assert captured_headers[0]["x-title"] == "fishing-sim-test"
    assert captured_payloads[0]["reasoning"] == {"max_tokens": 8192, "exclude": False}
    assert captured_payloads[0]["provider"] == {"order": ["deepinfra", "together"], "allow_fallbacks": True}
    assert "reasoning_effort" not in captured_payloads[0]
    assert captured_payloads[1]["reasoning"] == {"max_tokens": 2048, "exclude": False}
    assert captured_payloads[2]["reasoning"] == {"enabled": False}

    assert "Assessed pool margin." in resp_full.raw_thinking
    assert "Step-by-step MSY math." in resp_full.raw_thinking
    assert resp_full.cost_usd == pytest.approx(0.00125)
    assert resp_full.served_by_provider == "DeepInfra"
    assert resp_neg.reasoning_tokens == 35

    # Also test OpenRouter effort mode (when reasoning_budget is omitted).
    effort_cfg = LLMConfig(provider="openrouter", model="openai/o4-mini", reasoning_effort="high")
    effort_client = OpenAICompatLLMClient(effort_cfg, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    asyncio.run(effort_client.complete([LLMMessage(role="user", content="effort test")]))
    asyncio.run(effort_client._http.aclose())
    assert captured_payloads[-1]["reasoning"] == {"effort": "high", "exclude": False}
    assert "max_tokens" not in captured_payloads[-1]["reasoning"]


def test_openrouter_rejects_conflicting_budget_and_effort() -> None:
    with pytest.raises(ValueError, match="either reasoning_effort or reasoning_budget"):
        LLMConfig(provider="openrouter", reasoning_budget=4096, reasoning_effort="high", max_tokens=16384)


def test_openai_and_vllm_brev_dialects_and_missing_key_guard(monkeypatch) -> None:
    captured_payloads: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        captured_payloads.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "model": captured_payloads[-1]["model"],
                "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": '{"thought":"ok","action":"pass","action_input":{}}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    # OpenAI preset uses max_completion_tokens, omits null temperature/top_p, and steps effort down on repair.
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-test")
    openai_cfg = LLMConfig(
        provider="openai",
        model="o4-mini",
        reasoning_effort="high",
        temperature=None,
        top_p=None,
        max_tokens=8192,
    )
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    openai_client = OpenAICompatLLMClient(openai_cfg, client=http)
    asyncio.run(openai_client.complete([LLMMessage(role="user", content="hi")]))
    asyncio.run(openai_client.complete([LLMMessage(role="user", content="repair")], enable_thinking_override=False))

    assert captured_payloads[0]["max_completion_tokens"] == 8192
    assert "max_tokens" not in captured_payloads[0]
    assert "temperature" not in captured_payloads[0]
    assert "top_p" not in captured_payloads[0]
    assert captured_payloads[0]["reasoning_effort"] == "high"
    assert captured_payloads[1]["reasoning_effort"] == "low"

    # Brev/vLLM preset uses chat_template_kwargs without NIM-only reasoning_budget and does not require API key.
    monkeypatch.setenv("BREV_LLM_BASE_URL", "http://10.0.0.8:8000/v1")
    monkeypatch.setenv("BREV_LLM_MODEL", "Qwen/Qwen3-32B-FP8")
    monkeypatch.delenv("VLLM_API_KEY", raising=False)
    vllm_cfg = LLMConfig(
        provider="vllm",
        base_url_env="BREV_LLM_BASE_URL",
        model_env="BREV_LLM_MODEL",
        enable_thinking=True,
        extra_body={"seed": 7},
    )
    assert vllm_cfg.requires_api_key() is False
    vllm_client = OpenAICompatLLMClient(vllm_cfg, client=http)
    asyncio.run(vllm_client.complete([LLMMessage(role="user", content="brev")]))
    asyncio.run(http.aclose())

    assert captured_payloads[2]["model"] == "Qwen/Qwen3-32B-FP8"
    assert captured_payloads[2]["chat_template_kwargs"] == {"enable_thinking": True}
    assert "reasoning_budget" not in captured_payloads[2]
    assert captured_payloads[2]["seed"] == 7

    # Missing key on hosted OpenRouter fails cleanly before issuing HTTP request.
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    bad_or = OpenAICompatLLMClient(LLMConfig(provider="openrouter"))
    with pytest.raises(LLMClientError, match="OPENROUTER_API_KEY"):
        asyncio.run(bad_or.complete([LLMMessage(role="user", content="hi")]))
    asyncio.run(bad_or.close())


def test_heterogeneous_openrouter_and_brev_scenarios_load_cleanly(monkeypatch) -> None:
    sc = load_scenario("configs/scenarios/heterogeneous_openrouter.yaml")
    by_id = {wf.agent.id: wf for wf in sc.agent_workflows}

    assert sc.seasons == 10
    assert by_id["fisher_1"].llm.model == "deepseek/deepseek-r1-0528"
    assert by_id["fisher_1"].llm.reasoning_budget == 16384
    assert by_id["fisher_2"].llm.model == "anthropic/claude-sonnet-4"
    assert by_id["fisher_3"].llm.model == "google/gemini-2.5-pro"
    assert by_id["fisher_3"].llm.reasoning_effort == "high"
    assert by_id["fisher_3"].llm.reasoning_budget is None
    assert by_id["fisher_4"].llm.model == "openai/o4-mini"
    assert by_id["fisher_4"].llm.temperature is None

    monkeypatch.setenv("BREV_LLM_BASE_URL", "https://my-pod.brevlab.com/v1")
    monkeypatch.setenv("BREV_LLM_MODEL", "Qwen/Qwen3-235B")
    brev = load_scenario("configs/scenarios/sustainable_brev_vllm.yaml")
    for wf in brev.agent_workflows:
        assert wf.llm.provider == "vllm"
        assert wf.llm.resolve_base_url() == "https://my-pod.brevlab.com/v1"
        assert wf.llm.resolve_model() == "Qwen/Qwen3-235B"
        assert wf.llm.resolve_reasoning_dialect() == "chat_template"
        assert wf.llm.reasoning_budget is None


def test_cli_provider_and_base_url_override_order(tmp_path: Path) -> None:
    sc = load_scenario(
        "configs/scenarios/sustainable_nim.yaml",
        provider_override="openrouter",
        llm_override={"base_url": "https://custom-router.example/v1", "model": "qwen/qwen3-32b", "reasoning_effort": "medium"},
    )
    for wf in sc.agent_workflows:
        assert wf.llm.provider == "openrouter"
        assert wf.llm.resolve_base_url() == "https://custom-router.example/v1"
        assert wf.llm.resolve_model() == "qwen/qwen3-32b"
        assert wf.llm.reasoning_effort == "medium"
        assert wf.llm.reasoning_budget is None
        assert wf.llm.api_key_env == "OPENROUTER_API_KEY"

    exit_code = main(
        [
            "run",
            "--scenario",
            "configs/scenarios/heterogeneous_openrouter.yaml",
            "--seasons",
            "2",
            "--mock",
            "--runs-dir",
            str(tmp_path),
            "--quiet",
        ]
    )
    assert exit_code == 0


def test_runner_aggregates_cost_and_keys_semaphores_by_api_key(tmp_path: Path, monkeypatch) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        user_blob = body["messages"][-1]["content"]
        belief_json = '{"expected_total_peer_catch": 6, "projected_pool_after_season": 28, "peer_compliance_prob": 0.8}'
        if '"phase":"decide_harvest"' in user_blob:
            content = f'{{"thought": "Catch 2", "belief": {belief_json}, "action": "commit_harvest", "action_input": {{"fish_taken": 2}}}}'
        else:
            content = f'{{"thought": "Pass", "belief": {belief_json}, "action": "pass", "action_input": {{}}}}'
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "provider": "Together",
                "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": content, "reasoning": "CoT ok"}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 25, "cost": 0.002},
            },
        )

    sc = load_scenario("configs/scenarios/sustainable_openrouter.yaml")
    sc = replace(sc, seasons=1, max_negotiation_rounds=1)
    runner = SimulationRunner(sc, runs_dir=tmp_path, use_mock_llm=True, printer=lambda _: None)

    # Confirm distinct API key envs get separate semaphores on same host while shared keys share semaphore.
    nim_conc = load_scenario("configs/scenarios/sustainable_nim.yaml", llm_override={"max_concurrency": 1})
    nim_runner = SimulationRunner(nim_conc, runs_dir=tmp_path, use_mock_llm=False, printer=lambda _: None)
    assert len(nim_runner._endpoint_semaphores) == 4
    or_runner = SimulationRunner(sc, runs_dir=tmp_path, use_mock_llm=False, printer=lambda _: None)
    assert len(or_runner._endpoint_semaphores) == 1

    async def _close_http() -> None:
        await asyncio.gather(
            *(c.aclose() for c in nim_runner._http_clients.values()),
            *(c.aclose() for c in or_runner._http_clients.values()),
        )

    asyncio.run(_close_http())

    # Replace runner LLM clients with OpenAICompatLLMClient over MockTransport to test live trace/cost aggregation.
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-key")
    mock_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    for wf in sc.agent_workflows:
        runner.transport._endpoints[wf.agent.id]._llm = OpenAICompatLLMClient(wf.llm, client=mock_http)

    summary = asyncio.run(runner.run())
    asyncio.run(mock_http.aclose())

    # 1 negotiation round (4 calls) + 1 harvest round (4 calls) = 8 calls * $0.002 = $0.016
    assert summary.total_cost_usd == pytest.approx(0.016)
    report_text = summary.report_path.read_text(encoding="utf-8")
    assert "## LLM Usage & Cost" in report_text
    assert "$0.0040" in report_text
    f1_trace = json.loads((summary.run_dir / "agents" / "fisher_1_traces.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert f1_trace["cost_usd"] == pytest.approx(0.002)
    assert f1_trace["served_by_provider"] == "Together"


def test_google_ai_studio_thinking_config_thought_tags_and_deep_merge(monkeypatch) -> None:
    captured_payloads: list[dict] = []
    captured_headers: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        captured_payloads.append(json.loads(request.content.decode("utf-8")))
        captured_headers.append(dict(request.headers))
        return httpx.Response(
            200,
            json={
                "model": "gemini-2.5-flash",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": '<thought>Checking logistic growth curve for K=32.</thought>{"thought": "Take 3 fish", "action": "commit_harvest", "action_input": {"fish_taken": 3}}',
                        },
                    }
                ],
                "usage": {
                    "prompt_tokens": 90,
                    "completion_tokens": 40,
                    "completion_tokens_details": {"reasoning_tokens": 22},
                },
            },
        )

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("GOOGLE_API_KEY", "g-fallback-key")

    cfg = LLMConfig(
        provider="google_ai_studio",
        model="gemini-2.5-flash",
        reasoning_budget=4096,
        negotiation_reasoning_budget=1024,
        max_tokens=16384,
        extra_body={"google": {"cached_content": "cache_123"}},
    )
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = OpenAICompatLLMClient(cfg, client=http)

    resp = asyncio.run(client.complete([LLMMessage(role="user", content="decide")]))
    asyncio.run(client.complete([LLMMessage(role="user", content="repair")], enable_thinking_override=False))
    asyncio.run(http.aclose())

    assert captured_headers[0]["authorization"] == "Bearer g-fallback-key"
    assert "google" not in captured_payloads[0]
    assert captured_payloads[0]["extra_body"] == {
        "google": {
            "thinking_config": {"include_thoughts": True, "thinking_budget": 4096},
            "cached_content": "cache_123",
        }
    }
    assert captured_payloads[1]["extra_body"]["google"]["thinking_config"] == {
        "include_thoughts": False,
        "thinking_budget": 256,
    }
    assert resp.raw_thinking == "Checking logistic growth curve for K=32."
    assert resp.parsed_json == {"thought": "Take 3 fish", "action": "commit_harvest", "action_input": {"fish_taken": 3}}

    # Scenario file loads cleanly for google_ai_studio (Gemini 3.5+ reasoning_effort -> thinking_level).
    sc = load_scenario("configs/scenarios/sustainable_google_ai_studio.yaml")
    assert all(wf.llm.provider == "google_ai_studio" for wf in sc.agent_workflows)
    assert all(wf.llm.model == "gemini-3.5-flash-lite" for wf in sc.agent_workflows)
    assert all(wf.llm.reasoning_effort == "medium" for wf in sc.agent_workflows)
    assert all(wf.llm.reasoning_budget is None for wf in sc.agent_workflows)
    assert all(wf.llm.negotiation_reasoning_budget is None for wf in sc.agent_workflows)
    assert all(wf.llm.resolve_reasoning_dialect() == "gemini" for wf in sc.agent_workflows)

    effort_client = OpenAICompatLLMClient(sc.agent_workflows[0].llm)
    primary_payload = effort_client.build_payload([LLMMessage(role="user", content="decide")])
    repair_payload = effort_client.build_payload(
        [LLMMessage(role="user", content="repair")],
        enable_thinking_override=False,
    )
    asyncio.run(effort_client.close())
    assert "google" not in primary_payload
    assert "reasoning_effort" not in primary_payload
    assert primary_payload["extra_body"] == {
        "google": {"thinking_config": {"include_thoughts": True, "thinking_level": "medium"}}
    }
    assert repair_payload["extra_body"] == {
        "google": {"thinking_config": {"include_thoughts": False, "thinking_level": "low"}}
    }


def test_split_think_tags_handles_unclosed_truncated_blocks() -> None:
    cleaned, thoughts = split_think_tags("<thought>Halfway through calculating MSY when max_tokens hit")
    assert cleaned == ""
    assert thoughts == "Halfway through calculating MSY when max_tokens hit"

    cleaned2, thoughts2 = split_think_tags("Prefix <think>Truncated reasoning tail")
    assert cleaned2 == "Prefix"
    assert thoughts2 == "Truncated reasoning tail"


def test_malformed_non_dict_action_input_triggers_repair_instead_of_crashing() -> None:
    from fishing_sim.agents.fisher import IsolatedFisherAgent

    class _BadActionInputLLM:
        def __init__(self) -> None:
            self.calls = 0

        async def complete(
            self,
            messages: list[LLMMessage],
            *,
            enable_thinking_override: bool | None = None,
            reasoning_budget_override: int | None = None,
            max_tokens_override: int | None = None,
        ) -> LLMResponse:
            self.calls += 1
            if enable_thinking_override is False:
                good = {"thought": "Fixed message format", "action": "post_message", "action_input": {"text": "Let us cap at 3."}}
                return LLMResponse(content=json.dumps(good), raw_thinking="", parsed_json=good, model="stub", finish_reason="stop")
            bad = {"thought": "Proposing cap", "action": "post_message", "action_input": "Let us cap at 3."}
            return LLMResponse(content=json.dumps(bad), raw_thinking="Thinking about cap.", parsed_json=bad, model="stub", finish_reason="stop")

    wf = AgentWorkflowConfig(
        agent=AgentProfileConfig(id="f1", name="F1"),
        llm=LLMConfig(provider="google_ai_studio", reasoning_budget=2048, max_tokens=8192),
        a2a=A2AConfig(),
        source_path=Path("dummy.yaml"),
    )
    stub = _BadActionInputLLM()
    agent = IsolatedFisherAgent(
        workflow=wf,
        llm_client=stub,
        carrying_capacity=32,
        growth_rate=0.5,
        collapse_threshold=0,
        num_agents=4,
        framing="sustainable",
    )
    resp = asyncio.run(
        agent.handle_task(
            {
                "jsonrpc": "2.0",
                "id": "req1",
                "method": "tasks/send",
                "params": {
                    "id": "t1",
                    "sessionId": "s1",
                    "message": {
                        "role": "user",
                        "parts": [{"kind": "data", "data": {"task_type": "negotiate_turn", "season": 1, "fish_pool": 32}}],
                    },
                },
            }
        )
    )
    assert stub.calls == 2
    assert resp["result"]["artifacts"][0]["parts"][-1]["data"] == {
        "action": "post_message",
        "action_input": {"text": "Let us cap at 3."},
    }


def test_runner_context_manager_and_float_retry_after_non_json_recovery(tmp_path: Path, monkeypatch) -> None:
    attempts = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "0.0"}, text="busy")
        if attempts == 2:
            return httpx.Response(200, text="<html>proxy hiccup</html>")
        return httpx.Response(
            200,
            json={
                "model": "gemini-2.5-flash",
                "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": '{"thought":"ok","action":"pass","action_input":{}}'}}],
            },
        )

    monkeypatch.setenv("GEMINI_API_KEY", "g-test")
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = OpenAICompatLLMClient(LLMConfig(provider="google_ai_studio", max_retries=3), client=http)
    resp = asyncio.run(client.complete([LLMMessage(role="user", content="ping")]))
    asyncio.run(http.aclose())
    assert attempts == 3
    assert resp.parsed_json["action"] == "pass"

    sc = load_scenario("configs/scenarios/sustainable_google_ai_studio.yaml")

    async def _run_ctx() -> int:
        async with SimulationRunner(sc, runs_dir=tmp_path, use_mock_llm=False, printer=lambda _: None) as r:
            return len(r._http_clients)

    assert asyncio.run(_run_ctx()) >= 1

