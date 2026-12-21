"""Shared JSONL/CSV I/O, SHA-256 hashing, git provenance, and token-usage accounting helpers."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
import subprocess
from typing import Any


def append_jsonl(path: Path, record: dict[str, Any]) -> None:
    """Append a single UTF-8 JSON object line to `path`, creating parent folders if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read a UTF-8 JSONL file into a list of dicts (returns empty list if missing)."""
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_csv_rows(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    """Write a flat UTF-8 CSV file with exact column order, ignoring extra dict keys."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def sha256_text(text: str) -> str:
    """Return full lowercase SHA-256 hex digest of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _collect_git_provenance(start_dir: Path) -> dict[str, Any]:
    """Best-effort git commit SHA and dirty flag for paper reproducibility."""
    cwd = start_dir if start_dir.is_dir() else start_dir.parent
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if head.returncode != 0:
            return {"git_commit": None, "git_dirty": None}
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        return {
            "git_commit": head.stdout.strip() or None,
            "git_dirty": bool(status.stdout.strip()) if status.returncode == 0 else None,
        }
    except (OSError, subprocess.SubprocessError):
        return {"git_commit": None, "git_dirty": None}


def _empty_usage() -> dict[str, Any]:
    return {
        "calls": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "reasoning_tokens": 0,
        "truncations": 0,
        "latency_ms": 0.0,
        "cost_usd": 0.0,
        "has_cost": False,
    }


def _sum_usage_map(usage_map: dict[str, dict[str, Any]]) -> dict[str, Any]:
    totals = _empty_usage()
    for stats in usage_map.values():
        totals["calls"] += int(stats.get("calls") or 0)
        totals["prompt_tokens"] += int(stats.get("prompt_tokens") or 0)
        totals["completion_tokens"] += int(stats.get("completion_tokens") or 0)
        totals["total_tokens"] += int(stats.get("total_tokens") or 0)
        totals["reasoning_tokens"] += int(stats.get("reasoning_tokens") or 0)
        totals["truncations"] += int(stats.get("truncations") or 0)
        totals["latency_ms"] = round(totals["latency_ms"] + float(stats.get("latency_ms") or 0.0), 2)
        if stats.get("has_cost"):
            totals["cost_usd"] = round(totals["cost_usd"] + float(stats.get("cost_usd") or 0.0), 6)
            totals["has_cost"] = True
    return totals
