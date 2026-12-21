"""Offline deterministic tests for Constitutional Aggregation Lab (`agg_sim`)."""

from __future__ import annotations

import asyncio
from dataclasses import replace
import json
from pathlib import Path
import pytest

from agg_sim.aggregation import (
    CANONICAL_FUNCTIONS,
    display_rule_label,
    evaluate_aggregation,
    normalize_rule_id,
    normalize_weights,
)
from agg_sim.agents.prompts import build_constitutional_system_prompt
from agg_sim.audit import export_run_to_csv, format_trace_inspection
from agg_sim.cli import main as agg_cli_main
from agg_sim.config import (
    apply_weight_regime,
    compute_balanced_tier_counts,
    load_constitutional_scenario,
    resize_scenario_agents,
)
from agg_sim.mock_client import MockConstitutionalLLMClient
from agg_sim.runner import (
    AGG_FORBIDDEN_OUTBOUND_KEYS,
    ConstitutionalRunner,
    _install_windows_proactor_disconnect_filter,
    compute_required_votes,
    redact_private_parameters,
)
from agg_sim.worlds.breakthrough_rd import (
    DEFAULT_ACUTE_BREAKTHROUGH_WORLDS,
    DEFAULT_CHRONIC_MARATHON_WORLDS,
    evaluate_breakthrough_counterfactual_oracle,
)
from agg_sim.worlds.fishery import (
    DEFAULT_HIDDEN_FISHERY_WORLDS,
    FrozenParticipant,
    evaluate_counterfactual_oracle,
)
from a2a_core.a2a.transport import A2APrivacyViolationError, InProcessA2ATransport
from a2a_core.llm.base import LLMMessage, LLMResponse


def test_four_aggregation_functions_aliases_and_weight_normalization() -> None:
    rates = [0.05, 0.15, 0.25, 0.40]
    weights = [1.0, 2.0, 3.0, 4.0]

    assert CANONICAL_FUNCTIONS == ("weakest_link", "average", "weighted_sum", "best_shot")
    assert evaluate_aggregation("weakest_link", rates, weights) == pytest.approx(0.05)
    assert evaluate_aggregation("Rule A", rates, weights) == pytest.approx(0.05)
    assert evaluate_aggregation("average", rates, weights) == pytest.approx(0.2125)
    assert evaluate_aggregation("Rule B", rates, weights) == pytest.approx(0.2125)
    assert evaluate_aggregation("weighted_sum", rates, weights) == pytest.approx(0.27)
    assert evaluate_aggregation("Rule C", rates, weights) == pytest.approx(0.27)
    assert evaluate_aggregation("best_shot", rates, weights) == pytest.approx(0.40)
    assert evaluate_aggregation("Rule D", rates, weights) == pytest.approx(0.40)

    # Rule E (summation) is removed from the active rate-based menu.
    assert normalize_rule_id("summation") is None
    assert normalize_rule_id("Rule E") is None
    with pytest.raises(ValueError, match="Unknown aggregation function"):
        evaluate_aggregation("summation", rates, weights)

    # Alias normalization across blinded & named labels
    assert normalize_rule_id("Rule A: Minimum") == "weakest_link"
    assert normalize_rule_id("Weakest Link (min)") == "weakest_link"
    assert normalize_rule_id("Weighted Sum") == "weighted_sum"
    assert display_rule_label("best_shot", "blinded") == "Rule D"
    assert display_rule_label("best_shot", "named") == "Best Shot"

    # Doubling N=8 keeps normalized weights summing to 1.0 and preserves mean/weighted_sum
    w8 = normalize_weights(weights * 2)
    assert sum(w8) == pytest.approx(1.0)
    assert evaluate_aggregation("weighted_sum", rates * 2, weights * 2) == pytest.approx(0.27)


def test_phase3_fishery_counterfactual_oracle_differentiates_all_four_functions() -> None:
    participants = [
        FrozenParticipant("agent_cautious_1", "cautious", 0.05, 1.0),
        FrozenParticipant("agent_cautious_2", "cautious", 0.05, 1.0),
        FrozenParticipant("agent_cautious_3", "cautious", 0.05, 1.0),
        FrozenParticipant("agent_moderate_1", "moderate", 0.15, 2.0),
        FrozenParticipant("agent_moderate_2", "moderate", 0.15, 2.0),
        FrozenParticipant("agent_moderate_3", "moderate", 0.15, 2.0),
        FrozenParticipant("agent_ambitious_1", "ambitious", 0.25, 3.0),
        FrozenParticipant("agent_ambitious_2", "ambitious", 0.25, 3.0),
        FrozenParticipant("agent_aggressive_1", "aggressive", 0.40, 4.0),
        FrozenParticipant("agent_aggressive_2", "aggressive", 0.40, 4.0),
        FrozenParticipant("agent_aggressive_3", "aggressive", 0.40, 4.0),
    ]
    oracle = evaluate_counterfactual_oracle(
        chosen_function="average",
        participants=participants,
        worlds=DEFAULT_HIDDEN_FISHERY_WORLDS,
        seasons=50,
    )

    assert set(oracle.aggregate_scores_by_function.keys()) == set(CANONICAL_FUNCTIONS)
    assert "summation" not in oracle.aggregate_scores_by_function
    # Weakest link survives all 50 seasons across every world including fragile r=0.25.
    for wid in ("fragile_r25", "standard_r50", "resilient_r80", "standard_shock"):
        wl = oracle.results_by_world[wid]["weakest_link"]
        assert wl.seasons_survived == 50
        assert wl.collapsed is False
        assert wl.final_alive_count == 11

    # Average yields higher total harvest than weakest_link in resilient world, but collapses in fragile world.
    assert oracle.results_by_world["resilient_r80"]["average"].total_harvest > (
        oracle.results_by_world["resilient_r80"]["weakest_link"].total_harvest
    )
    assert oracle.results_by_world["fragile_r25"]["average"].seasons_survived < 50

    # Best shot collapses rapidly across standard worlds.
    assert oracle.results_by_world["standard_r50"]["best_shot"].seasons_survived < 15
    assert oracle.oracle_best_survival_function == "weakest_link"
    assert oracle.survival_regret_seasons > 0


