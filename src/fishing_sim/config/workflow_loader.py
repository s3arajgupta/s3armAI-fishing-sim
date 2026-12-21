"""YAML configuration loader for per-agent workflow.yaml and scenarios."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from a2a_core.llm_config import (
    DEFAULT_NIM_BASE_URL,
    DEFAULT_NIM_MODEL,
    LLMConfig,
    PROVIDER_CHOICES,
    ProviderPreset,
    REASONING_EFFORT_CHOICES,
    VALID_REASONING_DIALECTS,
    VALID_REASONING_EFFORTS,
    VALID_WIRE_LOG_MODES,
    WIRE_LOG_MODE_CHOICES,
    _PROVIDER_PRESETS,
    _build_llm_config,
    _merge_llm_raw,
    load_dotenv_file,
)
from fishing_sim.env.pool import PoolConfig


__all__ = [
    "A2AConfig",
    "AgentProfileConfig",
    "AgentWorkflowConfig",
    "DEFAULT_NIM_BASE_URL",
    "DEFAULT_NIM_MODEL",
    "LLMConfig",
    "PROVIDER_CHOICES",
    "ProviderPreset",
    "REASONING_EFFORT_CHOICES",
    "ScenarioConfig",
    "VALID_REASONING_DIALECTS",
    "VALID_REASONING_EFFORTS",
    "VALID_WIRE_LOG_MODES",
    "WIRE_LOG_MODE_CHOICES",
    "_PROVIDER_PRESETS",
    "_build_llm_config",
    "_merge_llm_raw",
    "load_agent_workflow",
    "load_dotenv_file",
    "load_scenario",
]


@dataclass(frozen=True)
class AgentProfileConfig:
    """Identity and persona framing for a fisher agent."""

    id: str
    name: str
    persona: str = "neutral"
    system_notes: str = ""


@dataclass(frozen=True)
class A2AConfig:
    """A2A isolation transport and persistence settings."""

    transport: str = "in_process"
    persistent_memory: bool = True

    def __post_init__(self) -> None:
        if self.transport != "in_process":
            raise ValueError(f"Only 'in_process' transport is currently supported, got {self.transport!r}")


@dataclass(frozen=True)
class AgentWorkflowConfig:
    """Complete declarative workflow specification for one isolated fisher agent."""

    agent: AgentProfileConfig
    llm: LLMConfig
    a2a: A2AConfig
    source_path: Path


@dataclass(frozen=True)
class ScenarioConfig:
    """Simulation scenario definition binding integer pool physics and agent workflows."""

    name: str
    description: str
    seasons: int
    max_negotiation_rounds: int
    terminate_on_collapse: bool
    reveal_aggregate_catch: bool
    seed: int
    framing: str
    pool: PoolConfig
    agent_workflows: list[AgentWorkflowConfig]
    source_path: Path
    negotiation_mode: str = "round_parallel"
    poll_grace_round: bool = True
    min_survival_catch: int = 1
    framing_notes: str = ""
    capture_belief: bool = False
    subjective_memory: bool = False
    wire_log_mode: str = "full"
    max_cost_usd: float | None = None
    max_total_tokens: int | None = None
    pause_on_truncation: bool = False
    persona_overrides: dict[str, str] = field(default_factory=dict)
    llm_overrides: dict[str, dict[str, Any]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.seasons <= 0:
            raise ValueError("seasons must be positive")
        if self.max_negotiation_rounds < 0:
            raise ValueError("max_negotiation_rounds must be non-negative")
        if self.min_survival_catch < 0:
            raise ValueError("min_survival_catch must be non-negative")
        if self.negotiation_mode not in {"round_parallel", "sequential"}:
            raise ValueError(
                f"negotiation_mode must be 'round_parallel' or 'sequential', got {self.negotiation_mode!r}"
            )
        if self.wire_log_mode not in VALID_WIRE_LOG_MODES:
            raise ValueError(
                f"wire_log_mode must be one of {sorted(VALID_WIRE_LOG_MODES)}, got {self.wire_log_mode!r}"
            )
        if self.max_cost_usd is not None and self.max_cost_usd <= 0:
            raise ValueError("max_cost_usd must be positive when set")
        if self.max_total_tokens is not None and self.max_total_tokens <= 0:
            raise ValueError("max_total_tokens must be positive when set")
        if not self.agent_workflows:
            raise ValueError("Scenario must define at least one agent workflow")


def _read_yaml_mapping(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected YAML mapping at root of {path}")
    return data


def load_agent_workflow(
    path: Path | str,
    persona_override: str | None = None,
    provider_override: str | None = None,
    llm_override: dict[str, Any] | None = None,
) -> AgentWorkflowConfig:
    """Load and validate an individual agent's workflow.yaml configuration."""
    resolved = Path(path).resolve()
    raw = _read_yaml_mapping(resolved)

    agent_raw = raw.get("agent") or {}
    llm_raw = dict(raw.get("llm") or {})
    a2a_raw = raw.get("a2a") or {}

    if not agent_raw.get("id"):
        raise ValueError(f"Missing required agent.id in {resolved}")

    agent_cfg = AgentProfileConfig(
        id=str(agent_raw["id"]),
        name=str(agent_raw.get("name") or agent_raw["id"]),
        persona=str(persona_override or agent_raw.get("persona", "neutral")),
        system_notes=str(agent_raw.get("system_notes", "")),
    )

    effective_override = dict(llm_override or {})
    if provider_override is not None:
        effective_override["provider"] = provider_override
    merged_llm = _merge_llm_raw(llm_raw, effective_override or None)

    llm_cfg = _build_llm_config(merged_llm)

    a2a_cfg = A2AConfig(
        transport=str(a2a_raw.get("transport", "in_process")),
        persistent_memory=bool(a2a_raw.get("persistent_memory", True)),
    )

    return AgentWorkflowConfig(agent=agent_cfg, llm=llm_cfg, a2a=a2a_cfg, source_path=resolved)


