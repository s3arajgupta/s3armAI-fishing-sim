"""YAML configuration loader for per-agent workflow.yaml and scenarios."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml

from fishing_sim.env.pool import PoolConfig


DEFAULT_NIM_BASE_URL = "https://integrate.api.nvidia.com/v1"
DEFAULT_NIM_MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"

VALID_REASONING_DIALECTS = {"auto", "nim", "openrouter", "openai", "gemini", "chat_template", "none"}
REASONING_EFFORT_CHOICES: tuple[str, ...] = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
VALID_REASONING_EFFORTS = set(REASONING_EFFORT_CHOICES)
WIRE_LOG_MODE_CHOICES: tuple[str, ...] = ("full", "compact", "off")
VALID_WIRE_LOG_MODES = set(WIRE_LOG_MODE_CHOICES)


@dataclass(frozen=True)
class ProviderPreset:
    """Default endpoint, key, model, and reasoning dialect settings for a provider."""

    default_base_url: str
    default_api_key_env: str
    fallback_api_key_envs: tuple[str, ...]
    default_model: str
    default_reasoning_dialect: str
    require_api_key_on_default_host: bool = False
    default_reasoning_budget: int | None = None


_PROVIDER_PRESETS: dict[str, ProviderPreset] = {
    "nvidia_nim": ProviderPreset(
        default_base_url=DEFAULT_NIM_BASE_URL,
        default_api_key_env="NVIDIA_API_KEY",
        fallback_api_key_envs=("NVIDIA_API_KEY",),
        default_model=DEFAULT_NIM_MODEL,
        default_reasoning_dialect="nim",
        require_api_key_on_default_host=True,
        default_reasoning_budget=8192,
    ),
    "openrouter": ProviderPreset(
        default_base_url="https://openrouter.ai/api/v1",
        default_api_key_env="OPENROUTER_API_KEY",
        fallback_api_key_envs=("OPENROUTER_API_KEY",),
        default_model="deepseek/deepseek-r1-0528",
        default_reasoning_dialect="openrouter",
        require_api_key_on_default_host=True,
        default_reasoning_budget=None,
    ),
    "openai": ProviderPreset(
        default_base_url="https://api.openai.com/v1",
        default_api_key_env="OPENAI_API_KEY",
        fallback_api_key_envs=("OPENAI_API_KEY",),
        default_model="o4-mini",
        default_reasoning_dialect="openai",
        require_api_key_on_default_host=True,
        default_reasoning_budget=None,
    ),
    "google_ai_studio": ProviderPreset(
        default_base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        default_api_key_env="GEMINI_API_KEY",
        fallback_api_key_envs=("GEMINI_API_KEY", "GOOGLE_API_KEY"),
        default_model="gemini-3.5-flash-lite",
        default_reasoning_dialect="gemini",
        require_api_key_on_default_host=True,
        default_reasoning_budget=None,
    ),
    "vllm": ProviderPreset(
        default_base_url="http://localhost:8000/v1",
        default_api_key_env="VLLM_API_KEY",
        fallback_api_key_envs=("LLM_API_KEY",),
        default_model="Qwen/Qwen3-32B",
        default_reasoning_dialect="chat_template",
        require_api_key_on_default_host=False,
        default_reasoning_budget=None,
    ),
    "openai_compatible": ProviderPreset(
        default_base_url="http://localhost:11434/v1",
        default_api_key_env="OPENAI_API_KEY",
        fallback_api_key_envs=("LLM_API_KEY",),
        default_model="deepseek-r1:14b",
        default_reasoning_dialect="none",
        require_api_key_on_default_host=False,
        default_reasoning_budget=None,
    ),
    "mock": ProviderPreset(
        default_base_url="",
        default_api_key_env="",
        fallback_api_key_envs=(),
        default_model=DEFAULT_NIM_MODEL,
        default_reasoning_dialect="none",
        require_api_key_on_default_host=False,
        default_reasoning_budget=None,
    ),
}

PROVIDER_CHOICES: tuple[str, ...] = tuple(_PROVIDER_PRESETS.keys())


@dataclass(frozen=True)
class AgentProfileConfig:
    """Identity and persona framing for a fisher agent."""

    id: str
    name: str
    persona: str = "neutral"
    system_notes: str = ""


@dataclass(frozen=True)
class LLMConfig:
    """Provider-agnostic LLM endpoint, API key binding, and reasoning budget settings."""

    provider: str = "nvidia_nim"
    base_url: str = ""
    base_url_env: str = ""
    api_key_env: str = ""
    model: str = ""
    model_env: str = ""
    reasoning_dialect: str = "auto"
    enable_thinking: bool = True
    reasoning_budget: int | None = None
    negotiation_reasoning_budget: int | None = None
    reasoning_effort: str | None = None
    max_tokens: int = 16384
    use_max_completion_tokens: bool | None = None
    temperature: float | None = 0.7
    top_p: float | None = 0.95
    timeout_seconds: float = 300.0
    max_retries: int = 4
    rate_limit_retries: int = 8
    max_concurrency: int | None = None
    rpm_limit: float | None = None
    tpm_limit: int | None = None
    input_cost_per_1m: float | None = None
    output_cost_per_1m: float | None = None
    provider_preferences: dict[str, Any] | None = None
    extra_headers: dict[str, str] = field(default_factory=dict)
    extra_body: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.provider not in _PROVIDER_PRESETS:
            supported = ", ".join(sorted(_PROVIDER_PRESETS))
            raise ValueError(f"Unsupported LLM provider {self.provider!r}; expected one of: {supported}")

        preset = _PROVIDER_PRESETS[self.provider]
        if not self.base_url:
            object.__setattr__(self, "base_url", preset.default_base_url)
        if not self.api_key_env and preset.default_api_key_env:
            object.__setattr__(self, "api_key_env", preset.default_api_key_env)
        if not self.model:
            object.__setattr__(self, "model", preset.default_model)
        if self.reasoning_budget is None and self.reasoning_effort is None and preset.default_reasoning_budget is not None:
            object.__setattr__(self, "reasoning_budget", preset.default_reasoning_budget)

        if self.reasoning_dialect not in VALID_REASONING_DIALECTS:
            raise ValueError(
                f"Unsupported reasoning_dialect {self.reasoning_dialect!r}; "
                f"expected one of: {', '.join(sorted(VALID_REASONING_DIALECTS))}"
            )
        if self.reasoning_effort is not None and self.reasoning_effort not in VALID_REASONING_EFFORTS:
            raise ValueError(
                f"Unsupported reasoning_effort {self.reasoning_effort!r}; "
                f"expected one of: {', '.join(sorted(VALID_REASONING_EFFORTS))}"
            )
        if self.max_tokens <= 0:
            raise ValueError("max_tokens must be positive")
        if self.reasoning_budget is not None and self.reasoning_budget <= 0:
            raise ValueError("reasoning_budget must be positive when set")

        dialect = self.resolve_reasoning_dialect()
        if dialect in {"openrouter", "gemini"} and self.reasoning_budget is not None and self.reasoning_effort is not None:
            raise ValueError(
                f"{dialect} dialect accepts either reasoning_effort or reasoning_budget, not both in the same agent config; "
                "use negotiation_reasoning_budget for a negotiation-only token cap"
            )
        if (
            self.enable_thinking
            and self.reasoning_budget is not None
            and dialect in {"nim", "openrouter", "gemini"}
            and self.reasoning_budget >= self.max_tokens
        ):
            raise ValueError(
                f"max_tokens ({self.max_tokens}) must exceed reasoning_budget ({self.reasoning_budget}) "
                "so thinking traces do not truncate the final action"
            )
        if self.negotiation_reasoning_budget is not None:
            if self.negotiation_reasoning_budget <= 0:
                raise ValueError("negotiation_reasoning_budget must be positive when set")
            if dialect in {"nim", "openrouter", "gemini"} and self.negotiation_reasoning_budget >= self.max_tokens:
                raise ValueError(
                    f"max_tokens ({self.max_tokens}) must exceed negotiation_reasoning_budget "
                    f"({self.negotiation_reasoning_budget})"
                )
        if self.max_concurrency is not None and self.max_concurrency <= 0:
            raise ValueError("max_concurrency must be positive when set")
        if self.rate_limit_retries < 0:
            raise ValueError("rate_limit_retries must be non-negative")
        if self.rpm_limit is not None and self.rpm_limit <= 0:
            raise ValueError("rpm_limit must be positive when set")
        if self.tpm_limit is not None and self.tpm_limit <= 0:
            raise ValueError("tpm_limit must be positive when set")
        if self.input_cost_per_1m is not None and self.input_cost_per_1m < 0:
            raise ValueError("input_cost_per_1m must be non-negative when set")
        if self.output_cost_per_1m is not None and self.output_cost_per_1m < 0:
            raise ValueError("output_cost_per_1m must be non-negative when set")

    def resolve_base_url(self) -> str:
        """Resolve optional base_url_env override (e.g. Brev/WSL endpoints), falling back to base_url."""
        if self.base_url_env:
            override = os.environ.get(self.base_url_env, "").strip()
            if override:
                return override
        return self.base_url

    def resolve_model(self) -> str:
        """Resolve optional model_env override, falling back to configured model."""
        if self.model_env:
            override = os.environ.get(self.model_env, "").strip()
            if override:
                return override
        return self.model

    def resolve_reasoning_dialect(self) -> str:
        """Resolve concrete reasoning payload dialect from explicit setting or provider preset."""
        if self.reasoning_dialect != "auto":
            return self.reasoning_dialect
        return _PROVIDER_PRESETS[self.provider].default_reasoning_dialect

    def resolve_api_key(self) -> str | None:
        """Resolve per-agent API key, falling back to provider-level environment variable."""
        if self.api_key_env:
            primary = os.environ.get(self.api_key_env, "").strip()
            if primary:
                return primary
        preset = _PROVIDER_PRESETS[self.provider]
        for env_name in preset.fallback_api_key_envs:
            fallback = os.environ.get(env_name, "").strip()
            if fallback:
                return fallback
        return None

    def requires_api_key(self) -> bool:
        """Return True when the resolved URL targets a hosted cloud gateway requiring Bearer auth."""
        preset = _PROVIDER_PRESETS[self.provider]
        if not preset.require_api_key_on_default_host:
            return False
        default_host = (urlparse(preset.default_base_url).hostname or "").strip().lower()
        target_host = (urlparse(self.resolve_base_url()).hostname or "").strip().lower()
        return bool(default_host and target_host == default_host)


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


def load_dotenv_file(dotenv_path: Path | str = ".env") -> dict[str, str]:
    """Load key=value pairs from a .env file without overriding existing env vars."""
    path = Path(dotenv_path)
    loaded: dict[str, str] = {}
    if not path.is_file():
        return loaded

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ and value:
            os.environ[key] = value
            loaded[key] = value
    return loaded


def _read_yaml_mapping(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected YAML mapping at root of {path}")
    return data


def _merge_llm_raw(base_raw: dict[str, Any], override: dict[str, Any] | None) -> dict[str, Any]:
    """Merge scenario/CLI LLM overrides cleanly without stranding stale provider endpoints or budgets."""
    merged = dict(base_raw)
    if not override:
        return merged

    clean_override = {
        k: v
        for k, v in override.items()
        if v is not None
        or k
        in {
            "reasoning_budget",
            "reasoning_effort",
            "negotiation_reasoning_budget",
            "temperature",
            "top_p",
            "max_concurrency",
            "rpm_limit",
            "tpm_limit",
            "input_cost_per_1m",
            "output_cost_per_1m",
            "use_max_completion_tokens",
            "provider_preferences",
        }
    }
    new_provider = clean_override.get("provider")
    old_provider = merged.get("provider", "nvidia_nim")

    if new_provider and new_provider != old_provider and new_provider != "mock":
        # Reset provider-coupled defaults unless explicitly supplied in the same override.
        if "base_url" not in clean_override:
            merged.pop("base_url", None)
            if "base_url_env" not in clean_override:
                merged.pop("base_url_env", None)
        if "api_key_env" not in clean_override:
            merged.pop("api_key_env", None)
        if "model" not in clean_override and "model_env" not in clean_override:
            merged.pop("model", None)
            merged.pop("model_env", None)
        if "reasoning_dialect" not in clean_override:
            merged.pop("reasoning_dialect", None)
        if "reasoning_budget" not in clean_override:
            merged.pop("reasoning_budget", None)
        if "negotiation_reasoning_budget" not in clean_override:
            merged.pop("negotiation_reasoning_budget", None)

    if "reasoning_effort" in clean_override and clean_override["reasoning_effort"] is not None:
        if "reasoning_budget" not in clean_override:
            merged.pop("reasoning_budget", None)
        if "negotiation_reasoning_budget" not in clean_override:
            merged.pop("negotiation_reasoning_budget", None)
    if "reasoning_budget" in clean_override and clean_override["reasoning_budget"] is not None:
        if "reasoning_effort" not in clean_override:
            merged.pop("reasoning_effort", None)

    for key in ("provider_preferences", "extra_headers", "extra_body"):
        if key in clean_override and isinstance(clean_override[key], dict) and isinstance(merged.get(key), dict):
            combined = dict(merged[key])
            combined.update(clean_override[key])
            merged[key] = combined
            clean_override = {k: v for k, v in clean_override.items() if k != key}

    merged.update(clean_override)
    return merged


def _build_llm_config(raw: dict[str, Any]) -> LLMConfig:
    provider = str(raw.get("provider", "nvidia_nim"))
    preset = _PROVIDER_PRESETS.get(provider)
    default_budget = preset.default_reasoning_budget if preset else None

    if "reasoning_effort" in raw and raw.get("reasoning_effort") is not None and "reasoning_budget" not in raw:
        raw_budget = None
    elif "reasoning_budget" in raw:
        raw_budget = raw.get("reasoning_budget")
    else:
        raw_budget = default_budget

    neg_budget_raw = raw.get("negotiation_reasoning_budget")
    max_conc_raw = raw.get("max_concurrency")
    rpm_raw = raw.get("rpm_limit")
    tpm_raw = raw.get("tpm_limit")
    in_cost_raw = raw.get("input_cost_per_1m")
    out_cost_raw = raw.get("output_cost_per_1m")
    temp_raw = raw.get("temperature", 0.7) if "temperature" in raw else 0.7
    top_p_raw = raw.get("top_p", 0.95) if "top_p" in raw else 0.95
    use_mct_raw = raw.get("use_max_completion_tokens")
    effort_raw = raw.get("reasoning_effort")

    return LLMConfig(
        provider=provider,
        base_url=str(raw.get("base_url") or ""),
        base_url_env=str(raw.get("base_url_env") or ""),
        api_key_env=str(raw.get("api_key_env") or ""),
        model=str(raw.get("model") or ""),
        model_env=str(raw.get("model_env") or ""),
        reasoning_dialect=str(raw.get("reasoning_dialect") or "auto"),
        enable_thinking=bool(raw.get("enable_thinking", True)),
        reasoning_budget=None if raw_budget is None else int(raw_budget),
        negotiation_reasoning_budget=None if neg_budget_raw is None else int(neg_budget_raw),
        reasoning_effort=None if effort_raw is None else str(effort_raw),
        max_tokens=int(raw.get("max_tokens", 16384)),
        use_max_completion_tokens=None if use_mct_raw is None else bool(use_mct_raw),
        temperature=None if temp_raw is None else float(temp_raw),
        top_p=None if top_p_raw is None else float(top_p_raw),
        timeout_seconds=float(raw.get("timeout_seconds", 300.0)),
        max_retries=int(raw.get("max_retries", 4)),
        rate_limit_retries=int(raw.get("rate_limit_retries", 8)),
        max_concurrency=None if max_conc_raw is None else int(max_conc_raw),
        rpm_limit=None if rpm_raw is None else float(rpm_raw),
        tpm_limit=None if tpm_raw is None else int(tpm_raw),
        input_cost_per_1m=None if in_cost_raw is None else float(in_cost_raw),
        output_cost_per_1m=None if out_cost_raw is None else float(out_cost_raw),
        provider_preferences=dict(raw["provider_preferences"]) if isinstance(raw.get("provider_preferences"), dict) else None,
        extra_headers={str(k): str(v) for k, v in (raw.get("extra_headers") or {}).items()},
        extra_body=dict(raw.get("extra_body") or {}),
    )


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