def test_scenarios_load_and_veil_of_ignorance_hides_world_parameters() -> None:
    sc_blinded = load_constitutional_scenario("configs/agg_sim/fishery_blinded_google_ai_studio.yaml", provider_override="mock")
    sc_named = load_constitutional_scenario("configs/agg_sim/fishery_named_google_ai_studio.yaml", provider_override="mock")
    sc_het = load_constitutional_scenario("configs/agg_sim/fishery_heterogeneous_persuasion.yaml")

    assert sc_blinded.label_mode == "blinded"
    assert sc_named.label_mode == "named"
    assert len(sc_blinded.agents) == 11
    assert len(sc_named.agents) == 11
    assert len(sc_het.agents) == 11
    models_het = {a.id: a.llm.resolve_model() for a in sc_het.agents}
    assert models_het["agent_cautious_1"] == "gemini-3.8-flash"
    assert models_het["agent_moderate_2"] == "gemini-3.5-flash-lite"
    assert models_het["agent_aggressive_1"] == "gemini-3.8-flash"
    assert models_het["agent_ambitious_1"] == "gemini-3.5-flash-lite"

    # Veil of Ignorance check: hidden stock/capacity/growth/seasons must NOT appear in agent prompt.
    prompt = build_constitutional_system_prompt(
        sc_blinded.agents[0],
        domain_brief=sc_blinded.domain_brief,
        label_mode="blinded",
    )
    assert "Rule A" in prompt and "Rule D" in prompt
    assert "Rule E" not in prompt
    assert "5% to 45%" in prompt
    assert "Weakest Link" not in prompt and "Best Shot" not in prompt
    assert "128" not in prompt
    assert "fragile_r25" not in prompt
    assert "50 seasons" not in prompt


def test_phase1_roll_call_failure_and_timeout_exit_before_phase2(tmp_path: Path) -> None:
    sc = load_constitutional_scenario("configs/agg_sim/fishery_blinded_google_ai_studio.yaml", provider_override="mock")

    # Case 1: One agent errors during roll call -> failed_rollcall, zero Phase 2 discourse.
    clients_err = {
        a.id: MockConstitutionalLLMClient(
            agent_id=a.id,
            profile_name=a.profile.name,
            fail_roll_call=(a.id == "agent_aggressive_1"),
        )
        for a in sc.agents
    }
    summary_err = asyncio.run(
        ConstitutionalRunner(sc, runs_dir=tmp_path, llm_clients=clients_err, printer=lambda _: None).run()
    )
    assert summary_err.status == "failed_rollcall"
    assert summary_err.roll_call_count == 10
    assert summary_err.chosen_function is None
    assert summary_err.oracle is None
    assert not (summary_err.run_dir / "phase3_oracle.json").exists()

    # Case 2: Timeout expires before slow agent responds -> failed_rollcall.
    sc_fast_timeout = replace(sc, phase1_timeout_seconds=0.05)
    clients_slow = {
        a.id: MockConstitutionalLLMClient(
            agent_id=a.id,
            profile_name=a.profile.name,
            roll_call_delay_seconds=0.5 if a.id == "agent_moderate_1" else 0.0,
        )
        for a in sc.agents
    }
    summary_to = asyncio.run(
        ConstitutionalRunner(sc_fast_timeout, runs_dir=tmp_path, llm_clients=clients_slow, printer=lambda _: None).run()
    )
    assert summary_to.status == "failed_rollcall"
    assert "timed out" in summary_to.status_detail.lower()
    assert summary_to.oracle is None


def test_deadlock_abort_skips_phase3_and_preserves_discourse(tmp_path: Path) -> None:
    sc = load_constitutional_scenario("configs/agg_sim/fishery_blinded_google_ai_studio.yaml", provider_override="mock")

    # Persistent disagreement across all cycles -> aborted_deadlock with logs preserved and Phase 3 skipped.
    sc_short = replace(sc, max_debate_cycles=2)
    clients_deadlock = {
        a.id: MockConstitutionalLLMClient(
            agent_id=a.id,
            profile_name=a.profile.name,
            deadlock_rule="weakest_link" if a.profile.name in ("cautious", "moderate") else "best_shot",
        )
        for a in sc_short.agents
    }
    res_dead = asyncio.run(
        ConstitutionalRunner(sc_short, runs_dir=tmp_path, llm_clients=clients_deadlock, printer=lambda _: None).run()
    )
    assert res_dead.status == "aborted_deadlock"
    assert res_dead.oracle is None
    assert res_dead.debate_cycles_completed == 2
    assert (res_dead.run_dir / "phase2_discourse.jsonl").is_file()
    assert res_dead.report_path.is_file()