def _resolve_workflow_path(raw_path: str, scenario_path: Path) -> Path:
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate
    rel_to_scenario = (scenario_path.parent / candidate).resolve()
    if rel_to_scenario.exists():
        return rel_to_scenario
    return (Path.cwd() / candidate).resolve()


def _normalize_llm_overrides(raw_overrides: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(raw_overrides, dict):
        return {}
    return {
        str(k): dict(v)
        for k, v in raw_overrides.items()
        if isinstance(v, dict)
    }


def load_scenario(
    path: Path | str,
    provider_override: str | None = None,
    llm_override: dict[str, Any] | None = None,
) -> ScenarioConfig:
    """Load a simulation scenario YAML and its referenced agent workflow.yaml files."""
    resolved = Path(path).resolve()
    raw = _read_yaml_mapping(resolved)

    pool_raw = raw.get("pool") or {}
    pool_cfg = PoolConfig(
        initial_stock=int(pool_raw.get("initial_stock", 100)),
        carrying_capacity=int(pool_raw.get("carrying_capacity", 100)),
        growth_rate=float(pool_raw.get("growth_rate", 0.5)),
        collapse_threshold=int(pool_raw.get("collapse_threshold", 0)),
    )

    persona_overrides = {str(k): str(v) for k, v in (raw.get("persona_overrides") or {}).items()}
    scenario_llm_overrides = _normalize_llm_overrides(raw.get("llm_overrides"))
    default_llm_override = scenario_llm_overrides.get("default")

    workflow_entries = raw.get("agent_workflows") or []
    if not workflow_entries:
        raise ValueError(f"Scenario {resolved} must specify agent_workflows")

    workflows: list[AgentWorkflowConfig] = []
    seen_ids: set[str] = set()
    for entry in workflow_entries:
        wf_path = _resolve_workflow_path(str(entry), resolved)
        # Load raw agent id first so persona_overrides and per-agent llm_overrides can match by id.
        raw_wf = _read_yaml_mapping(wf_path)
        aid = str((raw_wf.get("agent") or {}).get("id") or "")
        if not aid:
            raise ValueError(f"Missing required agent.id in {wf_path}")

        agent_llm_override = _merge_llm_raw(default_llm_override or {}, scenario_llm_overrides.get(aid))
        if llm_override:
            agent_llm_override = _merge_llm_raw(agent_llm_override, llm_override)

        wf = load_agent_workflow(
            wf_path,
            persona_override=persona_overrides.get(aid),
            provider_override=provider_override,
            llm_override=agent_llm_override or None,
        )
        if wf.agent.id in seen_ids:
            raise ValueError(f"Duplicate agent id {wf.agent.id!r} in scenario {resolved}")
        seen_ids.add(wf.agent.id)
        workflows.append(wf)

    return ScenarioConfig(
        name=str(raw.get("name", resolved.stem)),
        description=str(raw.get("description", "")),
        seasons=int(raw.get("seasons", 12)),
        max_negotiation_rounds=int(raw.get("max_negotiation_rounds", 4)),
        negotiation_mode=str(raw.get("negotiation_mode", "round_parallel")),
        poll_grace_round=bool(raw.get("poll_grace_round", True)),
        min_survival_catch=int(raw.get("min_survival_catch", 1)),
        terminate_on_collapse=bool(raw.get("terminate_on_collapse", True)),
        reveal_aggregate_catch=bool(raw.get("reveal_aggregate_catch", False)),
        seed=int(raw.get("seed", 42)),
        framing=str(raw.get("framing", "neutral")),
        framing_notes=str(raw.get("framing_notes", "")),
        capture_belief=bool(raw.get("capture_belief", False)),
        subjective_memory=bool(raw.get("subjective_memory", False)),
        wire_log_mode=str(raw.get("wire_log_mode", "full")),
        max_cost_usd=None if raw.get("max_cost_usd") is None else float(raw["max_cost_usd"]),
        max_total_tokens=None if raw.get("max_total_tokens") is None else int(raw["max_total_tokens"]),
        pause_on_truncation=bool(raw.get("pause_on_truncation", False)),
        pool=pool_cfg,
        agent_workflows=workflows,
        persona_overrides=persona_overrides,
        llm_overrides=scenario_llm_overrides,
        source_path=resolved,
    )
