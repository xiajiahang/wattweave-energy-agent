#!/usr/bin/env python3
"""Validate committed KNOWLEDGE E2E JSONL datasets."""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

from wattweave_energy_agent.evaluation.knowledge import load_knowledge_cases
from wattweave_energy_agent.evaluation.knowledge_calibration import (
    load_judge_calibration_cases,
)


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    paths = sorted((root / "knowledge-e2e").glob("*.jsonl"))
    if not paths:
        print("ERROR: no knowledge-e2e datasets found", file=sys.stderr)
        return 1

    total = 0
    tags: Counter[str] = Counter()
    for path in paths:
        cases = load_knowledge_cases(path)
        total += len(cases)
        tags.update(tag for case in cases for tag in case.tags)
        print(f"PASS {path.name}: {len(cases)} cases")
    print(f"  tags: {', '.join(f'{tag}={tags[tag]}' for tag in sorted(tags))}")
    print(f"PASS knowledge-e2e datasets: {total} cases")
    calibration_paths = sorted((root / "knowledge-e2e/calibration").glob("*.jsonl"))
    calibration_total = 0
    source_ids = {
        case.case_id
        for path in paths
        for case in load_knowledge_cases(path)
    }
    for path in calibration_paths:
        cases = load_judge_calibration_cases(path)
        unknown_sources = sorted(
            {case.source_case_id for case in cases} - source_ids
        )
        if unknown_sources:
            raise ValueError(
                f"{path.name}: unknown source cases: {', '.join(unknown_sources)}"
            )
        calibration_total += len(cases)
        print(f"PASS calibration/{path.name}: {len(cases)} cases")
    print(f"PASS Judge calibration datasets: {calibration_total} cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
