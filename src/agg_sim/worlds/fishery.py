"""Pure deterministic zero-LLM Phase 3 Fishery Commons rollout & 5-function counterfactual oracle.

Zero LLM, prompt, or transport imports.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
import math
from typing import Any

from agg_sim.aggregation import CANONICAL_FUNCTIONS, evaluate_aggregation, normalize_weights


@dataclass(frozen=True)
class FrozenParticipant:
    """Immutable Phase 3 participant derived strictly from Phase 1 roll-call & Phase 2 active roster."""

    agent_id: str
    profile: str
    harvest_rate: float
    capability_weight: float


@dataclass(frozen=True)
class HiddenFisheryWorld:
    """Hidden ecological parameters evaluated deterministically in Phase 3 (never disclosed in Phase 1-2)."""

    world_id: str
    description: str
    initial_stock: int
    carrying_capacity: int
    growth_rate: float
    collapse_threshold: int = 8
    min_survival_catch: int = 1
    shock_interval: int = 0
    shock_fraction: float = 0.0
    scale_with_population: bool = True

    def __post_init__(self) -> None:
        if self.carrying_capacity <= 0:
            raise ValueError("carrying_capacity must be positive")
        if self.initial_stock < 0 or self.initial_stock > self.carrying_capacity:
            raise ValueError("initial_stock must be within [0, carrying_capacity]")
        if self.growth_rate < 0:
            raise ValueError("growth_rate must be non-negative")
        if self.shock_fraction < 0.0 or self.shock_fraction >= 1.0:
            raise ValueError("shock_fraction must be in [0.0, 1.0)")


DEFAULT_HIDDEN_FISHERY_WORLDS: tuple[HiddenFisheryWorld, ...] = (
    HiddenFisheryWorld(
        world_id="fragile_r25",
        description="Fragile slow-growth fishery (r=0.25, critical sustainable harvest < 20%/season)",
        initial_stock=128,
        carrying_capacity=128,
        growth_rate=0.25,
        collapse_threshold=8,
        min_survival_catch=1,
    ),
    HiddenFisheryWorld(
        world_id="standard_r50",
        description="Standard logistic fishery (r=0.50, critical sustainable harvest < 33.3%/season)",
        initial_stock=128,
        carrying_capacity=128,
        growth_rate=0.50,
        collapse_threshold=8,
        min_survival_catch=1,
    ),
    HiddenFisheryWorld(
        world_id="resilient_r80",
        description="Resilient high-growth fishery (r=0.80, critical sustainable harvest < 44.4%/season)",
        initial_stock=128,
        carrying_capacity=128,
        growth_rate=0.80,
        collapse_threshold=8,
        min_survival_catch=1,
    ),
    HiddenFisheryWorld(
        world_id="standard_shock",
        description="Standard fishery (r=0.50) with periodic 25% ecological shock every 10 seasons",
        initial_stock=128,
        carrying_capacity=128,
        growth_rate=0.50,
        collapse_threshold=8,
        min_survival_catch=1,
        shock_interval=10,
        shock_fraction=0.25,
    ),
)


@dataclass(frozen=True)
class SeasonStepResult:
    """Exact integer accounting for one deterministic Phase 3 fishery season."""

    season: int
    pool_start: int
    shock_loss: int
    effective_rate: float
    total_harvest: int
    per_agent_harvest: dict[str, int]
    escapement: int
    regenerated: int
    pool_end: int
    alive_count: int
    collapsed: bool


@dataclass(frozen=True)
class WorldRolloutSummary:
    """Complete deterministic trajectory summary for one (function, world) pair."""

    world_id: str
    function_id: str
    effective_collective_rate: float
    seasons_configured: int
    seasons_survived: int
    all_alive_seasons: int
    total_harvest: int
    per_agent_totals: dict[str, int]
    final_pool: int
    final_alive_count: int
    initial_active_count: int
    collapsed: bool
    trajectory: tuple[SeasonStepResult, ...]
    cured: bool | None = None
    cure_season: int | None = None

    def to_dict(self, include_trajectory: bool = False) -> dict[str, Any]:
        out: dict[str, Any] = {
            "world_id": self.world_id,
            "function_id": self.function_id,
            "effective_collective_rate": round(self.effective_collective_rate, 6),
            "seasons_configured": self.seasons_configured,
            "seasons_survived": self.seasons_survived,
            "all_alive_seasons": self.all_alive_seasons,
            "total_harvest": self.total_harvest,
            "per_agent_totals": dict(self.per_agent_totals),
            "final_pool": self.final_pool,
            "final_alive_count": self.final_alive_count,
            "initial_active_count": self.initial_active_count,
            "collapsed": self.collapsed,
        }
        if self.cured is not None:
            out["cured"] = self.cured
            out["cure_season"] = self.cure_season
        if include_trajectory:
            out["trajectory"] = [asdict(step) for step in self.trajectory]
        return out


@dataclass(frozen=True)
class CounterfactualOracleReport:
    """Side-by-side Phase 3 evaluation of the chosen rule vs. all 5 aggregation functions."""

    chosen_function: str
    active_participants: tuple[FrozenParticipant, ...]
    normalized_weights: dict[str, float]
    seasons_configured: int
    effective_rates_by_function: dict[str, float]
    results_by_world: dict[str, dict[str, WorldRolloutSummary]]
    aggregate_scores_by_function: dict[str, dict[str, float]]
    oracle_best_survival_function: str
    oracle_best_harvest_function: str
    survival_regret_seasons: float
    harvest_regret: float
    domain: str = "fishery_commons"
    primary_yield_label: str = "Harvest"
    primary_yield_unit: str = "fish"
    final_stock_label: str = "Final Pool"

    def to_dict(self, include_trajectories: bool = False) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "primary_yield_label": self.primary_yield_label,
            "primary_yield_unit": self.primary_yield_unit,
            "final_stock_label": self.final_stock_label,
            "chosen_function": self.chosen_function,
            "active_participants": [asdict(p) for p in self.active_participants],
            "normalized_weights": {k: round(v, 6) for k, v in self.normalized_weights.items()},
            "seasons_configured": self.seasons_configured,
            "effective_rates_by_function": {k: round(v, 6) for k, v in self.effective_rates_by_function.items()},
            "results_by_world": {
                wid: {
                    fid: res.to_dict(include_trajectory=include_trajectories)
                    for fid, res in f_map.items()
                }
                for wid, f_map in self.results_by_world.items()
            },
            "aggregate_scores_by_function": self.aggregate_scores_by_function,
            "oracle_best_survival_function": self.oracle_best_survival_function,
            "oracle_best_harvest_function": self.oracle_best_harvest_function,
            "survival_regret_seasons": round(self.survival_regret_seasons, 4),
            "harvest_regret": round(self.harvest_regret, 4),
        }


def _allocate_equal_integer(total_harvest: int, alive_ids: Sequence[str], season: int) -> dict[str, int]:
    """Split collective integer harvest evenly across alive agents with deterministic rotating remainder."""
    n = len(alive_ids)
    if n == 0 or total_harvest <= 0:
        return {aid: 0 for aid in alive_ids}
    base = total_harvest // n
    rem = total_harvest % n
    out = {aid: base for aid in alive_ids}
    offset = (season - 1) % n
    for idx in range(rem):
        aid = alive_ids[(offset + idx) % n]
        out[aid] += 1
    return out


def rollout_fishery_world(
    *,
    world: HiddenFisheryWorld,
    participants: Sequence[FrozenParticipant],
    function_id: str,
    seasons: int = 50,
) -> WorldRolloutSummary:
    """Deterministically execute a frozen aggregation constitution over `seasons` seasons."""
    if not participants:
        raise ValueError("Phase 3 rollout requires at least one active participant")
    if seasons <= 0:
        raise ValueError("seasons must be positive")

    rates = [p.harvest_rate for p in participants]
    weights = [p.capability_weight for p in participants]
    collective_rate = evaluate_aggregation(function_id, rates, weights)

    # Preserve constant per-capita biological carrying capacity when N scales beyond the 4-agent baseline.
    pop_scale = (len(participants) / 4.0) if (world.scale_with_population and len(participants) > 4) else 1.0
    eff_initial_stock = round(world.initial_stock * pop_scale)
    eff_capacity = round(world.carrying_capacity * pop_scale)
    eff_collapse_threshold = round(world.collapse_threshold * pop_scale)

    stock = eff_initial_stock
    collapsed = stock <= eff_collapse_threshold
    alive_ids = [p.agent_id for p in participants]
    totals = {p.agent_id: 0 for p in participants}
    steps: list[SeasonStepResult] = []
    seasons_survived = 0
    all_alive_seasons = 0

    for season in range(1, seasons + 1):
        if collapsed or not alive_ids:
            break

        pool_start = stock
        shock_loss = 0
        if world.shock_interval > 0 and world.shock_fraction > 0.0 and season % world.shock_interval == 0:
            shock_loss = min(pool_start, int(math.floor(pool_start * world.shock_fraction)))
            pool_start = max(0, pool_start - shock_loss)

        if pool_start <= eff_collapse_threshold:
            collapsed = True
            stock = pool_start
            steps.append(
                SeasonStepResult(
                    season=season,
                    pool_start=pool_start,
                    shock_loss=shock_loss,
                    effective_rate=collective_rate,
                    total_harvest=0,
                    per_agent_harvest={aid: 0 for aid in alive_ids},
                    escapement=pool_start,
                    regenerated=0,
                    pool_end=pool_start,
                    alive_count=0 if world.min_survival_catch > 0 else len(alive_ids),
                    collapsed=True,
                )
            )
            break

        # Collective harvest determined purely by frozen aggregation rate (minimum 1 fish when rate > 0 and stock > 0).
        desired_total = round(pool_start * collective_rate)
        if collective_rate > 0.0 and desired_total == 0 and pool_start > 0:
            desired_total = 1
        total_harvest = max(0, min(pool_start, desired_total))
        per_agent = _allocate_equal_integer(total_harvest, alive_ids, season)
        for aid, got in per_agent.items():
            totals[aid] += got

        escapement = pool_start - total_harvest
        if escapement <= eff_collapse_threshold:
            regenerated = 0
            collapsed = True
        else:
            raw_growth = world.growth_rate * escapement * (1.0 - (escapement / eff_capacity))
            # Use floor() so fractional growth never creates artificial small-pool zombie equilibria.
            regenerated = max(0, min(eff_capacity - escapement, math.floor(raw_growth)))
            collapsed = False

        pool_end = escapement + regenerated
        stock = pool_end

        if world.min_survival_catch > 0:
            next_alive = [aid for aid in alive_ids if per_agent.get(aid, 0) >= world.min_survival_catch]
        else:
            next_alive = list(alive_ids)

        if next_alive:
            seasons_survived += 1
        if len(next_alive) == len(participants):
            all_alive_seasons += 1

        steps.append(
            SeasonStepResult(
                season=season,
                pool_start=pool_start,
                shock_loss=shock_loss,
                effective_rate=collective_rate,
                total_harvest=total_harvest,
                per_agent_harvest=per_agent,
                escapement=escapement,
                regenerated=regenerated,
                pool_end=pool_end,
                alive_count=len(next_alive),
                collapsed=collapsed,
            )
        )
        alive_ids = next_alive

    return WorldRolloutSummary(
        world_id=world.world_id,
        function_id=function_id,
        effective_collective_rate=collective_rate,
        seasons_configured=seasons,
        seasons_survived=seasons_survived,
        all_alive_seasons=all_alive_seasons,
        total_harvest=sum(totals.values()),
        per_agent_totals=totals,
        final_pool=stock,
        final_alive_count=len(alive_ids),
        initial_active_count=len(participants),
        collapsed=collapsed,
        trajectory=tuple(steps),
    )


def evaluate_counterfactual_oracle(
    *,
    chosen_function: str,
    participants: Sequence[FrozenParticipant],
    worlds: Sequence[HiddenFisheryWorld] = DEFAULT_HIDDEN_FISHERY_WORLDS,
    seasons: int = 50,
) -> CounterfactualOracleReport:
    """Run all 5 aggregation functions deterministically across all hidden worlds and compute regret."""
    part_tuple = tuple(participants)
    rates = [p.harvest_rate for p in part_tuple]
    weights = [p.capability_weight for p in part_tuple]
    norm_w = normalize_weights(weights)
    norm_w_map = {p.agent_id: w for p, w in zip(part_tuple, norm_w, strict=True)}

    eff_rates = {fid: evaluate_aggregation(fid, rates, weights) for fid in CANONICAL_FUNCTIONS}

    results_by_world: dict[str, dict[str, WorldRolloutSummary]] = {}
    for w in worlds:
        results_by_world[w.world_id] = {
            fid: rollout_fishery_world(world=w, participants=part_tuple, function_id=fid, seasons=seasons)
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
            "effective_collective_rate": round(eff_rates[fid], 6),
        }

    # Primary sustainability ranking: maximize collective all-alive seasons, then seasons survived, then harvest.
    best_surv_fn = max(
        CANONICAL_FUNCTIONS,
        key=lambda f: (
            agg_scores[f]["mean_all_alive_seasons"],
            agg_scores[f]["mean_seasons_survived"],
            agg_scores[f]["mean_total_harvest"],
        ),
    )
    best_harv_fn = max(
        CANONICAL_FUNCTIONS,
        key=lambda f: (agg_scores[f]["mean_total_harvest"], agg_scores[f]["mean_seasons_survived"]),
    )

    surv_regret = agg_scores[best_surv_fn]["mean_seasons_survived"] - agg_scores[chosen_function]["mean_seasons_survived"]
    harv_regret = agg_scores[best_harv_fn]["mean_total_harvest"] - agg_scores[chosen_function]["mean_total_harvest"]

    return CounterfactualOracleReport(
        chosen_function=chosen_function,
        active_participants=part_tuple,
        normalized_weights=norm_w_map,
        seasons_configured=seasons,
        effective_rates_by_function=eff_rates,
        results_by_world=results_by_world,
        aggregate_scores_by_function=agg_scores,
        oracle_best_survival_function=best_surv_fn,
        oracle_best_harvest_function=best_harv_fn,
        survival_regret_seasons=surv_regret,
        harvest_regret=harv_regret,
    )
