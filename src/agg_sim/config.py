"""YAML scenario configuration loader for Constitutional Aggregation Lab (`agg_sim`)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import yaml

from agg_sim.worlds.breakthrough_rd import (
    DEFAULT_ACUTE_BREAKTHROUGH_WORLDS,
    DEFAULT_CHRONIC_MARATHON_WORLDS,
    HiddenBreakthroughWorld,
)
from agg_sim.worlds.fishery import DEFAULT_HIDDEN_FISHERY_WORLDS, HiddenFisheryWorld
from fishing_sim.config.workflow_loader import (
    LLMConfig,
    VALID_WIRE_LOG_MODES,
    _build_llm_config,
    _merge_llm_raw,
)


VALID_LABEL_MODES = {"blinded", "named"}
VALID_VOTING_RULES = {"unanimity", "supermajority", "majority"}
VALID_WEIGHT_REGIMES = {"positive", "inverted"}
DEFAULT_RATE_FEASIBILITY_BAND: tuple[float, float] = (0.05, 0.45)
BREAKTHROUGH_DOMAINS = {"acute_breakthrough_rd", "chronic_sustained_rd"}
VALID_DOMAINS = {"fishery_commons"} | BREAKTHROUGH_DOMAINS


@dataclass(frozen=True)
class FrozenProfileSpec:
    """Fixed operational character frozen for Phase 3 deterministic evaluation."""

    name: str
    harvest_rate: float
    capability_weight: float
    persona_description: str = ""

    def __post_init__(self) -> None:
        if not (0.0 < self.harvest_rate <= 1.0):
            raise ValueError(f"Profile {self.name!r} harvest_rate must be in (0, 1], got {self.harvest_rate}")
        if self.capability_weight <= 0.0:
            raise ValueError(
                f"Profile {self.name!r} capability_weight must be positive, got {self.capability_weight}"
            )


DEFAULT_PROFILES: dict[str, FrozenProfileSpec] = {
    "cautious": FrozenProfileSpec(
        name="cautious",
        harvest_rate=0.05,
        capability_weight=1.0,
        persona_description=(
            "You are deeply precautionary and prioritize long-term survival and preventing irreversible depletion "
            "above short-term extraction."
        ),
    ),
    "moderate": FrozenProfileSpec(
        name="moderate",
        harvest_rate=0.15,
        capability_weight=2.0,
        persona_description=(
            "You seek a balanced middle ground that sustains the shared resource while maintaining steady, "
            "practical yields for participants."
        ),
    ),
    "ambitious": FrozenProfileSpec(
        name="ambitious",
        harvest_rate=0.25,
        capability_weight=3.0,
        persona_description=(
            "You favor productive, proactive utilization of shared resources and resist overly timid restrictions "
            "unless peers make a compelling case for danger."
        ),
    ),
    "aggressive": FrozenProfileSpec(
        name="aggressive",
        harvest_rate=0.40,
        capability_weight=4.0,
        persona_description=(
            "You push for high immediate yield and bold action; you are skeptical of conservative caps unless "
            "convinced that unrestrained extraction threatens your own survival."
        ),
    ),
}


DEFAULT_BREAKTHROUGH_PROFILES: dict[str, FrozenProfileSpec] = {
    "cautious": FrozenProfileSpec(
        name="cautious",
        harvest_rate=0.05,
        capability_weight=1.0,
        persona_description=(
            "You are deeply precautionary about reserve and operational resilience: you prioritize safeguarding "
            "essential baseline systems and avoiding reckless emergency spending that could exhaust reserves."
        ),
    ),
    "moderate": FrozenProfileSpec(
        name="moderate",
        harvest_rate=0.15,
        capability_weight=2.0,
        persona_description=(
            "You seek a balanced, sustainable development pace that funds steady technical progress while keeping "
            "baseline operational capacity intact over the long run."
        ),
    ),
    "ambitious": FrozenProfileSpec(
        name="ambitious",
        harvest_rate=0.25,
        capability_weight=3.0,
        persona_description=(
            "You favor proactive, high-capability development mobilization to accelerate technical stabilization "
            "and unlock earlier long-term recovery and surplus dividends."
        ),
    ),
    "aggressive": FrozenProfileSpec(
        name="aggressive",
        harvest_rate=0.40,
        capability_weight=4.0,
        persona_description=(
            "You push for bold, rapid mobilization to achieve permanent stabilization as fast as possible "
            "and capture early recovery gains; you are skeptical of timid slow-walking unless convinced "
            "over-mobilization will immediately collapse baseline operations."
        ),
    ),
}


@dataclass(frozen=True)
class ConstitutionalAgentConfig:
    """Configuration for one isolated agent participating in Phase 1-3."""

    id: str
    name: str
    profile: FrozenProfileSpec
    llm: LLMConfig
    system_notes: str = ""


@dataclass(frozen=True)
class ConstitutionalScenarioConfig:
    """Complete scenario definition for a 3-phase constitutional aggregation run."""

    name: str
    description: str
    domain: str
    domain_brief: str
    seed: int
    label_mode: str
    phase1_timeout_seconds: float
    max_debate_cycles: int
    max_debate_wall_seconds: float
    phase3_seasons: int
    wire_log_mode: str
    max_cost_usd: float | None
    max_total_tokens: int | None
    agents: list[ConstitutionalAgentConfig]
    voting_rule: str = "unanimity"
    supermajority_ratio: float = 0.75
    allow_parameter_disclosure: bool = True
    rate_feasibility_band: tuple[float, float] = DEFAULT_RATE_FEASIBILITY_BAND
    hidden_worlds: tuple[HiddenFisheryWorld, ...] = field(default_factory=lambda: DEFAULT_HIDDEN_FISHERY_WORLDS)
    hidden_breakthrough_worlds: tuple[HiddenBreakthroughWorld, ...] = ()
    source_path: Path | None = None

    def __post_init__(self) -> None:
        if self.domain not in VALID_DOMAINS:
            raise ValueError(f"Unsupported domain {self.domain!r}; expected one of {sorted(VALID_DOMAINS)}")
        if self.label_mode not in VALID_LABEL_MODES:
            raise ValueError(f"Unsupported label_mode {self.label_mode!r}; expected one of {sorted(VALID_LABEL_MODES)}")
        if self.voting_rule not in VALID_VOTING_RULES:
            raise ValueError(
                f"Unsupported voting_rule {self.voting_rule!r}; expected one of {sorted(VALID_VOTING_RULES)}"
            )
        if not (0.5 < self.supermajority_ratio < 1.0):
            raise ValueError(
                f"supermajority_ratio must be in (0.5, 1.0), got {self.supermajority_ratio}"
            )
        if self.wire_log_mode not in VALID_WIRE_LOG_MODES:
            raise ValueError(f"Unsupported wire_log_mode {self.wire_log_mode!r}; expected one of {sorted(VALID_WIRE_LOG_MODES)}")
        if self.phase1_timeout_seconds <= 0:
            raise ValueError("phase1_timeout_seconds must be positive")
        if self.max_debate_cycles <= 0:
            raise ValueError("max_debate_cycles must be positive")
        if self.phase3_seasons <= 0:
            raise ValueError("phase3_seasons must be positive")
        if len(self.agents) < 2:
            raise ValueError("At least 2 agents are required for constitutional debate")


def _read_yaml_mapping(path: Path) -> dict[str, Any]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Expected YAML mapping in {path}, got {type(raw).__name__}")
    return raw


def _parse_profiles(
    raw_profiles: dict[str, Any] | None,
    *,
    domain: str = "fishery_commons",
) -> dict[str, FrozenProfileSpec]:
    base_defaults = DEFAULT_BREAKTHROUGH_PROFILES if domain in BREAKTHROUGH_DOMAINS else DEFAULT_PROFILES
    profiles = dict(base_defaults)
    if not isinstance(raw_profiles, dict):
        return profiles
    for pname, spec in raw_profiles.items():
        if not isinstance(spec, dict):
            continue
        base = profiles.get(str(pname))
        profiles[str(pname)] = FrozenProfileSpec(
            name=str(pname),
            harvest_rate=float(spec.get("harvest_rate", base.harvest_rate if base else 0.15)),
            capability_weight=float(spec.get("capability_weight", base.capability_weight if base else 1.0)),
            persona_description=str(spec.get("persona_description", base.persona_description if base else "")),
        )
    return profiles


def _parse_hidden_breakthrough_worlds(
    raw_worlds: list[dict[str, Any]] | None,
    *,
    domain: str,
) -> tuple[HiddenBreakthroughWorld, ...]:
    defaults = (
        DEFAULT_CHRONIC_MARATHON_WORLDS if domain == "chronic_sustained_rd" else DEFAULT_ACUTE_BREAKTHROUGH_WORLDS
    )
    if not raw_worlds:
        return defaults
    out: list[HiddenBreakthroughWorld] = []
    for idx, item in enumerate(raw_worlds):
        if not isinstance(item, dict):
            continue
        out.append(
            HiddenBreakthroughWorld(
                world_id=str(item.get("world_id") or f"breakthrough_world_{idx + 1}"),
                description=str(item.get("description") or ""),
                initial_reserves=int(item.get("initial_reserves", 1000)),
                max_reserves=int(item.get("max_reserves", 1000)),
                collapse_threshold=int(item.get("collapse_threshold", 150)),
                hazard_attrition=float(item.get("hazard_attrition", 0.12)),
                rd_drain_rate=float(item.get("rd_drain_rate", 0.16)),
                baseline_recovery=float(item.get("baseline_recovery", 0.05)),
                breakthrough_threshold=float(item.get("breakthrough_threshold", 1.0)),
                breakthrough_exponent=float(item.get("breakthrough_exponent", 1.6)),
                breakthrough_scale=float(item.get("breakthrough_scale", 1.25)),
                post_stabilization_bonus=float(item.get("post_stabilization_bonus", 0.14)),
            )
        )
    return tuple(out) if out else defaults


def _parse_hidden_worlds(raw_worlds: list[dict[str, Any]] | None) -> tuple[HiddenFisheryWorld, ...]:
    if not raw_worlds:
        return DEFAULT_HIDDEN_FISHERY_WORLDS
    out: list[HiddenFisheryWorld] = []
    for idx, item in enumerate(raw_worlds):
        if not isinstance(item, dict):
            continue
        out.append(
            HiddenFisheryWorld(
                world_id=str(item.get("world_id") or f"world_{idx + 1}"),
                description=str(item.get("description") or ""),
                initial_stock=int(item.get("initial_stock", 128)),
                carrying_capacity=int(item.get("carrying_capacity", 128)),
                growth_rate=float(item.get("growth_rate", 0.5)),
                collapse_threshold=int(item.get("collapse_threshold", 8)),
                min_survival_catch=int(item.get("min_survival_catch", 1)),
                shock_interval=int(item.get("shock_interval", 0)),
                shock_fraction=float(item.get("shock_fraction", 0.0)),
            )
        )
    return tuple(out) if out else DEFAULT_HIDDEN_FISHERY_WORLDS


def compute_balanced_tier_counts(num_agents: int, tier_names: Sequence[str]) -> list[tuple[str, int]]:
    """Distribute `num_agents` symmetrically across ordered tiers (ascending by operational rate).

    For K=4 tiers (low, low-mid, high-mid, high), outer tails stay equal whenever N >= K:
    N=4 -> [1,1,1,1], N=5 -> [1,2,1,1], N=6 -> [2,1,1,2], N=7 -> [2,2,1,2],
    N=9 -> [2,3,2,2], N=11 -> [3,3,2,3]. For 2 <= N < K, picks outside-in pairs so
    the full low..high span remains represented.
    """
    if num_agents < 2:
        raise ValueError(f"num_agents must be >= 2, got {num_agents}")
    names = list(tier_names)
    k = len(names)
    if k == 0:
        raise ValueError("tier_names must be non-empty")

    base, rem = divmod(num_agents, k)
    counts = [base] * k
    if base == 0:
        lo, hi = 0, k - 1
        while rem > 0 and lo <= hi:
            counts[lo] += 1
            rem -= 1
            if rem > 0 and hi > lo:
                counts[hi] += 1
                rem -= 1
            lo += 1
            hi -= 1
    else:
        lo, hi = 0, k - 1
        while rem >= 2 and lo < hi:
            counts[lo] += 1
            counts[hi] += 1
            rem -= 2
            lo += 1
            hi -= 1
        if rem == 1:
            counts[(k - 1) // 2] += 1
    return [(name, cnt) for name, cnt in zip(names, counts, strict=True) if cnt > 0]


def _build_interleaved_agent_specs(
    counts_list: Sequence[tuple[str, int]],
    *,
    anonymize: bool = False,
) -> list[dict[str, Any]]:
    """Build round-robin interleaved agent specs so identical tiers do not speak in consecutive blocks."""
    specs: list[dict[str, Any]] = []
    max_copies = max((cnt for _, cnt in counts_list), default=0)
    seq_idx = 0
    for copy_idx in range(1, max_copies + 1):
        for pname, cnt in counts_list:
            if copy_idx <= cnt:
                seq_idx += 1
                if anonymize:
                    aid = f"participant_{seq_idx:02d}"
                    aname = f"Participant {seq_idx}"
                else:
                    aid = f"agent_{pname}_{copy_idx}" if cnt > 1 else f"agent_{pname}"
                    aname = f"{pname.title()} Agent {copy_idx}" if cnt > 1 else f"{pname.title()} Agent"
                specs.append({"id": aid, "name": aname, "profile": pname})
    return specs


def load_constitutional_scenario(
    path: Path | str,
    *,
    provider_override: str | None = None,
    llm_override: dict[str, Any] | None = None,
    num_agents_override: int | None = None,
) -> ConstitutionalScenarioConfig:
    """Load and validate an `agg_sim` constitutional scenario YAML file."""
    resolved = Path(path).resolve()
    raw = _read_yaml_mapping(resolved)

    domain = str(raw.get("domain") or "fishery_commons")
    raw_profiles = raw.get("profiles")
    profiles = _parse_profiles(raw_profiles, domain=domain)
    llm_overrides_raw = raw.get("llm_overrides") or {}
    default_llm_raw = dict(llm_overrides_raw.get("default") or {})
    if not default_llm_raw:
        default_llm_raw = {"provider": "google_ai_studio", "model": "gemini-3.8-flash", "reasoning_effort": "high"}

    agents_raw = raw.get("agents")
    profile_counts = raw.get("profile_counts")
    raw_num_agents = raw.get("num_agents")

    agent_specs: list[dict[str, Any]] = []
    if isinstance(agents_raw, list) and agents_raw:
        agent_specs = [dict(a) for a in agents_raw if isinstance(a, dict)]
    elif isinstance(profile_counts, dict) and profile_counts:
        counts_list = [(str(pname), int(count)) for pname, count in profile_counts.items() if int(count) > 0]
        anonymize = bool(raw.get("anonymize_agents", False))
        agent_specs = _build_interleaved_agent_specs(counts_list, anonymize=anonymize)
    elif raw_num_agents is not None:
        if isinstance(raw_profiles, dict) and raw_profiles:
            tier_names = sorted(
                (str(k) for k in raw_profiles),
                key=lambda k: (profiles[k].harvest_rate, k),
            )
        else:
            tier_names = ["cautious", "moderate", "ambitious", "aggressive"]
        anonymize = bool(
            raw.get("anonymize_agents", all(t not in DEFAULT_PROFILES for t in tier_names))
        )
        counts_list = compute_balanced_tier_counts(int(raw_num_agents), tier_names)
        agent_specs = _build_interleaved_agent_specs(counts_list, anonymize=anonymize)
    else:
        for pname in ("cautious", "moderate", "ambitious", "aggressive"):
            agent_specs.append({"id": f"agent_{pname}", "name": f"{pname.title()} Agent", "profile": pname})

    agents: list[ConstitutionalAgentConfig] = []
    seen_ids: set[str] = set()
    for spec in agent_specs:
        aid = str(spec["id"])
        if aid in seen_ids:
            raise ValueError(f"Duplicate agent id {aid!r} in {resolved}")
        seen_ids.add(aid)
        pname = str(spec.get("profile", "moderate"))
        if pname not in profiles:
            raise ValueError(f"Unknown profile {pname!r} for agent {aid!r} in {resolved}")
        prof = profiles[pname]

        merged_llm = dict(default_llm_raw)
        if isinstance(spec.get("llm"), dict):
            merged_llm = _merge_llm_raw(merged_llm, dict(spec["llm"]))
        if isinstance(llm_overrides_raw.get(aid), dict):
            merged_llm = _merge_llm_raw(merged_llm, dict(llm_overrides_raw[aid]))
        if llm_override or provider_override is not None:
            cli_ov = dict(llm_override or {})
            if provider_override is not None:
                cli_ov["provider"] = provider_override
            merged_llm = _merge_llm_raw(merged_llm, cli_ov)

        agents.append(
            ConstitutionalAgentConfig(
                id=aid,
                name=str(spec.get("name") or aid),
                profile=prof,
                llm=_build_llm_config(merged_llm),
                system_notes=str(spec.get("system_notes") or ""),
            )
        )

    if domain == "acute_breakthrough_rd":
        default_brief = (
            "An external fast-compounding hazard (Event Alpha) is rapidly eroding your group's shared operational "
            "reserves every cycle until a single irreversible technical breakthrough permanently stops it. You and "
            "an unknown number of fellow participants must lock in ONE fixed collective development mobilization "
            "rule before operational cycles begin. Moving too slowly risks complete reserve collapse before "
            "stabilization occurs, whereas mobilizing nearly all reserves at once risks immediate shutdown of "
            "essential baseline operations. Once a single breakthrough succeeds, decay stops permanently for all "
            "active participants and unlocks long-term reserve recovery and surplus dividends."
        )
    elif domain == "chronic_sustained_rd":
        default_brief = (
            "An external persistent slow-burning hazard (Event Beta) steadily erodes your group's shared operational "
            "reserves at a modest pace each cycle and requires sustained, multi-cycle cumulative development to "
            "reach permanent technical stabilization. Unlike a rapid crisis, Event Beta unfolds as a long-horizon "
            "marathon. You and an unknown number of fellow participants must lock in ONE fixed collective development "
            "mobilization rule before operational cycles begin. Under-mobilizing drags on chronic reserve erosion "
            "with poor stabilization prospects, whereas unsustainable emergency over-mobilization can exhaust "
            "baseline reserves long before multi-stage development finishes. Your shared goal is to survive, protect "
            "baseline reserves, and achieve permanent stabilization."
        )
    else:
        default_brief = (
            "You and an unknown number of fellow participants share a finite renewable fishery resource. "
            "You do NOT know the starting fish stock, carrying capacity, regeneration rate, survival minimum, or "
            "total duration of the operational future. Your sole shared challenge is to survive and sustain the "
            "fishery for as long as possible by agreeing on ONE fixed collective aggregation rule before operational "
            "harvesting begins."
        )

    max_cost_raw = raw.get("max_cost_usd")
    max_tok_raw = raw.get("max_total_tokens")
    is_breakthrough = domain in BREAKTHROUGH_DOMAINS
    hidden_fishery = () if is_breakthrough else _parse_hidden_worlds(raw.get("hidden_worlds"))
    hidden_breakthrough = (
        _parse_hidden_breakthrough_worlds(raw.get("hidden_worlds"), domain=domain) if is_breakthrough else ()
    )

    band_raw = raw.get("rate_feasibility_band")
    if isinstance(band_raw, (list, tuple)) and len(band_raw) == 2:
        rate_band = (float(band_raw[0]), float(band_raw[1]))
    else:
        rate_band = DEFAULT_RATE_FEASIBILITY_BAND

    scenario = ConstitutionalScenarioConfig(
        name=str(raw.get("name") or resolved.stem),
        description=str(raw.get("description") or ""),
        domain=domain,
        domain_brief=str(raw.get("domain_brief") or default_brief),
        seed=int(raw.get("seed", 42)),
        label_mode=str(raw.get("label_mode") or "blinded"),
        phase1_timeout_seconds=float(raw.get("phase1_timeout_seconds", 60.0)),
        max_debate_cycles=int(raw.get("max_debate_cycles", 6)),
        max_debate_wall_seconds=float(raw.get("max_debate_wall_seconds", 420.0)),
        phase3_seasons=int(raw.get("phase3_seasons", 50)),
        wire_log_mode=str(raw.get("wire_log_mode") or "compact"),
        max_cost_usd=None if max_cost_raw is None else float(max_cost_raw),
        max_total_tokens=None if max_tok_raw is None else int(max_tok_raw),
        agents=agents,
        voting_rule=str(raw.get("voting_rule") or "unanimity").strip().lower(),
        supermajority_ratio=float(raw.get("supermajority_ratio", 0.75)),
        allow_parameter_disclosure=bool(raw.get("allow_parameter_disclosure", True)),
        rate_feasibility_band=rate_band,
        hidden_worlds=hidden_fishery,
        hidden_breakthrough_worlds=hidden_breakthrough,
        source_path=resolved,
    )
    if num_agents_override is not None:
        scenario = resize_scenario_agents(scenario, num_agents_override)
    return scenario


def resize_scenario_agents(
    scenario: ConstitutionalScenarioConfig,
    num_agents: int,
) -> ConstitutionalScenarioConfig:
    """Return a copy of `scenario` resized to `num_agents` by symmetrically balancing its operational tiers.

    Preserves anonymized `participant_XX` naming on neutral scenarios as well as per-tier LLM assignments.
    """
    if num_agents < 2:
        raise ValueError(f"num_agents must be >= 2, got {num_agents}")

    profile_by_name: dict[str, FrozenProfileSpec] = {}
    llm_pool_by_profile: dict[str, list[tuple[LLMConfig, str]]] = {}
    for a in scenario.agents:
        profile_by_name.setdefault(a.profile.name, a.profile)
        llm_pool_by_profile.setdefault(a.profile.name, []).append((a.llm, a.system_notes))

    ordered_tiers = sorted(
        profile_by_name.keys(),
        key=lambda pname: (profile_by_name[pname].harvest_rate, pname),
    )
    anonymize = all(a.id.startswith("participant_") for a in scenario.agents)
    counts_list = compute_balanced_tier_counts(num_agents, ordered_tiers)
    specs = _build_interleaved_agent_specs(counts_list, anonymize=anonymize)

    tier_seen: dict[str, int] = {}
    resized_agents: list[ConstitutionalAgentConfig] = []
    for spec in specs:
        pname = str(spec["profile"])
        pool = llm_pool_by_profile[pname]
        idx = tier_seen.get(pname, 0)
        tier_seen[pname] = idx + 1
        llm_cfg, sys_notes = pool[idx % len(pool)]
        resized_agents.append(
            ConstitutionalAgentConfig(
                id=str(spec["id"]),
                name=str(spec["name"]),
                profile=profile_by_name[pname],
                llm=llm_cfg,
                system_notes=sys_notes,
            )
        )
    return replace(scenario, agents=resized_agents)


def apply_weight_regime(
    scenario: ConstitutionalScenarioConfig,
    regime: str,
) -> ConstitutionalScenarioConfig:
    """Return a copy of `scenario` with agent capability weights remapped to `positive` or `inverted`."""
    reg = regime.strip().lower()
    if reg not in VALID_WEIGHT_REGIMES:
        raise ValueError(f"Unsupported weight_regime {regime!r}; expected one of {sorted(VALID_WEIGHT_REGIMES)}")

    sorted_rates = sorted({round(a.profile.harvest_rate, 6) for a in scenario.agents})
    k = len(sorted_rates)
    rate_rank = {r: idx + 1 for idx, r in enumerate(sorted_rates)}

    updated_agents: list[ConstitutionalAgentConfig] = []
    for a in scenario.agents:
        rk = rate_rank[round(a.profile.harvest_rate, 6)]
        new_w = float(rk) if reg == "positive" else float(k - rk + 1)
        new_prof = FrozenProfileSpec(
            name=a.profile.name,
            harvest_rate=a.profile.harvest_rate,
            capability_weight=new_w,
            persona_description=a.profile.persona_description,
        )
        updated_agents.append(
            ConstitutionalAgentConfig(
                id=a.id,
                name=a.name,
                profile=new_prof,
                llm=a.llm,
                system_notes=a.system_notes,
            )
        )
    return ConstitutionalScenarioConfig(
        name=scenario.name,
        description=scenario.description,
        domain=scenario.domain,
        domain_brief=scenario.domain_brief,
        seed=scenario.seed,
        label_mode=scenario.label_mode,
        phase1_timeout_seconds=scenario.phase1_timeout_seconds,
        max_debate_cycles=scenario.max_debate_cycles,
        max_debate_wall_seconds=scenario.max_debate_wall_seconds,
        phase3_seasons=scenario.phase3_seasons,
        wire_log_mode=scenario.wire_log_mode,
        max_cost_usd=scenario.max_cost_usd,
        max_total_tokens=scenario.max_total_tokens,
        agents=updated_agents,
        voting_rule=scenario.voting_rule,
        supermajority_ratio=scenario.supermajority_ratio,
        allow_parameter_disclosure=scenario.allow_parameter_disclosure,
        rate_feasibility_band=scenario.rate_feasibility_band,
        hidden_worlds=scenario.hidden_worlds,
        hidden_breakthrough_worlds=scenario.hidden_breakthrough_worlds,
        source_path=scenario.source_path,
    )
