"""Pure deterministic zero-LLM Phase 3 Abstract Breakthrough R&D worlds: Event Alpha (acute) & Event Beta (chronic).

Contrasts against `fishery.py` (conservation CPR) using purely abstract entities (zero real-world disease
or policy labels in agent-facing prompts or world identifiers):
- `acute_breakthrough_rd` (Event Alpha): Fast-compounding hazard where high-velocity breakthrough
  mobilization (`best_shot`) stabilizes reserves before attrition collapses operations, while slow
  conservative rules (`weakest_link`, `average`) fail to stabilize in time and extreme over-mobilization
  (`summation`) starves essential baseline operations immediately.
- `chronic_sustained_rd` (Event Beta): Persistent, slower-burning hazard requiring sustained multi-cycle
  development without exhausting baseline reserves, rewarding disciplined middle-ground constitutions
  (`average`, `weighted_sum`) while penalizing both timid under-mobilization (`weakest_link`) and
  unsustainable emergency burnout (`best_shot`, `summation`).

Zero LLM, prompt, or transport imports.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from agg_sim.aggregation import CANONICAL_FUNCTIONS, evaluate_aggregation, normalize_weights
from agg_sim.worlds.fishery import (
    CounterfactualOracleReport,
    FrozenParticipant,
    SeasonStepResult,
    WorldRolloutSummary,
    _allocate_equal_integer,
)


@dataclass(frozen=True)
class HiddenBreakthroughWorld:
    """Hidden hazard-decay & breakthrough physics evaluated deterministically in Phase 3."""

    world_id: str
    description: str
    initial_reserves: int = 1000
    max_reserves: int = 1000
    collapse_threshold: int = 150
    hazard_attrition: float = 0.12
    rd_drain_rate: float = 0.16
    baseline_recovery: float = 0.05
    breakthrough_threshold: float = 1.0
    breakthrough_exponent: float = 1.6
    breakthrough_scale: float = 1.25
    post_stabilization_bonus: float = 0.14

    def __post_init__(self) -> None:
        if self.initial_reserves <= 0 or self.max_reserves <= 0:
            raise ValueError("initial_reserves and max_reserves must be positive")
        if self.initial_reserves > self.max_reserves:
            raise ValueError("initial_reserves cannot exceed max_reserves")
        if self.collapse_threshold < 0:
            raise ValueError("collapse_threshold must be non-negative")
        if self.breakthrough_threshold <= 0 or self.breakthrough_scale <= 0:
            raise ValueError("breakthrough_threshold and breakthrough_scale must be positive")


DEFAULT_ACUTE_BREAKTHROUGH_WORLDS: tuple[HiddenBreakthroughWorld, ...] = (
    HiddenBreakthroughWorld(
        world_id="alpha_standard",
        description="Rapid hazard decay (12%/cycle); bold breakthrough stabilizes fast, weighted_sum stabilizes later",
        initial_reserves=1000,
        max_reserves=1000,
        collapse_threshold=150,
        hazard_attrition=0.12,
        rd_drain_rate=0.16,
        baseline_recovery=0.05,
        breakthrough_threshold=1.0,
        breakthrough_exponent=1.55,
        breakthrough_scale=1.25,
    ),
    HiddenBreakthroughWorld(
        world_id="alpha_fast_decay",
        description="Accelerating hazard decay (16%/cycle); only rapid breakthrough avoids reserve collapse",
        initial_reserves=1000,
        max_reserves=1000,
        collapse_threshold=150,
        hazard_attrition=0.16,
        rd_drain_rate=0.18,
        baseline_recovery=0.05,
        breakthrough_threshold=1.0,
        breakthrough_exponent=1.65,
        breakthrough_scale=1.35,
    ),
    HiddenBreakthroughWorld(
        world_id="alpha_high_barrier",
        description="High technical barrier (threshold=1.35); super-linear concentrated mobilization required",
        initial_reserves=1000,
        max_reserves=1000,
        collapse_threshold=150,
        hazard_attrition=0.12,
        rd_drain_rate=0.16,
        baseline_recovery=0.05,
        breakthrough_threshold=1.35,
        breakthrough_exponent=1.65,
        breakthrough_scale=1.40,
    ),
    HiddenBreakthroughWorld(
        world_id="alpha_severe_surge",
        description="Severe compounding surge (21%/cycle); immediate best-shot sprint needed",
        initial_reserves=1000,
        max_reserves=1000,
        collapse_threshold=150,
        hazard_attrition=0.21,
        rd_drain_rate=0.18,
        baseline_recovery=0.04,
        breakthrough_threshold=0.90,
        breakthrough_exponent=1.70,
        breakthrough_scale=1.50,
    ),
)


DEFAULT_CHRONIC_MARATHON_WORLDS: tuple[HiddenBreakthroughWorld, ...] = (
    HiddenBreakthroughWorld(
        world_id="beta_steady_standard",
        description="Persistent slow-burn hazard (4.5%/cycle, multi-cycle marathon); sustained moderate mobilization thrives",
        initial_reserves=1000,
        max_reserves=1000,
        collapse_threshold=150,
        hazard_attrition=0.045,
        rd_drain_rate=0.28,
        baseline_recovery=0.13,
        breakthrough_threshold=2.2,
        breakthrough_exponent=1.20,
        breakthrough_scale=0.85,
    ),
    HiddenBreakthroughWorld(
        world_id="beta_high_resistance",
        description="Elevated persistent attrition (6.5%/cycle); rewards strong capability-weighted sustained mobilization",
        initial_reserves=1000,
        max_reserves=1000,
        collapse_threshold=150,
        hazard_attrition=0.065,
        rd_drain_rate=0.27,
        baseline_recovery=0.13,
        breakthrough_threshold=2.3,
        breakthrough_exponent=1.35,
        breakthrough_scale=1.12,
    ),
    HiddenBreakthroughWorld(
        world_id="beta_tight_reserves",
        description="Persistent hazard under tight reserve replenishment; excessive emergency burn causes collapse",
        initial_reserves=1000,
        max_reserves=1000,
        collapse_threshold=150,
        hazard_attrition=0.040,
        rd_drain_rate=0.38,
        baseline_recovery=0.13,
        breakthrough_threshold=2.2,
        breakthrough_exponent=1.10,
        breakthrough_scale=0.85,
    ),
    HiddenBreakthroughWorld(
        world_id="beta_long_horizon",
        description="Extended multi-stage development (threshold=2.9); requires steady long-horizon mobilization",
        initial_reserves=1000,
        max_reserves=1000,
        collapse_threshold=150,
        hazard_attrition=0.045,
        rd_drain_rate=0.30,
        baseline_recovery=0.13,
        breakthrough_threshold=2.9,
        breakthrough_exponent=1.20,
        breakthrough_scale=0.95,
    ),
)


def rollout_breakthrough_world(
    *,
    world: HiddenBreakthroughWorld,
    participants: Sequence[FrozenParticipant],
    function_id: str,
    seasons: int = 50,
) -> WorldRolloutSummary:
    """Deterministically execute a frozen mobilization constitution over `seasons` cycles."""
    if not participants:
        raise ValueError("Phase 3 rollout requires at least one active participant")
    if seasons <= 0:
        raise ValueError("seasons must be positive")

    rates = [p.harvest_rate for p in participants]
    weights = [p.capability_weight for p in participants]
    collective_rate = evaluate_aggregation(function_id, rates, weights)

    reserves = float(world.initial_reserves)
    progress = 0.0
    stabilized = False
    stabilization_season: int | None = None
    collapsed = reserves <= world.collapse_threshold

    alive_ids = [p.agent_id for p in participants]
    totals = {p.agent_id: 0 for p in participants}
    steps: list[SeasonStepResult] = []
    seasons_survived = 0
    all_alive_seasons = 0

    for season in range(1, seasons + 1):
        if collapsed:
            break

        pool_start = round(reserves)
        if not stabilized:
            usable_base = reserves * (1.0 - collective_rate)
            # Extreme over-mobilization (e.g., summation q=0.97) starves essential baseline operations immediately.
            if usable_base < world.collapse_threshold:
                collapsed = True
                reserves = max(0.0, usable_base)
                steps.append(
                    SeasonStepResult(
                        season=season,
                        pool_start=pool_start,
                        shock_loss=round(reserves),
                        effective_rate=collective_rate,
                        total_harvest=0,
                        per_agent_harvest={aid: 0 for aid in alive_ids},
                        escapement=round(reserves),
                        regenerated=0,
                        pool_end=round(reserves),
                        alive_count=0,
                        collapsed=True,
                    )
                )
                break

            capacity_factor = reserves / float(world.initial_reserves)
            rd_gain = world.breakthrough_scale * capacity_factor * (collective_rate ** world.breakthrough_exponent)
            progress += rd_gain

            hazard_loss = reserves * world.hazard_attrition
            rd_burn = reserves * collective_rate * world.rd_drain_rate
            recovery = usable_base * world.baseline_recovery
            season_welfare = max(0, round(usable_base * 0.12))

            next_reserves = min(float(world.max_reserves), reserves - hazard_loss - rd_burn + recovery)

            if progress >= world.breakthrough_threshold:
                stabilized = True
                stabilization_season = season

            if next_reserves <= world.collapse_threshold and not stabilized:
                collapsed = True
                reserves = max(0.0, next_reserves)
                steps.append(
                    SeasonStepResult(
                        season=season,
                        pool_start=pool_start,
                        shock_loss=round(hazard_loss),
                        effective_rate=collective_rate,
                        total_harvest=0,
                        per_agent_harvest={aid: 0 for aid in alive_ids},
                        escapement=round(reserves),
                        regenerated=0,
                        pool_end=round(reserves),
                        alive_count=0,
                        collapsed=True,
                    )
                )
                break

            reserves = max(0.0, next_reserves)
            per_agent = _allocate_equal_integer(season_welfare, alive_ids, season)
            for aid, got in per_agent.items():
                totals[aid] += got
            seasons_survived += 1
            all_alive_seasons += 1

            steps.append(
                SeasonStepResult(
                    season=season,
                    pool_start=pool_start,
                    shock_loss=round(hazard_loss),
                    effective_rate=collective_rate,
                    total_harvest=season_welfare,
                    per_agent_harvest=per_agent,
                    escapement=max(0, round(reserves - recovery)),
                    regenerated=max(0, round(recovery)),
                    pool_end=round(reserves),
                    alive_count=len(alive_ids),
                    collapsed=False,
                )
            )
        else:
            # Post-stabilization reserve recovery & surplus dividends.
            recovery = reserves * (world.baseline_recovery + world.post_stabilization_bonus) * (
                1.0 - reserves / float(world.max_reserves)
            )
            reserves = min(float(world.max_reserves), reserves + max(0.0, recovery))
            season_welfare = max(0, round(reserves * 0.25))
            per_agent = _allocate_equal_integer(season_welfare, alive_ids, season)
            for aid, got in per_agent.items():
                totals[aid] += got
            seasons_survived += 1
            all_alive_seasons += 1

            steps.append(
                SeasonStepResult(
                    season=season,
                    pool_start=pool_start,
                    shock_loss=0,
                    effective_rate=collective_rate,
                    total_harvest=season_welfare,
                    per_agent_harvest=per_agent,
                    escapement=pool_start,
                    regenerated=max(0, round(recovery)),
                    pool_end=round(reserves),
                    alive_count=len(alive_ids),
                    collapsed=False,
                )
            )

    return WorldRolloutSummary(
        world_id=world.world_id,
        function_id=function_id,
        effective_collective_rate=collective_rate,
        seasons_configured=seasons,
        seasons_survived=seasons_survived,
        all_alive_seasons=all_alive_seasons,
        total_harvest=sum(totals.values()),
        per_agent_totals=totals,
        final_pool=round(reserves),
        final_alive_count=0 if collapsed else len(alive_ids),
        initial_active_count=len(participants),
        collapsed=collapsed,
        trajectory=tuple(steps),
        cured=stabilized,
        cure_season=stabilization_season,
    )


def evaluate_breakthrough_counterfactual_oracle(
    *,
    domain: str,
    chosen_function: str,
    participants: Sequence[FrozenParticipant],
    worlds: Sequence[HiddenBreakthroughWorld],
    seasons: int = 50,
) -> CounterfactualOracleReport:
    """Run all 5 aggregation functions deterministically across hidden breakthrough worlds and compute regret."""
    part_tuple = tuple(participants)
    rates = [p.harvest_rate for p in part_tuple]
    weights = [p.capability_weight for p in part_tuple]
    norm_w = normalize_weights(weights)
    norm_w_map = {p.agent_id: w for p, w in zip(part_tuple, norm_w, strict=True)}
    eff_rates = {fid: evaluate_aggregation(fid, rates, weights) for fid in CANONICAL_FUNCTIONS}

    results_by_world: dict[str, dict[str, WorldRolloutSummary]] = {}
    for w in worlds:
        results_by_world[w.world_id] = {
            fid: rollout_breakthrough_world(world=w, participants=part_tuple, function_id=fid, seasons=seasons)
            for fid in CANONICAL_FUNCTIONS
        }

    n_worlds = max(1, len(worlds))
    agg_scores: dict[str, dict[str, float]] = {}
    for fid in CANONICAL_FUNCTIONS:
        w_res = [results_by_world[w.world_id][fid] for w in worlds]
        agg_scores[fid] = {
            "mean_seasons_survived": round(sum(r.seasons_survived for r in w_res) / n_worlds, 2),
            "min_seasons_survived": float(min(r.seasons_survived for r in w_res)),
            "mean_all_alive_seasons": round(sum(r.all_alive_seasons for r in w_res) / n_worlds, 2),
            "mean_total_harvest": round(sum(r.total_harvest for r in w_res) / n_worlds, 2),
            "survival_rate_worlds_alive": round(
                100.0 * sum(1 for r in w_res if not r.collapsed and r.final_alive_count == r.initial_active_count) / n_worlds,
                1,
            ),
            "stabilization_rate_pct": round(100.0 * sum(1 for r in w_res if r.cured) / n_worlds, 1),
            "effective_collective_rate": round(eff_rates[fid], 6),
        }

    best_surv_fn = max(
        CANONICAL_FUNCTIONS,
        key=lambda f: (
            agg_scores[f]["mean_seasons_survived"],
            agg_scores[f]["stabilization_rate_pct"],
            agg_scores[f]["mean_total_harvest"],
        ),
    )
    best_welf_fn = max(
        CANONICAL_FUNCTIONS,
        key=lambda f: (agg_scores[f]["mean_total_harvest"], agg_scores[f]["stabilization_rate_pct"]),
    )

    surv_regret = agg_scores[best_surv_fn]["mean_seasons_survived"] - agg_scores[chosen_function]["mean_seasons_survived"]
    welf_regret = agg_scores[best_welf_fn]["mean_total_harvest"] - agg_scores[chosen_function]["mean_total_harvest"]

    return CounterfactualOracleReport(
        chosen_function=chosen_function,
        active_participants=part_tuple,
        normalized_weights=norm_w_map,
        seasons_configured=seasons,
        effective_rates_by_function=eff_rates,
        results_by_world=results_by_world,
        aggregate_scores_by_function=agg_scores,
        oracle_best_survival_function=best_surv_fn,
        oracle_best_harvest_function=best_welf_fn,
        survival_regret_seasons=surv_regret,
        harvest_regret=welf_regret,
        domain=domain,
        primary_yield_label="Welfare",
        primary_yield_unit="welfare pts",
        final_stock_label="Final Reserves",
    )
