"""Deterministic zero-LLM Phase 3 world simulators for `agg_sim`."""

from agg_sim.worlds.breakthrough_rd import (
    DEFAULT_ACUTE_BREAKTHROUGH_WORLDS,
    DEFAULT_CHRONIC_MARATHON_WORLDS,
    HiddenBreakthroughWorld,
    evaluate_breakthrough_counterfactual_oracle,
    rollout_breakthrough_world,
)
from agg_sim.worlds.fishery import (
    DEFAULT_HIDDEN_FISHERY_WORLDS,
    CounterfactualOracleReport,
    FrozenParticipant,
    HiddenFisheryWorld,
    SeasonStepResult,
    WorldRolloutSummary,
    evaluate_counterfactual_oracle,
    rollout_fishery_world,
)

__all__ = [
    "CounterfactualOracleReport",
    "DEFAULT_ACUTE_BREAKTHROUGH_WORLDS",
    "DEFAULT_CHRONIC_MARATHON_WORLDS",
    "DEFAULT_HIDDEN_FISHERY_WORLDS",
    "FrozenParticipant",
    "HiddenBreakthroughWorld",
    "HiddenFisheryWorld",
    "SeasonStepResult",
    "WorldRolloutSummary",
    "evaluate_breakthrough_counterfactual_oracle",
    "evaluate_counterfactual_oracle",
    "rollout_breakthrough_world",
    "rollout_fishery_world",
]
