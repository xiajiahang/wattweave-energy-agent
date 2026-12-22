#!/usr/bin/env python3
"""Validate every committed intent-recognition JSONL dataset."""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

from wattweave_energy_agent.evaluation.intent import load_intent_cases


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    paths = sorted((root / "intent-recognition").glob("*.jsonl"))
    if not paths:
        print("ERROR: no intent-recognition datasets found", file=sys.stderr)
        return 1
    total = 0
    for path in paths:
        cases = load_intent_cases(path)
        total += len(cases)
        print(f"PASS {path.name}: {len(cases)} cases")
        intent_counts = Counter(case.expected.intent for case in cases)
        intent_summary = sorted(((key or "NONE"), count) for key, count in intent_counts.items())
        print("  intents: " + ", ".join(f"{key}={count}" for key, count in intent_summary))
        scenario_counts = Counter(
            case.expected.diagnostic_scenario
            for case in cases
            if case.expected.diagnostic_scenario is not None
        )
        print(
            "  diagnostic scenarios: "
            + ", ".join(f"{key}={scenario_counts[key]}" for key in sorted(scenario_counts))
        )
    print(f"PASS intent-recognition datasets: {total} cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
