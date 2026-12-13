"""Tests for adaptive RPM/TPM rate limiting, subjective memory, A2A privacy guard, checkpoints, and sweeps."""

from __future__ import annotations

import asyncio
from dataclasses import replace
import json
from pathlib import Path

import httpx
import pytest

from fishing_sim.a2a.models import AgentCard
from fishing_sim.a2a.transport import A2APrivacyViolationError, InProcessA2ATransport
from fishing_sim.cli import main
from fishing_sim.config.workflow_loader import LLMConfig, load_scenario
from fishing_sim.llm.base import LLMMessage
from fishing_sim.llm.openai_compat import OpenAICompatLLMClient
from fishing_sim.llm.rate_limit import TokenBucketRateLimiter
from fishing_sim.sim.runner import SimulationRunner


def test_rate_limiter_overlooks_429_bursts_and_estimates_token_costs(monkeypatch) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        # Simulate 5 consecutive 429s (> default max_retries=4) before succeeding on call 6.
        if calls <= 5:
            return httpx.Response(429, headers={"Retry-After": "0.0"}, text="quota burst")
        return httpx.Response(
            200,
            json={
                "model": "gemini-2.5-flash",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": '<thought>Wait paid off.</thought>{"thought": "Pass", "action": "pass", "action_input": {}}',
                        },
                    }
                ],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 500},
            },
        )

    monkeypatch.setenv("GEMINI_API_KEY", "g-test-key")
    limiter = TokenBucketRateLimiter(rpm_limit=600.0, tpm_limit=500_000)
    cfg = LLMConfig(
        provider="google_ai_studio",
        model="gemini-2.5-flash",
        max_retries=2,
        rate_limit_retries=6,
        input_cost_per_1m=0.50,
        output_cost_per_1m=2.00,
    )
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = OpenAICompatLLMClient(cfg, client=http, rate_limiter=limiter)
    resp = asyncio.run(client.complete([LLMMessage(role="user", content="hello")]))
    asyncio.run(http.aclose())

    assert calls == 6
    assert limiter.total_429s == 5
    assert resp.parsed_json == {"thought": "Pass", "action": "pass", "action_input": {}}
    assert resp.raw_thinking == "Wait paid off."
    # Estimated cost: (1000 * 0.5 + 500 * 2.0) / 1e6 = 0.0015
    assert resp.cost_usd == pytest.approx(0.0015)


def test_a2a_privacy_firewall_and_wire_log_modes() -> None:
    class _StubEp:
        agent_id = "fisher_1"

        def get_agent_card(self) -> AgentCard:
            return AgentCard(agent_id="fisher_1", name="F1", description="stub", url="a2a://f1")

        async def handle_task(self, rpc_request: dict) -> dict:
            return {
                "jsonrpc": "2.0",
                "id": rpc_request["id"],
                "result": {
                    "id": rpc_request["params"]["id"],
                    "status": {"state": "completed"},
                    "artifacts": [{"parts": [{"kind": "data", "data": {"action": "pass", "action_input": {}}}]}],
                },
            }

    # Privacy guard blocks forbidden private keys before delivery.
    guarded = InProcessA2ATransport(enforce_privacy_guard=True)
    guarded.register(_StubEp())
    for forbidden_payload in (
        {"season": 1, "raw_thinking": "secret"},
        {"season": 1, "nested": {"belief": {"peer_compliance_prob": 0.2}}},
        {"season": 1, "memory_note": "I suspect fisher_2"},
    ):
        with pytest.raises(A2APrivacyViolationError):
            asyncio.run(guarded.send_task("fisher_1", "s1", forbidden_payload))

    # Compact wire mode strips repetitive recent_messages arrays while preserving summary counts.
    compact_wire: list[dict] = []
    compact_tx = InProcessA2ATransport(wire_observer=compact_wire.append, wire_log_mode="compact")
    compact_tx.register(_StubEp())
    asyncio.run(
        compact_tx.send_task(
            "fisher_1",
            "s1",
            {"task_type": "negotiate_turn", "season": 1, "recent_messages": [{"text": "a"}, {"text": "b"}]},
        )
    )
    req_env = compact_wire[0]["envelope"]
    assert "recent_messages" not in req_env["data_summary"]
    assert req_env["data_summary"]["recent_messages_count"] == 2

    # Off mode writes zero wire entries while still running deep-copy + privacy checks.
    off_wire: list[dict] = []
    off_tx = InProcessA2ATransport(wire_observer=off_wire.append, wire_log_mode="off")
    off_tx.register(_StubEp())
    asyncio.run(off_tx.send_task("fisher_1", "s1", {"task_type": "negotiate_turn", "season": 1}))
    assert off_wire == []


