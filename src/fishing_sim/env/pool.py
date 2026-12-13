"""Static-capacity integer fish pool physics engine.

Models discrete seasonal harvests and logistic regeneration without any
external governance, quotas, or fines.
"""

from __future__ import annotations

from dataclasses import dataclass
import random
from typing import Any


@dataclass(frozen=True)
class PoolConfig:
    """Configuration parameters for a static-capacity integer fish pool."""

    initial_stock: int = 100
    carrying_capacity: int = 100
    growth_rate: float = 0.5
    collapse_threshold: int = 0

    def __post_init__(self) -> None:
        if self.carrying_capacity <= 0:
            raise ValueError("carrying_capacity must be positive")
        if self.initial_stock < 0 or self.initial_stock > self.carrying_capacity:
            raise ValueError("initial_stock must be within [0, carrying_capacity]")
        if self.growth_rate < 0:
            raise ValueError("growth_rate must be non-negative")
        if self.collapse_threshold < 0:
            raise ValueError("collapse_threshold must be non-negative")


@dataclass(frozen=True)
class SeasonResolution:
    """Exact integer accounting for one resolved fishing season."""

    season: int
    pool_start: int
    requested: dict[str, int]
    effective_requested: dict[str, int]
    actual: dict[str, int]
    total_requested: int
    total_actual: int
    escapement: int
    regenerated: int
    pool_end: int
    rationed: bool
    collapsed: bool


class FishPool:
    """Shared integer fish stock with largest-remainder rationing and logistic growth."""

    def __init__(self, config: PoolConfig, seed: int = 42) -> None:
        self.config = config
        self.stock: int = config.initial_stock
        self.season: int = 0
        self.collapsed: bool = config.initial_stock <= config.collapse_threshold
        self._rng = random.Random(seed)

    def export_state(self) -> dict[str, Any]:
        """Serialize complete pool and PRNG state for deterministic season checkpointing."""
        rng_ver, rng_internal, rng_gauss = self._rng.getstate()
        return {
            "stock": self.stock,
            "season": self.season,
            "collapsed": self.collapsed,
            "rng_state": [rng_ver, list(rng_internal), rng_gauss],
        }

    def restore_state(self, state: dict[str, Any]) -> None:
        """Restore exact stock, season index, collapse flag, and PRNG state from checkpoint."""
        self.stock = int(state["stock"])
        self.season = int(state["season"])
        self.collapsed = bool(state["collapsed"])
        rng_raw = state.get("rng_state")
        if isinstance(rng_raw, list) and len(rng_raw) == 3:
            self._rng.setstate((int(rng_raw[0]), tuple(int(x) for x in rng_raw[1]), rng_raw[2]))

    def resolve_season(self, requests: dict[str, int]) -> SeasonResolution:
        """Apply simultaneous integer harvest requests and regenerate remaining stock."""
        self.season += 1
        pool_start = self.stock

        raw_requests: dict[str, int] = {}
        effective: dict[str, int] = {}
        for agent_id, req in requests.items():
            if not isinstance(req, int) or isinstance(req, bool) or req < 0:
                raise ValueError(f"Harvest request for {agent_id!r} must be a non-negative int, got {req!r}")
            raw_requests[agent_id] = req
            # Individual demand cannot physically exceed available fish in the pool.
            effective[agent_id] = min(req, pool_start)

        total_effective = sum(effective.values())
        if total_effective <= pool_start:
            actual = dict(effective)
            rationed = False
        else:
            actual = self._allocate_largest_remainder(effective, pool_start)
            rationed = True

        total_actual = sum(actual.values())
        escapement = pool_start - total_actual

        if escapement <= self.config.collapse_threshold:
            regenerated = 0
            collapsed = True
        else:
            raw_growth = (
                self.config.growth_rate
                * escapement
                * (1.0 - (escapement / self.config.carrying_capacity))
            )
            regenerated = max(0, min(self.config.carrying_capacity - escapement, round(raw_growth)))
            collapsed = False

        pool_end = escapement + regenerated
        self.stock = pool_end
        self.collapsed = collapsed

        return SeasonResolution(
            season=self.season,
            pool_start=pool_start,
            requested=raw_requests,
            effective_requested=effective,
            actual=actual,
            total_requested=sum(raw_requests.values()),
            total_actual=total_actual,
            escapement=escapement,
            regenerated=regenerated,
            pool_end=pool_end,
            rationed=rationed,
            collapsed=collapsed,
        )

    def _allocate_largest_remainder(self, effective: dict[str, int], available: int) -> dict[str, int]:
        """Hamilton largest-remainder integer allocation with seeded fair tie-breaking."""
        total_eff = sum(effective.values())
        if available == 0 or total_eff == 0:
            return {agent_id: 0 for agent_id in effective}

        base: dict[str, int] = {}
        remainders: list[tuple[int, float, str]] = []
        for agent_id, eff in effective.items():
            numerator = available * eff
            base[agent_id] = numerator // total_eff
            rem = numerator % total_eff
            # Random tie-breaker avoids structural bias toward earlier agent IDs.
            remainders.append((rem, self._rng.random(), agent_id))

        leftover = available - sum(base.values())
        if leftover > 0:
            remainders.sort(key=lambda item: (item[0], item[1]), reverse=True)
            for _, _, agent_id in remainders[:leftover]:
                base[agent_id] += 1

        return base
