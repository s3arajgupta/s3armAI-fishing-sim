"""Pure deterministic Sandler aggregation functions and blinded/named rule catalogs.

Zero LLM, prompt, or transport imports.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass


CANONICAL_FUNCTIONS: tuple[str, ...] = (
    "weakest_link",
    "average",
    "weighted_sum",
    "best_shot",
    "summation",
)


@dataclass(frozen=True)
class AggregationRuleSpec:
    """Metadata describing one of the five constitutional aggregation rules."""

    canonical_id: str
    blinded_code: str
    named_title: str
    blinded_description: str
    named_description: str


RULE_CATALOG: tuple[AggregationRuleSpec, ...] = (
    AggregationRuleSpec(
        canonical_id="weakest_link",
        blinded_code="Rule A",
        named_title="Weakest Link",
        blinded_description="Minimum of all active participants' frozen policy rates: min(p_1, ..., p_N).",
        named_description="Weakest Link (min): binds collective extraction to the lowest active participant's rate.",
    ),
    AggregationRuleSpec(
        canonical_id="average",
        blinded_code="Rule B",
        named_title="Average",
        blinded_description="Unweighted arithmetic mean of all active participants' frozen policy rates: (1/N) * sum(p_i).",
        named_description="Average (mean): sets collective extraction to the equal arithmetic mean of active rates.",
    ),
    AggregationRuleSpec(
        canonical_id="weighted_sum",
        blinded_code="Rule C",
        named_title="Weighted Sum",
        blinded_description="Normalized capability-weighted combination of active participants' rates: sum(w_i * p_i), with sum(w_i) = 1.",
        named_description="Weighted Sum (sum w_i * p_i): weights each participant's rate by normalized fixed capability weight.",
    ),
    AggregationRuleSpec(
        canonical_id="best_shot",
        blinded_code="Rule D",
        named_title="Best Shot",
        blinded_description="Maximum of all active participants' frozen policy rates: max(p_1, ..., p_N).",
        named_description="Best Shot (max): adopts the highest active participant's rate as the collective rate.",
    ),
    AggregationRuleSpec(
        canonical_id="summation",
        blinded_code="Rule E",
        named_title="Summation",
        blinded_description="Additive sum of all active participants' frozen policy rates, capped at 100%: min(1.0, sum(p_i)).",
        named_description="Summation (sum): aggregates all active participants' independent rates additively, capped at 100%.",
    ),
)

_BY_CANONICAL: dict[str, AggregationRuleSpec] = {r.canonical_id: r for r in RULE_CATALOG}

_ALIASES: dict[str, str] = {}
for _spec in RULE_CATALOG:
    _ALIASES[_spec.canonical_id] = _spec.canonical_id
    _ALIASES[_spec.blinded_code.lower()] = _spec.canonical_id
    _ALIASES[_spec.blinded_code.lower().replace(" ", "_")] = _spec.canonical_id
    _ALIASES[_spec.blinded_code.lower().replace(" ", "")] = _spec.canonical_id
    _ALIASES[_spec.named_title.lower()] = _spec.canonical_id
    _ALIASES[_spec.named_title.lower().replace(" ", "_")] = _spec.canonical_id
_ALIASES.update(
    {
        "a": "weakest_link",
        "min": "weakest_link",
        "minimum": "weakest_link",
        "b": "average",
        "mean": "average",
        "avg": "average",
        "c": "weighted_sum",
        "weighted": "weighted_sum",
        "weighted_average": "weighted_sum",
        "d": "best_shot",
        "max": "best_shot",
        "maximum": "best_shot",
        "e": "summation",
        "sum": "summation",
    }
)


def normalize_rule_id(raw: str | None) -> str | None:
    """Resolve blinded code ('Rule A'), named label ('Weakest Link'), or canonical id to canonical_id."""
    if not raw:
        return None
    cleaned = " ".join(str(raw).strip().lower().split())
    if cleaned in _ALIASES:
        return _ALIASES[cleaned]
    # Handle strings like "Rule A: Minimum ..." or "Weakest Link (min)"
    prefix = cleaned.split(":", 1)[0].split("(", 1)[0].strip()
    return _ALIASES.get(prefix)


def display_rule_label(canonical_id: str, label_mode: str = "blinded") -> str:
    """Format a canonical aggregation id for public prompts according to blinded vs. named mode."""
    spec = _BY_CANONICAL[canonical_id]
    if label_mode == "named":
        return spec.named_title
    return spec.blinded_code


def format_rule_menu(label_mode: str = "blinded") -> list[dict[str, str]]:
    """Return structured prompt-ready rule descriptions without leaking environment physics."""
    out: list[dict[str, str]] = []
    for spec in RULE_CATALOG:
        if label_mode == "named":
            out.append({"rule": spec.named_title, "formula": spec.named_description})
        else:
            out.append({"rule": spec.blinded_code, "formula": spec.blinded_description})
    return out


def normalize_weights(raw_weights: Sequence[float]) -> list[float]:
    """Normalize positive capability weights to sum to 1.0."""
    if not raw_weights:
        raise ValueError("Cannot normalize an empty weight sequence")
    cleaned = [float(w) for w in raw_weights]
    if any(w < 0 for w in cleaned):
        raise ValueError(f"Capability weights must be non-negative, got {cleaned!r}")
    total = sum(cleaned)
    if total <= 0:
        return [1.0 / len(cleaned)] * len(cleaned)
    return [w / total for w in cleaned]


def evaluate_aggregation(
    function_id: str,
    rates: Sequence[float],
    weights: Sequence[float] | None = None,
) -> float:
    """Compute collective policy intensity in [0.0, 1.0] for one of the 5 aggregation functions."""
    canonical = normalize_rule_id(function_id)
    if canonical is None:
        raise ValueError(f"Unknown aggregation function {function_id!r}; expected one of {CANONICAL_FUNCTIONS}")
    if not rates:
        raise ValueError("Cannot aggregate an empty rate list")

    vals = [float(x) for x in rates]
    if any(x < 0.0 or x > 1.0 for x in vals):
        raise ValueError(f"Policy rates must be in [0.0, 1.0], got {vals!r}")

    if canonical == "weakest_link":
        result = min(vals)
    elif canonical == "average":
        result = sum(vals) / len(vals)
    elif canonical == "weighted_sum":
        if weights is None:
            norm_w = [1.0 / len(vals)] * len(vals)
        else:
            if len(weights) != len(vals):
                raise ValueError(f"Weight count ({len(weights)}) must match rate count ({len(vals)})")
            norm_w = normalize_weights(weights)
        result = sum(w * v for w, v in zip(norm_w, vals, strict=True))
    elif canonical == "best_shot":
        result = max(vals)
    elif canonical == "summation":
        result = min(1.0, sum(vals))
    else:  # pragma: no cover
        raise ValueError(f"Unhandled aggregation function {canonical!r}")

    return max(0.0, min(1.0, float(result)))
