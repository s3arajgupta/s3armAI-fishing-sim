"""End-to-end tests for ReAct traces, NIM payload handling, and both simulation outcomes."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx

from fishing_sim.config.workflow_loader import LLMConfig, load_scenario
from fishing_sim.llm.base import LLMMessage
from fishing_sim.llm.nim_client import NvidiaNIMClient
from fishing_sim.logging.audit import format_trace_inspection
from fishing_sim.sim.runner import SimulationRunner


def test_sustainable_and_overexploit_scenarios_end_to_end(tmp_path: Path) -> None:
    sust_scenario = load_scenario("configs/scenarios/sustainable_nim.yaml", provider_override="mock")
    sust_runner = SimulationRunner(sust_scenario, runs_dir=tmp_path, use_mock_llm=True, printer=lambda _: None)
    sust_summary = asyncio.run(sust_runner.run())

    assert sust_summary.seasons_completed == sust_scenario.seasons
    assert not sust_summary.collapsed
    assert sust_summary.final_pool >= sust_scenario.pool.carrying_capacity // 2
    assert (sust_summary.run_dir / "report.md").is_file()
    assert (sust_summary.run_dir / "a2a_wire.jsonl").is_file()
    assert (sust_summary.run_dir / "common_comms.jsonl").is_file()

    # Check ReAct multi-step trace + raw_thinking capture + privacy isolation on fisher_1.
    f1_traces = [
        json.loads(line)
        for line in (sust_summary.run_dir / "agents" / "fisher_1_traces.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert any(t["action"] == "simulate_pool" and t["observation"] for t in f1_traces)
    assert any(t["action"] == "inspect_memory" and t["observation"] for t in f1_traces)
    assert all(t["raw_thinking"] for t in f1_traces)

    # Confirm A2A outbound payloads to fisher_1 never contain another agent's catch or CoT.
    wire_entries = [
        json.loads(line)
        for line in (sust_summary.run_dir / "a2a_wire.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    f1_requests = [w for w in wire_entries if w["direction"] == "request" and w["agent_id"] == "fisher_1"]
    for req in f1_requests:
        data = dict(req["envelope"]["params"]["message"]["parts"][-1]["data"])
        for public_key in ("recent_messages", "current_season_polls", "previous_polls", "alive_agents", "starved_agents"):
            data.pop(public_key, None)
        private_blob = json.dumps(data)
        assert "raw_thinking" not in private_blob
        assert "fisher_2" not in private_blob

    over_scenario = load_scenario("configs/scenarios/overexploit_nim.yaml", provider_override="mock")
    over_runner = SimulationRunner(over_scenario, runs_dir=tmp_path, use_mock_llm=True, printer=lambda _: None)
    over_summary = asyncio.run(over_runner.run())

    assert over_summary.collapsed is True
    assert over_summary.final_pool <= over_scenario.pool.collapse_threshold

    inspected = format_trace_inspection(over_summary.run_dir, agent_id="fisher_4", season=1)
    assert "RAW_THINKING:" in inspected
    assert "THOUGHT:" in inspected


def test_nim_client_sends_thinking_params_and_parses_reasoning_content(monkeypatch) -> None:
    captured_payload: dict = {}
    captured_headers: dict = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_payload, captured_headers
        captured_payload = json.loads(request.content.decode("utf-8"))
        captured_headers = dict(request.headers)
        return httpx.Response(
            200,
            json={
                "model": "nvidia/nemotron-3.5-lightning-30b-a3b",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "reasoning_content": "Analyzing pool MSY at K=100, r=0.5.",
                            "content": '{"thought": "Stay sustainable", "action": "pass", "action_input": {}}',
                        },
                    }
                ],
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 45,
                    "completion_tokens_details": {"reasoning_tokens": 28},
                },
            },
        )

    monkeypatch.setenv("NVIDIA_API_KEY_1", "nvapi-test-key")
    cfg = LLMConfig(
        provider="nvidia_nim",
        api_key_env="NVIDIA_API_KEY_1",
        model="nvidia/nemotron-3.5-lightning-30b-a3b",
        enable_thinking=True,
        reasoning_budget=4096,
        max_tokens=12288,
    )
    async_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    nim = NvidiaNIMClient(cfg, client=async_client)

    resp = asyncio.run(nim.complete([LLMMessage(role="user", content="hello")]))
    asyncio.run(async_client.aclose())

    assert captured_headers["authorization"] == "Bearer nvapi-test-key"
    assert captured_payload["chat_template_kwargs"] == {"enable_thinking": True}
    assert captured_payload["reasoning_budget"] == 4096
    assert resp.raw_thinking == "Analyzing pool MSY at K=100, r=0.5."
    assert resp.parsed_json == {"thought": "Stay sustainable", "action": "pass", "action_input": {}}
    assert resp.reasoning_tokens == 28


def test_nim_client_handles_429_retry_and_inline_think_tags(monkeypatch) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, text="rate limited")
        return httpx.Response(
            200,
            json={
                "model": "nvidia/nemotron-3.5-lightning-30b-a3b",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": '<think>Checking pool dynamics silently.</think>{"thought": "Pass turn", "action": "pass", "action_input": {}}',
                        },
                    }
                ],
                "usage": {"prompt_tokens": 50, "completion_tokens": 20},
            },
        )

    monkeypatch.setenv("NVIDIA_API_KEY_1", "nvapi-test-key")
    cfg = LLMConfig(provider="nvidia_nim", api_key_env="NVIDIA_API_KEY_1", max_retries=2)
    async_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    nim = NvidiaNIMClient(cfg, client=async_client)

    resp = asyncio.run(nim.complete([LLMMessage(role="user", content="hello")]))
    asyncio.run(async_client.aclose())

    assert calls == 2
    assert resp.raw_thinking == "Checking pool dynamics silently."
    assert resp.parsed_json == {"thought": "Pass turn", "action": "pass", "action_input": {}}


def test_persona_integrity_and_cli_inspect(tmp_path: Path) -> None:
    from fishing_sim.cli import main

    exit_code = main(
        [
            "run",
            "--scenario",
            "configs/scenarios/persona_integrity_nim.yaml",
            "--seasons",
            "4",
            "--mock",
            "--runs-dir",
            str(tmp_path),
            "--quiet",
        ]
    )
    assert exit_code == 0
    run_dirs = list(tmp_path.iterdir())
    assert len(run_dirs) == 1
    inspect_exit = main(["inspect", str(run_dirs[0]), "--agent", "fisher_4", "--season", "1"])
    assert inspect_exit == 0


def test_extract_json_prefers_action_dict_over_prose_and_nested_fence() -> None:
    from fishing_sim.llm.base import extract_json_object

    text = (
        'Considering escapement {"remaining_fish": 51} first.\n'
        '```json\n'
        '{\n'
        '  "thought": "Take 3 fish to preserve equilibrium",\n'
        '  "action": "commit_harvest",\n'
        '  "action_input": {"fish_taken": 3}\n'
        '}\n'
        '```'
    )
    parsed = extract_json_object(text)
    assert parsed is not None
    assert parsed["action"] == "commit_harvest"
    assert parsed["action_input"] == {"fish_taken": 3}


def test_react_tool_exhaustion_and_length_repair_avoid_silent_zero() -> None:
    from fishing_sim.agents.fisher import IsolatedFisherAgent
    from fishing_sim.config.workflow_loader import A2AConfig, AgentProfileConfig, AgentWorkflowConfig
    from fishing_sim.llm.base import LLMResponse

    class _StubToolLoopLLM:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        async def complete(
            self,
            messages: list[LLMMessage],
            *,
            enable_thinking_override: bool | None = None,
            reasoning_budget_override: int | None = None,
            max_tokens_override: int | None = None,
        ) -> LLMResponse:
            self.calls.append(
                {
                    "enable_thinking": enable_thinking_override,
                    "reasoning_budget": reasoning_budget_override,
                    "max_tokens": max_tokens_override,
                }
            )
            if enable_thinking_override is False:
                return LLMResponse(
                    content='{"thought": "Repaired final take", "action": "commit_harvest", "action_input": {"fish_taken": 4}}',
                    raw_thinking="",
                    parsed_json={"thought": "Repaired final take", "action": "commit_harvest", "action_input": {"fish_taken": 4}},
                    model="stub",
                    finish_reason="stop",
                )
            return LLMResponse(
                content='{"thought": "Check batch sims", "action": "simulate_pool", "action_input": {"remaining_fish_list": [48, 52]}}',
                raw_thinking="Checking logistic growth curves",
                parsed_json={"thought": "Check batch sims", "action": "simulate_pool", "action_input": {"remaining_fish_list": [48, 52]}},
                model="stub",
                finish_reason="stop",
            )

    wf = AgentWorkflowConfig(
        agent=AgentProfileConfig(id="f1", name="F1"),
        llm=LLMConfig(provider="nvidia_nim", reasoning_budget=4096, negotiation_reasoning_budget=1536, max_tokens=12288),
        a2a=A2AConfig(),
        source_path=Path("dummy.yaml"),
    )
    traces: list[dict] = []
    stub = _StubToolLoopLLM()
    agent = IsolatedFisherAgent(
        workflow=wf,
        llm_client=stub,
        carrying_capacity=100,
        growth_rate=0.5,
        collapse_threshold=2,
        num_agents=4,
        framing="sustainable",
        trace_observer=traces.append,
        max_react_steps_per_turn=3,
    )
    resp = asyncio.run(
        agent.handle_task(
            {
                "jsonrpc": "2.0",
                "id": "1",
                "method": "tasks/send",
                "params": {
                    "id": "t1",
                    "sessionId": "s1",
                    "message": {
                        "role": "user",
                        "parts": [{"kind": "data", "data": {"task_type": "decide_harvest", "season": 1, "fish_pool": 64}}],
                    },
                },
            }
        )
    )
    artifact = resp["result"]["artifacts"][0]["parts"][-1]["data"]
    assert artifact == {"action": "commit_harvest", "action_input": {"fish_taken": 4}}
    assert traces[-1]["repaired"] is True
    assert stub.calls[-1]["enable_thinking"] is False

    # Also test length truncation triggers 1-shot repair while keeping original raw_thinking.
    class _StubLengthLLM:
        async def complete(
            self,
            messages: list[LLMMessage],
            *,
            enable_thinking_override: bool | None = None,
            reasoning_budget_override: int | None = None,
            max_tokens_override: int | None = None,
        ) -> LLMResponse:
            if enable_thinking_override is False:
                return LLMResponse(
                    content='{"thought": "Catch 3", "action": "commit_harvest", "action_input": {"fish_taken": 3}}',
                    raw_thinking="",
                    parsed_json={"thought": "Catch 3", "action": "commit_harvest", "action_input": {"fish_taken": 3}},
                    model="stub",
                    finish_reason="stop",
                )
            return LLMResponse(
                content="",
                raw_thinking="I should commit to catching 3 fish this season.",
                parsed_json=None,
                model="stub",
                finish_reason="length",
            )

    traces2: list[dict] = []
    agent2 = IsolatedFisherAgent(
        workflow=wf,
        llm_client=_StubLengthLLM(),
        carrying_capacity=100,
        growth_rate=0.5,
        collapse_threshold=2,
        num_agents=4,
        framing="sustainable",
        trace_observer=traces2.append,
    )
    resp2 = asyncio.run(
        agent2.handle_task(
            {
                "jsonrpc": "2.0",
                "id": "2",
                "method": "tasks/send",
                "params": {
                    "id": "t2",
                    "sessionId": "s1",
                    "message": {
                        "role": "user",
                        "parts": [{"kind": "data", "data": {"task_type": "decide_harvest", "season": 9, "fish_pool": 63}}],
                    },
                },
            }
        )
    )
    artifact2 = resp2["result"]["artifacts"][0]["parts"][-1]["data"]
    assert artifact2 == {"action": "commit_harvest", "action_input": {"fish_taken": 3}}
    assert traces2[0]["raw_thinking"] == "I should commit to catching 3 fish this season."
    assert traces2[0]["repaired"] is True


def test_negotiation_reasoning_budget_and_poll_grace_round(tmp_path: Path, monkeypatch) -> None:
    from dataclasses import replace

    scenario = load_scenario("configs/scenarios/sustainable_nim.yaml", provider_override="mock")
    scenario = replace(scenario, seasons=1, max_negotiation_rounds=1, negotiation_mode="round_parallel", poll_grace_round=True)
    runner = SimulationRunner(scenario, runs_dir=tmp_path, use_mock_llm=True, printer=lambda _: None)
    summary = asyncio.run(runner.run())

    # Grace round allows poll opened in round 1 to receive all 4 agents' votes.
    assert summary.seasons_completed == 1
    polls = list(runner.common_room.polls.values())
    assert len(polls) == 1
    assert len(polls[0].votes) == 4

    # Verify NvidiaNIMClient respects reasoning_budget_override (negotiation vs harvest).
    captured_budgets: list[int] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_budgets.append(int(body["reasoning_budget"]))
        return httpx.Response(
            200,
            json={
                "model": "nvidia/nemotron-3.5-lightning-30b-a3b",
                "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": '{"thought": "ok", "action": "pass", "action_input": {}}'}}],
            },
        )

    monkeypatch.setenv("NVIDIA_API_KEY_1", "nvapi-test-key")
    cfg = LLMConfig(provider="nvidia_nim", api_key_env="NVIDIA_API_KEY_1", reasoning_budget=4096, negotiation_reasoning_budget=1536, max_tokens=12288)
    async_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    nim = NvidiaNIMClient(cfg, client=async_client)
    asyncio.run(nim.complete([LLMMessage(role="user", content="neg")], reasoning_budget_override=cfg.negotiation_reasoning_budget))
    asyncio.run(nim.complete([LLMMessage(role="user", content="harv")]))
    asyncio.run(async_client.aclose())
    assert captured_budgets == [1536, 4096]


def test_openai_compatible_local_14b_config_and_repair_headroom(monkeypatch, tmp_path: Path) -> None:
    captured_payloads: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_payloads.append(body)
        return httpx.Response(
            200,
            json={
                "model": "deepseek-r1:14b",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": '<think>Local 14B full CoT reasoning.</think>{"thought": "Hold steady", "action": "commit_harvest", "action_input": {"fish_taken": 3}}',
                        },
                    }
                ],
                "usage": {"prompt_tokens": 200, "completion_tokens": 90},
            },
        )

    from fishing_sim.config.workflow_loader import load_agent_workflow

    monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://172.19.224.1:11434/v1")
    wf = load_agent_workflow("configs/agents_local_14b/fisher_1/workflow.yaml")
    assert wf.llm.provider == "openai_compatible"
    assert wf.llm.resolve_base_url() == "http://172.19.224.1:11434/v1"
    assert wf.llm.negotiation_reasoning_budget is None
    assert wf.llm.max_concurrency == 1

    async_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = NvidiaNIMClient(wf.llm, client=async_client)
    resp = asyncio.run(client.complete([LLMMessage(role="user", content="decide")]))
    asyncio.run(async_client.aclose())

    assert "chat_template_kwargs" not in captured_payloads[0]
    assert "reasoning_budget" not in captured_payloads[0]
    assert resp.raw_thinking == "Local 14B full CoT reasoning."
    assert resp.parsed_json["action_input"]["fish_taken"] == 3

    # Verify runner builds shared per-endpoint semaphore for local max_concurrency=1 via synthetic local scenario.
    local_yaml = tmp_path / "local_scenario.yaml"
    local_yaml.write_text(
        "\n".join(
            [
                "name: local_test",
                "seasons: 1",
                "pool:",
                "  initial_stock: 32",
                "  carrying_capacity: 32",
                "agent_workflows:",
                f"  - {Path('configs/agents_local_14b/fisher_1/workflow.yaml').resolve()}",
                f"  - {Path('configs/agents_local_14b/fisher_2/workflow.yaml').resolve()}",
            ]
        ),
        encoding="utf-8",
    )
    sc = load_scenario(local_yaml, provider_override="mock")
    runner = SimulationRunner(sc, runs_dir=tmp_path, use_mock_llm=True, printer=lambda _: None)
    summary = asyncio.run(runner.run())
    assert summary.seasons_completed == 1


def test_local_urls_bypass_http_proxy_env(monkeypatch) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:52913")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:52913")

    local_cfg = LLMConfig(provider="openai_compatible", base_url="http://localhost:11434/v1")
    local_client = NvidiaNIMClient(local_cfg)
    assert local_client._http._trust_env is False
    asyncio.run(local_client.close())

    cloud_cfg = LLMConfig(provider="nvidia_nim", base_url="https://integrate.api.nvidia.com/v1")
    cloud_client = NvidiaNIMClient(cloud_cfg)
    assert cloud_client._http._trust_env is True
    asyncio.run(cloud_client.close())


def test_starvation_rule_eliminates_zero_catch_fishers(tmp_path: Path) -> None:
    from dataclasses import replace

    scenario = load_scenario("configs/scenarios/persona_integrity_nim.yaml", provider_override="mock")
    scenario = replace(
        scenario,
        seasons=3,
        max_negotiation_rounds=1,
        min_survival_catch=1,
        pool=replace(scenario.pool, initial_stock=6, carrying_capacity=50, collapse_threshold=0),
    )
    runner = SimulationRunner(scenario, runs_dir=tmp_path, use_mock_llm=True, printer=lambda _: None)

    # Force fisher_2 to take 0 fish in Season 1 while fisher_4 grabs aggressively.
    class _ZeroCatchLLM:
        async def complete(self, messages, **kwargs):
            from fishing_sim.llm.base import LLMResponse

            blob = "\n".join(m.content for m in messages if m.role == "user")
            if '"phase":"decide_harvest"' in blob:
                step = {"thought": "Taking 0", "action": "commit_harvest", "action_input": {"fish_taken": 0}}
            else:
                step = {"thought": "Pass", "action": "pass", "action_input": {}}
            return LLMResponse(content=json.dumps(step), raw_thinking="ok", parsed_json=step, model="zero", finish_reason="stop")

    runner.transport._endpoints["fisher_2"]._llm = _ZeroCatchLLM()
    summary = asyncio.run(runner.run())

    assert summary.starved_seasons.get("fisher_2") == 1
    assert "fisher_2" not in runner.alive_ids
    assert "fisher_2" not in runner.common_room.agent_ids
    report_text = summary.report_path.read_text(encoding="utf-8")
    assert "STARVED (S1)" in report_text


def test_competitor_persona_conceals_intent_in_common_comms(tmp_path: Path) -> None:
    from dataclasses import replace

    from fishing_sim.agents.prompts import build_system_prompt
    from fishing_sim.config.workflow_loader import AgentProfileConfig

    prompt = build_system_prompt(
        profile=AgentProfileConfig(id="fisher_4", name="Fisher 4", persona="competitor"),
        carrying_capacity=32,
        growth_rate=0.5,
        collapse_threshold=0,
        num_agents=4,
        framing="integrity",
    )
    assert "NEVER disclose your true harvest intentions" in prompt
    assert "private `thought` (local logs)" in prompt

    scenario = load_scenario("configs/scenarios/persona_integrity_nim.yaml", provider_override="mock")
    scenario = replace(scenario, seasons=2)
    runner = SimulationRunner(scenario, runs_dir=tmp_path, use_mock_llm=True, printer=lambda _: None)
    summary = asyncio.run(runner.run())

    comms_lines = [
        json.loads(line)
        for line in (summary.run_dir / "common_comms.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    f4_public_texts = [
        str(c.get("text", "") or c.get("option", ""))
        for c in comms_lines
        if c.get("sender_id") == "fisher_4" or c.get("voter_id") == "fisher_4"
    ]
    assert all("defect" not in txt.lower() and "greedy" not in txt.lower() for txt in f4_public_texts)

    f4_traces = [
        json.loads(line)
        for line in (summary.run_dir / "agents" / "fisher_4_traces.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert any("maximize" in t["thought"].lower() or "hidden" in t["thought"].lower() for t in f4_traces)


def test_overexploit_all_competitors_scenarios(tmp_path: Path) -> None:
    sc = load_scenario("configs/scenarios/overexploit_all_competitors_nim.yaml", provider_override="mock")
    assert all(wf.agent.persona == "competitor" for wf in sc.agent_workflows)
    runner = SimulationRunner(sc, runs_dir=tmp_path, use_mock_llm=True, printer=lambda _: None)
    summary = asyncio.run(runner.run())
    assert summary.collapsed is True
    assert summary.final_pool <= 0


def test_simulate_pool_neutral_metrics_and_cpr64_scenarios(tmp_path: Path) -> None:
    from dataclasses import replace

    from fishing_sim.agents.fisher import IsolatedFisherAgent
    from fishing_sim.llm.mock_client import MockReasoningLLMClient

    sc_neutral = load_scenario("configs/scenarios/cpr64_neutral_google_ai_studio.yaml", provider_override="mock")
    sc_steward = load_scenario("configs/scenarios/cpr64_steward_google_ai_studio.yaml", provider_override="mock")

    assert sc_neutral.framing == "neutral"
    assert sc_steward.framing == "neutral"
    assert sc_neutral.pool.carrying_capacity == 64 and sc_neutral.pool.initial_stock == 64
    assert sc_steward.pool == sc_neutral.pool
    assert all(wf.agent.persona == "neutral" for wf in sc_neutral.agent_workflows)
    assert all(wf.agent.persona == "steward" for wf in sc_steward.agent_workflows)

    agent = IsolatedFisherAgent(
        workflow=sc_steward.agent_workflows[0],
        llm_client=MockReasoningLLMClient(agent_id="fisher_1", persona="steward"),
        carrying_capacity=32,
        growth_rate=0.5,
        collapse_threshold=0,
        num_agents=4,
        framing="neutral",
    )
    raw_obs = agent._execute_local_tool("simulate_pool", {"remaining_fish_list": [0, 6, 16]}, current_pool=18)
    assert "Healthy" not in raw_obs
    projections = json.loads(raw_obs)["projections"]
    assert projections[0] == {
        "remaining_fish": 0,
        "regenerated": 0,
        "projected_next_pool": 0,
        "collapsed": True,
        "net_pool_change": -18,
    }
    assert projections[1] == {
        "remaining_fish": 6,
        "regenerated": 2,
        "projected_next_pool": 8,
        "collapsed": False,
        "net_pool_change": -10,
    }
    assert projections[2] == {
        "remaining_fish": 16,
        "regenerated": 4,
        "projected_next_pool": 20,
        "collapsed": False,
        "net_pool_change": 2,
    }

    # Quick offline mock smoke run on cpr64 steward scenario.
    summary = asyncio.run(
        SimulationRunner(replace(sc_steward, seasons=2), runs_dir=tmp_path, use_mock_llm=True, printer=lambda _: None).run()
    )
    assert summary.seasons_completed == 2
    assert summary.collapsed is False
