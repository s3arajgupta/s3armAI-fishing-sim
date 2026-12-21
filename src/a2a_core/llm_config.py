"""Provider-agnostic LLM presets, `LLMConfig`, YAML override merging, and `.env` loader."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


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
