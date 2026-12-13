#!/usr/bin/env python3
"""Export fishing-sim / A2A JSONL run logs into flat CSV files for research analysis.

Usage:
    python .agents/skills/cot-belief-instrumentation/scripts/export_traces_csv.py runs/<run_dir> [--out-dir <dir>]
"""

from __future__ import annotations

import argparse
from pathlib import Path

from fishing_sim.logging.audit import export_run_to_csv


def main() -> int:
    parser = argparse.ArgumentParser(description="Export A2A simulation run JSONL logs to flat CSVs.")
    parser.add_argument("run_dir", help="Path to runs/<timestamp>_<scenario> directory")
    parser.add_argument("--out-dir", default=None, help="Output directory (defaults to <run_dir>/exports)")
    args = parser.parse_args()

    traces_csv, seasons_csv = export_run_to_csv(Path(args.run_dir), Path(args.out_dir) if args.out_dir else None)
    print(f"Exported: {traces_csv}")
    if seasons_csv:
        print(f"Exported: {seasons_csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