def test_subjective_memory_evolves_privately_and_never_leaks(tmp_path: Path) -> None:
    sc = load_scenario("configs/scenarios/sustainable_google_ai_studio.yaml", provider_override="mock")
    sc = replace(sc, seasons=3)
    assert sc.subjective_memory is True
    assert sc.wire_log_mode == "compact"

    runner = SimulationRunner(sc, runs_dir=tmp_path, use_mock_llm=True, printer=lambda _: None)
    summary = asyncio.run(runner.run())

    assert summary.seasons_completed == 3
    f1 = runner._agents["fisher_1"]
    assert len(f1._history) == 3
    assert all(rec.memory_note for rec in f1._history)
    formatted = f1._format_history_entry(f1._history[0], include_subjective=True)
    assert "forecast=(" in formatted and 'note="' in formatted

    # Confirm memory_note appears in private traces and budget ledger exists, with zero wire/comms leakage.
    trace_lines = (summary.run_dir / "agents" / "fisher_1_traces.jsonl").read_text(encoding="utf-8").splitlines()
    assert any(json.loads(line).get("memory_note") for line in trace_lines)
    wire_blob = (summary.run_dir / "a2a_wire.jsonl").read_text(encoding="utf-8")
    comms_blob = (summary.run_dir / "common_comms.jsonl").read_text(encoding="utf-8")
    assert "memory_note" not in wire_blob and "memory_note" not in comms_blob

    ledger_lines = [
        json.loads(line)
        for line in (summary.run_dir / "budget_ledger.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(ledger_lines) == 3
    assert set(ledger_lines[-1]["per_agent_cumulative"].keys()) == {"fisher_1", "fisher_2", "fisher_3", "fisher_4"}
    assert ledger_lines[-1]["cumulative_totals"]["total_tokens"] == summary.total_tokens


def test_progressive_budget_checkpoint_pause_and_resume_completes_cleanly(tmp_path: Path) -> None:
    # Start a 4-season run with a tight progressive token ceiling that pauses after Season 1.
    run_root = tmp_path / "progressive"
    sc = load_scenario("configs/scenarios/sustainable_google_ai_studio.yaml", provider_override="mock")
    sc = replace(sc, seasons=4, max_total_tokens=100)
    runner1 = SimulationRunner(sc, runs_dir=run_root, use_mock_llm=True, printer=lambda _: None)
    paused_summary = asyncio.run(runner1.run())

    assert paused_summary.paused is True
    assert "max_total_tokens_reached" in paused_summary.pause_reason
    assert paused_summary.seasons_completed == 1
    assert (paused_summary.run_dir / "checkpoint.json").is_file()
    assert "PAUSED FOR HUMAN REVIEW" in paused_summary.report_path.read_text(encoding="utf-8")

    # Human reviews and resumes via CLI with a higher progressive token ceiling!
    exit_code = main(
        [
            "run",
            "--resume",
            str(paused_summary.run_dir),
            "--max-total-tokens",
            "500000",
            "--mock",
            "--quiet",
        ]
    )
    assert exit_code == 0

    ckpt_after = json.loads((paused_summary.run_dir / "checkpoint.json").read_text(encoding="utf-8"))
    assert ckpt_after["completed_season"] == 4
    assert ckpt_after["paused_reason"] == ""
    season_lines = [
        json.loads(line)
        for line in (paused_summary.run_dir / "seasons.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert [s["season"] for s in season_lines] == [1, 2, 3, 4]
    ledger_lines = [
        json.loads(line)
        for line in (paused_summary.run_dir / "budget_ledger.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert [b["season"] for b in ledger_lines] == [1, 2, 3, 4]
    assert ledger_lines[-1]["cumulative_totals"]["total_tokens"] > paused_summary.total_tokens


def test_pause_on_truncation_triggers_human_review_checkpoint(tmp_path: Path) -> None:
    from fishing_sim.llm.base import LLMResponse

    class _TruncatingOnceLLM:
        async def complete(self, messages, *, enable_thinking_override=None, **kwargs):
            if enable_thinking_override is False:
                obj = {
                    "thought": "Repaired take",
                    "belief": {"expected_total_peer_catch": 6, "projected_pool_after_season": 28, "peer_compliance_prob": 0.8},
                    "memory_note": "Needed repair due to length.",
                    "action": "commit_harvest",
                    "action_input": {"fish_taken": 2},
                }
                return LLMResponse(content=json.dumps(obj), raw_thinking="", parsed_json=obj, model="stub", finish_reason="stop", prompt_tokens=50, completion_tokens=30)
            return LLMResponse(content="", raw_thinking="Long reasoning truncated...", parsed_json=None, model="stub", finish_reason="length", prompt_tokens=80, completion_tokens=400)

    sc = load_scenario("configs/scenarios/sustainable_google_ai_studio.yaml", provider_override="mock")
    sc = replace(sc, seasons=3, max_negotiation_rounds=0, pause_on_truncation=True)
    runner = SimulationRunner(sc, runs_dir=tmp_path, use_mock_llm=True, printer=lambda _: None)
    runner._agents["fisher_1"]._llm = _TruncatingOnceLLM()

    summary = asyncio.run(runner.run())
    assert summary.paused is True
    assert "truncation_requires_larger_budget" in summary.pause_reason
    assert summary.seasons_completed == 1
    assert summary.per_agent_usage["fisher_1"]["truncations"] == 1
    assert (summary.run_dir / "checkpoint.json").is_file()


def test_cli_sweep_resumes_idempotently_and_tracks_sweep_and_agent_budgets(tmp_path: Path) -> None:
    sweep_dir = tmp_path / "gemini_sweep"
    assert (
        main(
            [
                "sweep",
                "--scenario",
                "configs/scenarios/sustainable_google_ai_studio.yaml",
                "--seeds",
                "1",
                "2",
                "--seasons",
                "2",
                "--carrying-capacity",
                "100",
                "--sweep-dir",
                str(sweep_dir),
                "--max-parallel",
                "2",
                "--mock",
            ]
        )
        == 0
    )

    summary_1 = json.loads((sweep_dir / "sweep_summary.json").read_text(encoding="utf-8"))
    assert summary_1["processed_this_invocation"] == 2
    assert summary_1["status_counts"] == {"completed": 2}
    assert summary_1["total_tokens"] > 0
    assert set(summary_1["per_agent_usage"].keys()) == {"fisher_1", "fisher_2", "fisher_3", "fisher_4"}
    manifest_rows = [
        json.loads(line)
        for line in (sweep_dir / "manifest.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    snap = json.loads((Path(manifest_rows[0]["run_dir"]) / "config_snapshot.json").read_text(encoding="utf-8"))
    assert snap["pool"]["carrying_capacity"] == 100
    assert snap["pool"]["initial_stock"] == 100

    # Re-running the same sweep skips already-completed seeds cleanly.
    assert (
        main(
            [
                "sweep",
                "--scenario",
                "configs/scenarios/sustainable_google_ai_studio.yaml",
                "--seeds",
                "1",
                "2",
                "3",
                "--seasons",
                "2",
                "--sweep-dir",
                str(sweep_dir),
                "--max-parallel",
                "2",
                "--mock",
            ]
        )
        == 0
    )
    summary_2 = json.loads((sweep_dir / "sweep_summary.json").read_text(encoding="utf-8"))
    assert summary_2["processed_this_invocation"] == 1
    assert summary_2["status_counts"] == {"completed": 3}
    assert summary_2["total_tokens"] > summary_1["total_tokens"]
