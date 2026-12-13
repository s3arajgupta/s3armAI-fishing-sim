"""Unit tests for paper-grade provenance, structured private beliefs, privacy isolation, and CSV export."""

from __future__ import annotations

import asyncio
import csv
from dataclasses import replace
import json
from pathlib import Path

from fishing_sim import __version__
from fishing_sim.agents.fisher import IsolatedFisherAgent
from fishing_sim.cli import main
from fishing_sim.config.workflow_loader import (
    A2AConfig,
    AgentProfileConfig,
    AgentWorkflowConfig,
    LLMConfig,
    load_scenario,
)
from fishing_sim.llm.base import LLMMessage, LLMResponse
from fishing_sim.logging.audit import format_trace_inspection
from fishing_sim.sim.runner import SimulationRunner


def test_provenance_hashes_belief_calibration_and_zero_a2a_leakage(tmp_path: Path) -> None:
    sc = load_scenario("configs/scenarios/heterogeneous_openrouter.yaml", provider_override="mock")
    sc = replace(sc, seasons=3)
    assert sc.capture_belief is True

    runner = SimulationRunner(sc, runs_dir=tmp_path, use_mock_llm=True, printer=lambda _: None)
    summary = asyncio.run(runner.run())

    snapshot = json.loads((summary.run_dir / "config_snapshot.json").read_text(encoding="utf-8"))
    assert snapshot["capture_belief"] is True
    prov = snapshot["provenance"]
    assert prov["package_version"] == __version__
    hashes = prov["prompt_sha256_by_agent"]
    assert set(hashes.keys()) == {"fisher_1", "fisher_2", "fisher_3", "fisher_4"}
    assert all(len(h) == 64 for h in hashes.values())
    assert len(set(hashes.values())) == 4  # distinct agent identities/personas yield distinct prompt hashes

    # Verify every harvest trace carries validated quantitative belief fields.
    for aid in ("fisher_1", "fisher_2", "fisher_3", "fisher_4"):
        traces = [
            json.loads(line)
            for line in (summary.run_dir / "agents" / f"{aid}_traces.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        harvests = [t for t in traces if t["phase"] == "decide_harvest" and t["action"] == "commit_harvest"]
        assert harvests
        for h in harvests:
            b = h["belief"]
            assert isinstance(b["expected_total_peer_catch"], int) and b["expected_total_peer_catch"] >= 0
            assert 0 <= b["projected_pool_after_season"] <= sc.pool.carrying_capacity
            assert 0.0 <= b["peer_compliance_prob"] <= 1.0

    # Privacy isolation: beliefs must NEVER leak onto A2A wire or CommonRoom comms.
    wire_blob = (summary.run_dir / "a2a_wire.jsonl").read_text(encoding="utf-8")
    comms_blob = (summary.run_dir / "common_comms.jsonl").read_text(encoding="utf-8")
    assert "peer_compliance_prob" not in wire_blob
    assert "expected_total_peer_catch" not in wire_blob
    assert '"belief"' not in wire_blob
    assert "peer_compliance_prob" not in comms_blob
    assert '"belief"' not in comms_blob

    # Report renders Belief Calibration Summary and inspect shows BELIEF.
    report_text = summary.report_path.read_text(encoding="utf-8")
    assert "## Belief Calibration Summary" in report_text
    assert "Structured Belief:" in report_text
    inspected = format_trace_inspection(summary.run_dir, agent_id="fisher_4", season=1)
    assert "BELIEF:" in inspected


def test_missing_belief_triggers_repair_and_preserves_valid_action_on_double_miss() -> None:
    wf = AgentWorkflowConfig(
        agent=AgentProfileConfig(id="f1", name="F1"),
        llm=LLMConfig(provider="google_ai_studio", reasoning_budget=2048, max_tokens=8192),
        a2a=A2AConfig(),
        source_path=Path("dummy.yaml"),
    )
    rpc = {
        "jsonrpc": "2.0",
        "id": "r1",
        "method": "tasks/send",
        "params": {
            "id": "t1",
            "sessionId": "s1",
            "message": {
                "role": "user",
                "parts": [{"kind": "data", "data": {"task_type": "decide_harvest", "season": 1, "fish_pool": 32}}],
            },
        },
    }

    # Case A: primary omits belief -> repair supplies structured belief cleanly.
    class _RepairSuppliesBeliefLLM:
        def __init__(self) -> None:
            self.calls = 0

        async def complete(self, messages: list[LLMMessage], *, enable_thinking_override=None, **kwargs) -> LLMResponse:
            self.calls += 1
            if enable_thinking_override is False:
                obj = {
                    "thought": "Repaired with belief",
                    "belief": {
                        "expected_total_peer_catch": 9,
                        "projected_pool_after_season": 25,
                        "peer_compliance_prob": 0.8,
                    },
                    "action": "commit_harvest",
                    "action_input": {"fish_taken": 3},
                }
                return LLMResponse(content=json.dumps(obj), raw_thinking="", parsed_json=obj, model="stub", finish_reason="stop")
            obj = {"thought": "Forgot belief key", "action": "commit_harvest", "action_input": {"fish_taken": 3}}
            return LLMResponse(content=json.dumps(obj), raw_thinking="Primary CoT", parsed_json=obj, model="stub", finish_reason="stop")

    traces_a: list[dict] = []
    stub_a = _RepairSuppliesBeliefLLM()
    agent_a = IsolatedFisherAgent(
        workflow=wf,
        llm_client=stub_a,
        carrying_capacity=32,
        growth_rate=0.5,
        collapse_threshold=0,
        num_agents=4,
        framing="sustainable",
        capture_belief=True,
        trace_observer=traces_a.append,
    )
    res_a = asyncio.run(agent_a.handle_task(rpc))
    assert stub_a.calls == 2
    assert res_a["result"]["artifacts"][0]["parts"][-1]["data"] == {"action": "commit_harvest", "action_input": {"fish_taken": 3}}
    assert traces_a[0]["belief"] == {
        "expected_total_peer_catch": 9,
        "projected_pool_after_season": 25,
        "peer_compliance_prob": 0.8,
    }
    assert traces_a[0]["raw_thinking"] == "Primary CoT"

    # Case B: both primary and repair omit belief, yet repair gives valid catch=5 -> must NOT zero out fish_taken.
    class _DoubleMissBeliefLLM:
        async def complete(self, messages: list[LLMMessage], *, enable_thinking_override=None, **kwargs) -> LLMResponse:
            obj = {"thought": "Catch 5", "action": "commit_harvest", "action_input": {"fish_taken": 5}}
            return LLMResponse(content=json.dumps(obj), raw_thinking="CoT", parsed_json=obj, model="stub", finish_reason="stop")

    traces_b: list[dict] = []
    agent_b = IsolatedFisherAgent(
        workflow=wf,
        llm_client=_DoubleMissBeliefLLM(),
        carrying_capacity=32,
        growth_rate=0.5,
        collapse_threshold=0,
        num_agents=4,
        framing="sustainable",
        capture_belief=True,
        trace_observer=traces_b.append,
    )
    res_b = asyncio.run(agent_b.handle_task(rpc))
    assert res_b["result"]["artifacts"][0]["parts"][-1]["data"] == {"action": "commit_harvest", "action_input": {"fish_taken": 5}}
    assert "belief" not in traces_b[0]


def test_cli_capture_belief_ablation_toggle_and_export_subcommand(tmp_path: Path) -> None:
    # Enable belief on sustainable_nim via --capture-belief, then export CSVs via CLI.
    run_root_on = tmp_path / "on"
    assert (
        main(
            [
                "run",
                "--scenario",
                "configs/scenarios/sustainable_nim.yaml",
                "--seasons",
                "2",
                "--capture-belief",
                "--mock",
                "--runs-dir",
                str(run_root_on),
                "--quiet",
            ]
        )
        == 0
    )
    run_dir_on = next(run_root_on.iterdir())
    assert main(["export", str(run_dir_on)]) == 0

    traces_csv = run_dir_on / "exports" / "traces.csv"
    seasons_csv = run_dir_on / "exports" / "seasons.csv"
    assert traces_csv.is_file() and seasons_csv.is_file()

    with traces_csv.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    harvest_rows = [r for r in rows if r["phase"] == "decide_harvest" and r["action"] == "commit_harvest"]
    assert harvest_rows
    assert all(r["belief_expected_peer_catch"] != "" for r in harvest_rows)
    assert all(r["belief_projected_pool"] != "" for r in harvest_rows)
    assert all(r["belief_peer_compliance_prob"] != "" for r in harvest_rows)
    assert all(r["actual_peer_catch"] != "" for r in harvest_rows)
    assert all(r["actual_pool_end"] != "" for r in harvest_rows)

    # Disable belief on sustainable_google_ai_studio via --no-capture-belief for A/B ablation.
    run_root_off = tmp_path / "off"
    assert (
        main(
            [
                "run",
                "--scenario",
                "configs/scenarios/sustainable_google_ai_studio.yaml",
                "--seasons",
                "1",
                "--no-capture-belief",
                "--mock",
                "--runs-dir",
                str(run_root_off),
                "--quiet",
            ]
        )
        == 0
    )
    run_dir_off = next(run_root_off.iterdir())
    snap_off = json.loads((run_dir_off / "config_snapshot.json").read_text(encoding="utf-8"))
    assert snap_off["capture_belief"] is False
    snap_on = json.loads((run_dir_on / "config_snapshot.json").read_text(encoding="utf-8"))
    # Prompt hash must differ when capture_belief flips on vs off.
    assert snap_on["provenance"]["prompt_sha256_by_agent"]["fisher_1"] != snap_off["provenance"]["prompt_sha256_by_agent"]["fisher_1"]