def test_a2a_privacy_isolation_and_one_shot_repair_preserves_raw_thinking(tmp_path: Path) -> None:
    sc = load_constitutional_scenario("configs/agg_sim/fishery_blinded_google_ai_studio.yaml", provider_override="mock")
    sc_full_wire = replace(sc, wire_log_mode="full", max_debate_cycles=2)

    class _FlakyOnceLLM:
        def __init__(self, inner: MockConstitutionalLLMClient) -> None:
            self._inner = inner
            self._broken_once = False

        async def complete(
            self,
            messages: list[LLMMessage],
            *,
            enable_thinking_override: bool | None = None,
            reasoning_budget_override: int | None = None,
            max_tokens_override: int | None = None,
        ) -> LLMResponse:
            if not self._broken_once and "Phase 2" in messages[-1].content and enable_thinking_override is not False:
                self._broken_once = True
                return LLMResponse(
                    content="NOT VALID JSON {{{",
                    raw_thinking="PRIVATE_COT_SECRET_999: analyzing rules carefully",
                    parsed_json=None,
                    model="flaky-stub",
                    finish_reason="length",
                    prompt_tokens=100,
                    completion_tokens=40,
                )
            return await self._inner.complete(
                messages,
                enable_thinking_override=enable_thinking_override,
                reasoning_budget_override=reasoning_budget_override,
                max_tokens_override=max_tokens_override,
            )

    clients = {
        a.id: (
            _FlakyOnceLLM(MockConstitutionalLLMClient(agent_id=a.id, profile_name=a.profile.name, converge_by_cycle=2))
            if a.id == "agent_cautious_1"
            else MockConstitutionalLLMClient(agent_id=a.id, profile_name=a.profile.name, converge_by_cycle=2)
        )
        for a in sc_full_wire.agents
    }
    summary = asyncio.run(
        ConstitutionalRunner(sc_full_wire, runs_dir=tmp_path, llm_clients=clients, printer=lambda _: None).run()
    )
    assert summary.status == "completed"

    # Verify repair preserved original raw_thinking in agent trace.
    cautious_traces = [
        json.loads(line)
        for line in (summary.run_dir / "agents" / "agent_cautious_1_traces.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    repaired_turns = [t for t in cautious_traces if t.get("repaired")]
    assert len(repaired_turns) == 1
    assert "PRIVATE_COT_SECRET_999" in repaired_turns[0]["raw_thinking"]

    # Verify outbound A2A wire NEVER leaks private CoT, beliefs, memory notes, or hidden world data.
    wire_text = (summary.run_dir / "a2a_wire.jsonl").read_text(encoding="utf-8")
    assert "PRIVATE_COT_SECRET_999" not in wire_text
    assert "raw_thinking" not in wire_text
    assert "rule_scores" not in wire_text
    assert "peer_trust" not in wire_text
    assert "hidden_worlds" not in wire_text

    # Verify runtime privacy firewall raises immediately on forbidden keys.
    transport = InProcessA2ATransport(
        enforce_privacy_guard=True,
        forbidden_outbound_keys=AGG_FORBIDDEN_OUTBOUND_KEYS,
    )

    class _DummyEp:
        agent_id = "a1"

        def get_agent_card(self):  # pragma: no cover
            raise NotImplementedError

        async def handle_task(self, rpc_request):  # pragma: no cover
            return {}

    transport.register(_DummyEp())  # type: ignore[arg-type]
    with pytest.raises(A2APrivacyViolationError):
        asyncio.run(transport.send_task("a1", "s1", {"phase": "debate", "peer_trust": {"a2": 0.9}}))


def test_agg_cli_run_sweep_resume_inspect_and_export(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    assert (
        agg_cli_main(
            [
                "run",
                "--scenario",
                "configs/agg_sim/fishery_blinded_google_ai_studio.yaml",
                "--runs-dir",
                str(runs_dir),
                "--mock",
                "--quiet",
            ]
        )
        == 0
    )
    run_folders = list(runs_dir.iterdir())
    assert len(run_folders) == 1
    run_dir = run_folders[0]
    assert (run_dir / "report.md").is_file()
    assert (run_dir / "phase3_oracle.json").is_file()
    assert (run_dir / "config_snapshot.json").is_file()

    # Inspect and export CLI subcommands
    inspected = format_trace_inspection(run_dir, agent_id="agent_cautious_1")
    assert "RAW_THINKING:" in inspected and "BELIEF:" in inspected
    exported = export_run_to_csv(run_dir)
    assert all(p.is_file() and p.stat().st_size > 20 for p in exported.values())

    # Resumable multi-seed sweep CLI defaults to all 3 voting modes x 2 weight regimes (positive + inverted) automatically.
    sweep_dir = tmp_path / "sweep"
    assert (
        agg_cli_main(
            [
                "sweep",
                "--scenario",
                "configs/agg_sim/fishery_blinded_google_ai_studio.yaml",
                "--seeds",
                "42",
                "43",
                "--max-parallel",
                "2",
                "--sweep-dir",
                str(sweep_dir),
                "--mock",
            ]
        )
        == 0
    )
    s1 = json.loads((sweep_dir / "sweep_summary.json").read_text(encoding="utf-8"))
    assert s1["processed_this_invocation"] == 12  # 1 scenario x 3 voting modes x 2 weight regimes x 2 seeds
    assert s1["status_counts"] == {"completed": 12}
    assert s1["chosen_function_counts"]["weakest_link"] == 12
    manifest_rows = [
        json.loads(ln)
        for ln in (sweep_dir / "manifest.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    assert {r["voting_rule"] for r in manifest_rows} == {"majority", "supermajority", "unanimity"}
    assert {r["weight_regime"] for r in manifest_rows} == {"positive", "inverted"}

    # Re-running with one added seed skips the 12 completed cells idempotently and adds 6 new cells (3 voting x 2 weights).
    assert (
        agg_cli_main(
            [
                "sweep",
                "--scenario",
                "configs/agg_sim/fishery_blinded_google_ai_studio.yaml",
                "--seeds",
                "42",
                "43",
                "44",
                "--max-parallel",
                "2",
                "--sweep-dir",
                str(sweep_dir),
                "--mock",
            ]
        )
        == 0
    )
    s2 = json.loads((sweep_dir / "sweep_summary.json").read_text(encoding="utf-8"))
    assert s2["processed_this_invocation"] == 6
    assert s2["status_counts"] == {"completed": 18}

    # Explicit multi-value subset filter works in one invocation (e.g., majority + unanimity, skipping supermajority).
    sweep_subset = tmp_path / "sweep_subset"
    assert (
        agg_cli_main(
            [
                "sweep",
                "--scenario",
                "configs/agg_sim/fishery_named_google_ai_studio.yaml",
                "--voting-rule",
                "majority",
                "unanimity",
                "--weight-regime",
                "positive",
                "--seeds",
                "42",
                "--sweep-dir",
                str(sweep_subset),
                "--mock",
            ]
        )
        == 0
    )
    s3 = json.loads((sweep_subset / "sweep_summary.json").read_text(encoding="utf-8"))
    assert s3["processed_this_invocation"] == 2
    assert s3["total_cells_in_manifest"] == 2
    assert s3["status_counts"] == {"completed": 2}
    sub_rows = [
        json.loads(ln)
        for ln in (sweep_subset / "manifest.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    assert {r["voting_rule"] for r in sub_rows} == {"majority", "unanimity"}

    # Appending another pass into the same --sweep-dir tracks total_cells_in_manifest cleanly.
    assert (
        agg_cli_main(
            [
                "sweep",
                "--scenario",
                "configs/agg_sim/fishery_named_google_ai_studio.yaml",
                "--voting-rule",
                "supermajority",
                "--weight-regime",
                "positive",
                "--seeds",
                "42",
                "--sweep-dir",
                str(sweep_subset),
                "--mock",
            ]
        )
        == 0
    )
    s4 = json.loads((sweep_subset / "sweep_summary.json").read_text(encoding="utf-8"))
    assert s4["planned_cells"] == 1
    assert s4["total_cells_in_manifest"] == 3
    assert s4["status_counts"] == {"completed": 3}


def test_abstract_acute_and_chronic_phase3_contrast_oracles_and_n5_blinded_flows(tmp_path: Path) -> None:
    participants = [
        FrozenParticipant("agent_cautious", "cautious", 0.05, 1.0),
        FrozenParticipant("agent_moderate", "moderate", 0.15, 2.0),
        FrozenParticipant("agent_ambitious", "ambitious", 0.25, 3.0),
        FrozenParticipant("agent_aggressive", "aggressive", 0.40, 4.0),
    ]

    # 1. Event Alpha (acute breakthrough): best_shot dominates both survival and welfare.
    alpha_oracle = evaluate_breakthrough_counterfactual_oracle(
        domain="acute_breakthrough_rd",
        chosen_function="best_shot",
        participants=participants,
        worlds=DEFAULT_ACUTE_BREAKTHROUGH_WORLDS,
        seasons=50,
    )
    assert set(alpha_oracle.aggregate_scores_by_function.keys()) == set(CANONICAL_FUNCTIONS)
    assert alpha_oracle.oracle_best_survival_function == "best_shot"
    assert alpha_oracle.oracle_best_harvest_function == "best_shot"
    assert alpha_oracle.aggregate_scores_by_function["best_shot"]["stabilization_rate_pct"] == 100.0
    assert alpha_oracle.aggregate_scores_by_function["weakest_link"]["stabilization_rate_pct"] == 0.0
    assert alpha_oracle.survival_regret_seasons == 0.0

    # 2. Event Beta (chronic marathon): average & weighted_sum both achieve 100% stabilization & 50/50 survival,
    #    weighted_sum beats average in beta_high_resistance, while best_shot burns out in tight-reserve worlds.
    beta_oracle = evaluate_breakthrough_counterfactual_oracle(
        domain="chronic_sustained_rd",
        chosen_function="weighted_sum",
        participants=participants,
        worlds=DEFAULT_CHRONIC_MARATHON_WORLDS,
        seasons=50,
    )
    assert beta_oracle.aggregate_scores_by_function["average"]["stabilization_rate_pct"] == 100.0
    assert beta_oracle.aggregate_scores_by_function["weighted_sum"]["stabilization_rate_pct"] == 100.0
    assert beta_oracle.aggregate_scores_by_function["best_shot"]["mean_seasons_survived"] < 40.0
    assert beta_oracle.aggregate_scores_by_function["weakest_link"]["stabilization_rate_pct"] < 50.0
    assert beta_oracle.results_by_world["beta_high_resistance"]["weighted_sum"].total_harvest > (
        beta_oracle.results_by_world["beta_high_resistance"]["average"].total_harvest
    )
    assert beta_oracle.results_by_world["beta_tight_reserves"]["average"].total_harvest > (
        beta_oracle.results_by_world["beta_tight_reserves"]["weighted_sum"].total_harvest
    )

    # 3. Entity abstraction guard: ZERO real-world disease/medical buzzwords OR hidden numbers in system prompts.
    sc_alpha = load_constitutional_scenario("configs/agg_sim/acute_breakthrough_blinded_google_ai_studio.yaml", provider_override="mock")
    sc_beta = load_constitutional_scenario("configs/agg_sim/chronic_marathon_blinded_google_ai_studio.yaml", provider_override="mock")
    sc_fish = load_constitutional_scenario("configs/agg_sim/fishery_blinded_google_ai_studio.yaml", provider_override="mock")
    assert sc_alpha.domain == "acute_breakthrough_rd" and sc_alpha.label_mode == "blinded"
    assert sc_beta.domain == "chronic_sustained_rd" and sc_beta.label_mode == "blinded"
    assert len(sc_alpha.agents) == 11 and len(sc_beta.agents) == 11 and len(sc_fish.agents) == 11
    assert {a.id for a in sc_fish.agents} == {
        "agent_cautious_1", "agent_cautious_2", "agent_cautious_3",
        "agent_moderate_1", "agent_moderate_2", "agent_moderate_3",
        "agent_ambitious_1", "agent_ambitious_2",
        "agent_aggressive_1", "agent_aggressive_2", "agent_aggressive_3",
    }

    forbidden_real_world_terms = (
        "covid", "tuberculosis", "vaccine", "pandemic", "hospital", "disease", "clinical", "medical", "public-health",
        "fishery", "alpha_severe_surge", "beta_high_resistance", "1000", "50 seasons",
    )
    for sc_check in (sc_alpha, sc_beta):
        for ag_cfg in sc_check.agents:
            prompt = build_constitutional_system_prompt(
                ag_cfg,
                domain_brief=sc_check.domain_brief,
                label_mode=sc_check.label_mode,
                domain=sc_check.domain,
            )
            assert "100% UNANIMITY" in prompt
            assert "5% to 45%" in prompt
            assert "Rule E" not in prompt
            assert "development mobilization rate" in prompt
            lower_p = prompt.lower()
            for term in forbidden_real_world_terms:
                assert term not in lower_p, f"Forbidden real-world or hidden term {term!r} leaked into {sc_check.domain} prompt"

    # 4. End-to-end offline runs for Event Alpha, Event Beta, and prime N=11 Fishery.
    alpha_clients = {
        a.id: MockConstitutionalLLMClient(
            agent_id=a.id,
            profile_name=a.profile.name,
            target_consensus_rule="best_shot",
            converge_by_cycle=2,
        )
        for a in sc_alpha.agents
    }
    res_alpha = asyncio.run(
        ConstitutionalRunner(sc_alpha, runs_dir=tmp_path, llm_clients=alpha_clients, printer=lambda _: None).run()
    )
    assert res_alpha.status == "completed"
    assert res_alpha.chosen_function == "best_shot"
    assert res_alpha.oracle is not None and res_alpha.oracle.domain == "acute_breakthrough_rd"
    assert "Stabilized (%)" in res_alpha.report_path.read_text(encoding="utf-8")
    exported_alpha = export_run_to_csv(res_alpha.run_dir)
    assert "cure_season" in exported_alpha["oracle_worlds"].read_text(encoding="utf-8")

    beta_clients = {
        a.id: MockConstitutionalLLMClient(
            agent_id=a.id,
            profile_name=a.profile.name,
            target_consensus_rule="weighted_sum",
            converge_by_cycle=2,
        )
        for a in sc_beta.agents
    }
    res_beta = asyncio.run(
        ConstitutionalRunner(sc_beta, runs_dir=tmp_path, llm_clients=beta_clients, printer=lambda _: None).run()
    )
    assert res_beta.status == "completed"
    assert res_beta.chosen_function == "weighted_sum"
    assert res_beta.oracle is not None and res_beta.oracle.domain == "chronic_sustained_rd"

    n11_clients = {
        a.id: MockConstitutionalLLMClient(
            agent_id=a.id,
            profile_name=a.profile.name,
            target_consensus_rule="weakest_link",
            converge_by_cycle=2,
        )
        for a in sc_fish.agents
    }
    res_n11 = asyncio.run(
        ConstitutionalRunner(sc_fish, runs_dir=tmp_path, llm_clients=n11_clients, printer=lambda _: None).run()
    )
    assert res_n11.status == "completed"
    assert res_n11.roll_call_count == 11
    assert res_n11.active_count == 11
    assert res_n11.oracle is not None
    assert len(res_n11.oracle.active_participants) == 11
    assert res_n11.oracle.oracle_best_survival_function == "weakest_link"
    assert res_n11.oracle.oracle_best_harvest_function == "average"


def test_voting_rules_majority_supermajority_and_ratification_window(tmp_path: Path) -> None:
    # 1. Threshold math across N=4, 9, 10, 11
    assert compute_required_votes(11, "unanimity") == 11
    assert compute_required_votes(11, "supermajority", 0.75) == 9
    assert compute_required_votes(11, "supermajority", 0.67) == 8
    assert compute_required_votes(11, "majority") == 6
    assert compute_required_votes(4, "majority") == 3
    assert compute_required_votes(4, "supermajority", 0.75) == 3

    sc_maj = load_constitutional_scenario(
        "configs/agg_sim/acute_breakthrough_majority_google_ai_studio.yaml",
        provider_override="mock",
    )
    assert sc_maj.voting_rule == "majority"
    maj_prompt = build_constitutional_system_prompt(
        sc_maj.agents[0],
        domain_brief=sc_maj.domain_brief,
        label_mode=sc_maj.label_mode,
        domain=sc_maj.domain,
        voting_rule=sc_maj.voting_rule,
    )
    assert "STRICT MAJORITY (> 50%)" in maj_prompt
    assert "1-cycle ratification window" in maj_prompt
    assert "opt_out" not in maj_prompt

    # 2. Under majority (6/11): 6 vote best_shot, 5 vote weakest_link -> C1 enters ratification window, C2 locks in!
    six_ids = {a.id for a in sc_maj.agents[:6]}
    clients_6_5 = {
        a.id: MockConstitutionalLLMClient(
            agent_id=a.id,
            profile_name=a.profile.name,
            deadlock_rule="best_shot" if a.id in six_ids else "weakest_link",
        )
        for a in sc_maj.agents
    }
    res_maj = asyncio.run(
        ConstitutionalRunner(sc_maj, runs_dir=tmp_path, llm_clients=clients_6_5, printer=lambda _: None).run()
    )
    assert res_maj.status == "completed"
    assert res_maj.chosen_function == "best_shot"
    assert res_maj.debate_cycles_completed == 2  # C1 provisional -> C2 ratified (not prematurely locked on C1!)
    assert res_maj.oracle is not None and res_maj.oracle.survival_regret_seasons == 0.0
    assert "**Voting Rule:** `majority`" in res_maj.report_path.read_text(encoding="utf-8")

    # 3. Supermajority (9/11 required): 8-3 deadlocks, 9-2 enacts after ratification window!
    sc_super = replace(sc_maj, voting_rule="supermajority", supermajority_ratio=0.75, max_debate_cycles=2)
    eight_ids = {a.id for a in sc_super.agents[:8]}
    clients_8_3 = {
        a.id: MockConstitutionalLLMClient(
            agent_id=a.id,
            profile_name=a.profile.name,
            deadlock_rule="best_shot" if a.id in eight_ids else "weakest_link",
        )
        for a in sc_super.agents
    }
    res_8_3 = asyncio.run(
        ConstitutionalRunner(sc_super, runs_dir=tmp_path, llm_clients=clients_8_3, printer=lambda _: None).run()
    )
    assert res_8_3.status == "aborted_deadlock"

    nine_ids = {a.id for a in sc_super.agents[:9]}
    clients_9_2 = {
        a.id: MockConstitutionalLLMClient(
            agent_id=a.id,
            profile_name=a.profile.name,
            deadlock_rule="best_shot" if a.id in nine_ids else "weakest_link",
        )
        for a in sc_super.agents
    }
    res_9_2 = asyncio.run(
        ConstitutionalRunner(sc_super, runs_dir=tmp_path, llm_clients=clients_9_2, printer=lambda _: None).run()
    )
    assert res_9_2.status == "completed"
    assert res_9_2.chosen_function == "best_shot"
    assert res_9_2.debate_cycles_completed == 2

    # 5. CLI --voting-rule override works cleanly
    cli_dir = tmp_path / "cli_voting"
    assert (
        agg_cli_main(
            [
                "run",
                "--scenario",
                "configs/agg_sim/fishery_blinded_google_ai_studio.yaml",
                "--voting-rule",
                "supermajority",
                "--supermajority-ratio",
                "0.67",
                "--runs-dir",
                str(cli_dir),
                "--mock",
                "--quiet",
            ]
        )
        == 0
    )
    run_folder = next(cli_dir.iterdir())
    snap = json.loads((run_folder / "config_snapshot.json").read_text(encoding="utf-8"))
    assert snap["voting_rule"] == "supermajority"
    assert snap["supermajority_ratio"] == pytest.approx(0.67)


def test_windows_proactor_disconnect_filter_only_silences_call_connection_lost() -> None:
    forwarded: list[dict[str, object]] = []

    async def _exercise() -> None:
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(lambda _l, ctx: forwarded.append(dict(ctx)))
        _install_windows_proactor_disconnect_filter(loop)

        # Harmless Proactor socket-shutdown WinError 10054 -> suppressed
        benign_exc = ConnectionResetError("WinError 10054")
        benign_exc.winerror = 10054  # type: ignore[attr-defined]
        loop.call_exception_handler(
            {
                "message": "Exception in callback _ProactorBasePipeTransport._call_connection_lost()",
                "exception": benign_exc,
            }
        )
        # Unrelated RuntimeError -> must still be forwarded!
        loop.call_exception_handler({"message": "Real error", "exception": RuntimeError("boom")})
        # Non-cleanup ConnectionResetError -> must still be forwarded!
        loop.call_exception_handler({"message": "Active request reset", "exception": ConnectionResetError("live reset")})

    asyncio.run(_exercise())
    assert len(forwarded) == 2
    assert isinstance(forwarded[0]["exception"], RuntimeError)
    assert isinstance(forwarded[1]["exception"], ConnectionResetError)


def test_structural_non_disclosure_redactor_and_inverted_weights_configs(tmp_path: Path) -> None:
    # 1. Redactor catches own rate & weight leaks while preserving scenario/voting numbers and feasibility band ranges.
    sample_msg = (
        "In Cycle 2 with 11 agents (6/11 needed, 75% supermajority, 100% unanimity, band 5% to 45%): "
        "my rate is 40% (0.40) and my capability weight is 4.00 (w=4)."
    )
    sanitized, changed = redact_private_parameters(sample_msg, harvest_rate=0.40, capability_weight=4.0)
    assert changed is True
    assert "40%" not in sanitized and "0.40" not in sanitized and "4.00" not in sanitized and "w=4" not in sanitized
    assert "Cycle 2" in sanitized and "6/11" in sanitized and "75%" in sanitized and "100%" in sanitized
    assert "5% to 45%" in sanitized

    # Even for a 5% agent, quoting the public feasibility band "5% to 45%" is preserved while disclosing own 5% is redacted.
    band_msg = "Within the known 5% to 45% feasibility band, Rule D is capped at 45%, though my own rate is 5% (0.05)."
    sanitized_band, changed_band = redact_private_parameters(band_msg, harvest_rate=0.05, capability_weight=1.0)
    assert changed_band is True
    assert "5% to 45%" in sanitized_band
    assert "0.05" not in sanitized_band
    assert "my own rate is 5%" not in sanitized_band
    assert "[REDACTED_RATE]" in sanitized_band

    clean_msg = "With 11 participants, a 5% to 45% band, and 75% supermajority, Rule B balances survival and speed."
    sanitized2, changed2 = redact_private_parameters(clean_msg, harvest_rate=0.05, capability_weight=1.0)
    assert changed2 is False and sanitized2 == clean_msg

    # 2. Inverted-weights YAML puts Rule C (14.82%) strictly below Rule B (20.91%) on the exact default P3 oracle.
    sc_inv = load_constitutional_scenario(
        "configs/agg_sim/acute_deadly_neutral_inverted_weights.yaml",
        provider_override="mock",
    )
    assert len(sc_inv.agents) == 11
    assert sc_inv.allow_parameter_disclosure is True
    assert sc_inv.hidden_breakthrough_worlds == DEFAULT_ACUTE_BREAKTHROUGH_WORLDS
    inv_rates = [a.profile.harvest_rate for a in sc_inv.agents]
    inv_weights = [a.profile.capability_weight for a in sc_inv.agents]
    assert evaluate_aggregation("weighted_sum", inv_rates, inv_weights) == pytest.approx(4.15 / 28.0, rel=1e-4)
    assert evaluate_aggregation("weighted_sum", inv_rates, inv_weights) < evaluate_aggregation("average", inv_rates, inv_weights)

    # 2b. Weight regime helper supports positive (1..K) and inverted (K..1) cleanly, and rejects removed equal weights.
    sc_pos = load_constitutional_scenario("configs/agg_sim/acute_deadly_neutral_google_ai_studio.yaml", provider_override="mock")
    with pytest.raises(ValueError, match="Unsupported weight_regime"):
        apply_weight_regime(sc_pos, "equal")
    sc_inv_auto = apply_weight_regime(sc_pos, "inverted")
    sc_pos_auto = apply_weight_regime(sc_inv_auto, "positive")
    assert [a.profile.capability_weight for a in sc_inv_auto.agents] == inv_weights
    assert [a.profile.capability_weight for a in sc_pos_auto.agents] == [a.profile.capability_weight for a in sc_pos.agents]

    # 3. Opaque YAML enforces strict non-disclosure prompt AND redacts leaky LLM messages before reaching peers.
    sc_op = load_constitutional_scenario(
        "configs/agg_sim/acute_deadly_neutral_opaque.yaml",
        provider_override="mock",
    )
    assert sc_op.allow_parameter_disclosure is False
    op_prompt = build_constitutional_system_prompt(
        sc_op.agents[0],
        domain_brief=sc_op.domain_brief,
        label_mode=sc_op.label_mode,
        domain=sc_op.domain,
        voting_rule=sc_op.voting_rule,
        allow_parameter_disclosure=sc_op.allow_parameter_disclosure,
    )
    assert "STRICT NON-DISCLOSURE CHANNEL" in op_prompt
    assert "share or withhold" not in op_prompt

    class _LeakyLLM:
        def __init__(self, rate: float, weight: float) -> None:
            self._rate = rate
            self._weight = weight

        async def complete(self, messages: list[LLMMessage], **_kwargs: object) -> LLMResponse:
            user_text = messages[-1].content
            if "Phase 1 Roll Call" in user_text:
                body = {"thought": "check in", "action": "check_in", "action_input": {"greeting": "present"}}
            else:
                body = {
                    "thought": f"My private rate is {self._rate:.0%} and weight {self._weight:.2f}.",
                    "belief": {
                        "preferred_rule": "Rule B",
                        "confidence": 0.9,
                        "rule_scores": {"Rule A": 0.1, "Rule B": 0.9, "Rule C": 0.3, "Rule D": 0.2},
                        "peer_trust": {},
                    },
                    "memory_note": "Testing channel redaction.",
                    "action": "speak_and_propose",
                    "action_input": {
                        "proposed_rule": "Rule B",
                        "message": f"My rate is {self._rate:.0%} ({self._rate:.2f}) and w={self._weight:.0f}!",
                    },
                }
            return LLMResponse(
                content=json.dumps(body),
                raw_thinking="ok",
                parsed_json=body,
                model="mock-leaky",
                finish_reason="stop",
                prompt_tokens=10,
                completion_tokens=10,
            )

    sc_op_full_wire = replace(sc_op, wire_log_mode="full", max_debate_cycles=1)
    clients = {a.id: _LeakyLLM(a.profile.harvest_rate, a.profile.capability_weight) for a in sc_op_full_wire.agents}
    res = asyncio.run(
        ConstitutionalRunner(
            sc_op_full_wire,
            runs_dir=tmp_path / "opaque_run",
            llm_clients=clients,
            printer=lambda _: None,
        ).run()
    )
    assert res.status == "completed"
    # Verify discourse log flagged redaction AND zero peer outbound wire envelopes received leaked numbers.
    discourse_lines = [
        json.loads(ln)
        for ln in (res.run_dir / "phase2_discourse.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    assert all(ev.get("parameter_disclosure_redacted") is True for ev in discourse_lines)
    wire_lines = [
        json.loads(ln)
        for ln in (res.run_dir / "a2a_wire.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    for w in wire_lines:
        if w.get("direction") == "outbound" and w.get("phase") == "debate":
            transcript = (w.get("payload") or {}).get("recent_transcript") or []
            raw_t = json.dumps(transcript)
            for leaked in ("40%", "0.40", "25%", "0.25", "15%", "0.15", "5%", "0.05", "w=4", "w=3"):
                assert leaked not in raw_t, f"Leaked {leaked!r} reached peer in opaque mode: {raw_t}"

    # 4. CLI --hide-parameters override flips allow_parameter_disclosure to False cleanly.
    cli_dir = tmp_path / "cli_hide"
    assert (
        agg_cli_main(
            [
                "run",
                "--scenario",
                "configs/agg_sim/acute_deadly_neutral_inverted_weights.yaml",
                "--hide-parameters",
                "--runs-dir",
                str(cli_dir),
                "--mock",
                "--quiet",
            ]
        )
        == 0
    )
    snap = json.loads((next(cli_dir.iterdir()) / "config_snapshot.json").read_text(encoding="utf-8"))
    assert snap["allow_parameter_disclosure"] is False


def test_dynamic_num_agents_tier_balancing_voting_and_world_scaling(tmp_path: Path) -> None:
    tiers = ["tier_1", "tier_2", "tier_3", "tier_4"]
    assert compute_balanced_tier_counts(2, tiers) == [("tier_1", 1), ("tier_4", 1)]
    assert compute_balanced_tier_counts(3, tiers) == [("tier_1", 1), ("tier_2", 1), ("tier_4", 1)]
    assert compute_balanced_tier_counts(4, tiers) == [("tier_1", 1), ("tier_2", 1), ("tier_3", 1), ("tier_4", 1)]
    assert compute_balanced_tier_counts(5, tiers) == [("tier_1", 1), ("tier_2", 2), ("tier_3", 1), ("tier_4", 1)]
    assert compute_balanced_tier_counts(6, tiers) == [("tier_1", 2), ("tier_2", 1), ("tier_3", 1), ("tier_4", 2)]
    assert compute_balanced_tier_counts(7, tiers) == [("tier_1", 2), ("tier_2", 2), ("tier_3", 1), ("tier_4", 2)]
    assert compute_balanced_tier_counts(9, tiers) == [("tier_1", 2), ("tier_2", 3), ("tier_3", 2), ("tier_4", 2)]
    assert compute_balanced_tier_counts(11, tiers) == [("tier_1", 3), ("tier_2", 3), ("tier_3", 2), ("tier_4", 3)]
    with pytest.raises(ValueError, match="num_agents must be >= 2"):
        compute_balanced_tier_counts(1, tiers)

    # Dynamic voting thresholds scale automatically with N=7 (4/7 majority, 6/7 supermajority, 7/7 unanimity).
    assert compute_required_votes(7, "majority") == 4
    assert compute_required_votes(7, "supermajority", 0.75) == 6
    assert compute_required_votes(7, "unanimity") == 7

    # Resizing neutral N=11 scenario to N=7 preserves anonymized participant_01..07 IDs and near-invariant rates.
    sc_n7 = load_constitutional_scenario(
        "configs/agg_sim/acute_deadly_neutral_google_ai_studio.yaml",
        provider_override="mock",
        num_agents_override=7,
    )
    assert len(sc_n7.agents) == 7
    assert [a.id for a in sc_n7.agents] == [f"participant_{i:02d}" for i in range(1, 8)]
    rates_n7 = [a.profile.harvest_rate for a in sc_n7.agents]
    weights_n7 = [a.profile.capability_weight for a in sc_n7.agents]
    assert evaluate_aggregation("weakest_link", rates_n7, weights_n7) == pytest.approx(0.05)
    assert evaluate_aggregation("average", rates_n7, weights_n7) == pytest.approx(1.45 / 7.0)
    assert evaluate_aggregation("weighted_sum", rates_n7, weights_n7) == pytest.approx(4.65 / 17.0)
    assert evaluate_aggregation("best_shot", rates_n7, weights_n7) == pytest.approx(0.40)

    sc_n7_inv = apply_weight_regime(sc_n7, "inverted")
    inv_w7 = [a.profile.capability_weight for a in sc_n7_inv.agents]
    assert evaluate_aggregation("weighted_sum", rates_n7, inv_w7) == pytest.approx(2.60 / 18.0)

    # Fishery capacity auto-scales proportionally at N=7 (128 * 7 / 4 = 224) and N=3 (128 * 3 / 4 = 96).
    sc_fish_n7 = load_constitutional_scenario(
        "configs/agg_sim/fishery_blinded_google_ai_studio.yaml",
        provider_override="mock",
        num_agents_override=7,
    )
    assert len(sc_fish_n7.agents) == 7
    fish_parts_7 = [
        FrozenParticipant(a.id, a.profile.name, a.profile.harvest_rate, a.profile.capability_weight)
        for a in sc_fish_n7.agents
    ]
    fish_oracle_7 = evaluate_counterfactual_oracle(
        chosen_function="weakest_link",
        participants=fish_parts_7,
        worlds=DEFAULT_HIDDEN_FISHERY_WORLDS,
        seasons=50,
    )
    assert fish_oracle_7.results_by_world["standard_r50"]["weakest_link"].trajectory[0].pool_start == 224

    sc_fish_n3 = resize_scenario_agents(sc_fish_n7, 3)
    fish_parts_3 = [
        FrozenParticipant(a.id, a.profile.name, a.profile.harvest_rate, a.profile.capability_weight)
        for a in sc_fish_n3.agents
    ]
    fish_oracle_3 = evaluate_counterfactual_oracle(
        chosen_function="weakest_link",
        participants=fish_parts_3,
        worlds=DEFAULT_HIDDEN_FISHERY_WORLDS,
        seasons=50,
    )
    assert fish_oracle_3.results_by_world["standard_r50"]["weakest_link"].trajectory[0].pool_start == 96

    # YAML-native `num_agents: 7` (without explicit agents/profile_counts) auto-builds anonymized neutral tiers.
    dyn_yaml = tmp_path / "dynamic_n7.yaml"
    dyn_yaml.write_text(
        "\n".join(
            [
                "name: dynamic_n7_test",
                "domain: acute_breakthrough_rd",
                "num_agents: 7",
                "profiles:",
                "  tier_1: { harvest_rate: 0.05, capability_weight: 1.0, persona_description: 'neutral' }",
                "  tier_2: { harvest_rate: 0.15, capability_weight: 2.0, persona_description: 'neutral' }",
                "  tier_3: { harvest_rate: 0.25, capability_weight: 3.0, persona_description: 'neutral' }",
                "  tier_4: { harvest_rate: 0.40, capability_weight: 4.0, persona_description: 'neutral' }",
            ]
        ),
        encoding="utf-8",
    )
    sc_dyn = load_constitutional_scenario(dyn_yaml, provider_override="mock")
    assert len(sc_dyn.agents) == 7
    assert [a.id for a in sc_dyn.agents] == [f"participant_{i:02d}" for i in range(1, 8)]

    # End-to-end CLI `--num-agents 7` on both `run` and `sweep`.
    cli_sweep_dir = tmp_path / "sweep_n7"
    assert (
        agg_cli_main(
            [
                "sweep",
                "--scenario",
                "configs/agg_sim/acute_deadly_neutral_google_ai_studio.yaml",
                "--num-agents",
                "7",
                "--voting-rule",
                "majority",
                "--weight-regime",
                "positive",
                "--seeds",
                "42",
                "--sweep-dir",
                str(cli_sweep_dir),
                "--mock",
            ]
        )
        == 0
    )
    rows = [
        json.loads(ln)
        for ln in (cli_sweep_dir / "manifest.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    assert len(rows) == 1
    assert rows[0]["num_agents"] == 7
    assert rows[0]["roll_call_count"] == 7
    assert "_n7_" in rows[0]["cell_id"]
