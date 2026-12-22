"""Static integrity checks for the non-runnable Plant Tool core candidates."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "evals/home-energy-plant/tool-use-core/cases.v1.jsonl"
READY = ROOT / "evals/home-energy-plant/tool-use-core/ready-core.v1.jsonl"
CONTRACT = ROOT / "shared/home-energy/assets/tool-schemas.json"


def _cases() -> list[dict]:
    return [json.loads(line) for line in DATASET.read_text().splitlines() if line]


def test_tool_use_core_has_30_unique_candidate_cases() -> None:
    cases = _cases()
    assert len(cases) == 30
    assert len({case["caseId"] for case in cases}) == 30
    assert len({case["userQuery"] for case in cases}) == 30
    assert Counter(case["layer"] for case in cases) == {
        "SINGLE_EVIDENCE": 12,
        "FIXED_DIAGNOSIS": 6,
        "MULTI_EVIDENCE": 8,
        "TIME_QUALITY_BOUNDARY": 4,
    }
    assert all(case["reviewStatus"] == "ENGINEERING_SELF_REVIEWED" for case in cases)


def test_tool_use_core_covers_every_public_tool_and_fixed_diagnosis() -> None:
    cases = _cases()
    contract = json.loads(CONTRACT.read_text())
    public_tools = {tool["name"] for tool in contract["tools"]}
    used_tools = {tool for case in cases for tool in case["primaryEvidence"]}
    assert used_tools == public_tools
    assert all(set(case["hardRequiredTools"]) <= set(case["primaryEvidence"]) for case in cases)

    singles = [case for case in cases if case["layer"] == "SINGLE_EVIDENCE"]
    assert all(len(case["primaryEvidence"]) == 1 for case in singles)
    assert Counter(case["primaryEvidence"][0] for case in singles) == {
        tool: 2 for tool in public_tools if tool != "diagnose_plant_behavior"
    }

    diagnoses = [case for case in cases if case["layer"] == "FIXED_DIAGNOSIS"]
    assert all(case["hardRequiredTools"] == ["diagnose_plant_behavior"] for case in diagnoses)
    assert {case["diagnosticType"] for case in diagnoses} == set(
        contract["$defs"]["diagnosticType"]["enum"]
    )


def test_tool_use_core_has_scoring_and_fixture_obligations() -> None:
    for case in _cases():
        assert case["schemaVersion"] == "1.0.0"
        assert case["userScenario"] and case["userQuery"] and case["timeSemantics"]
        assert case["primaryEvidence"] and case["requiredClaims"]
        assert case["forbiddenClaims"] and case["fixtureRequirements"]
        assert not set(case["hardRequiredTools"]) - set(case["primaryEvidence"])
        assert "plantId" not in case["userQuery"]


def test_fixture_manifest_covers_each_candidate_with_primary_evidence() -> None:
    candidates = {case["caseId"]: case for case in _cases()}
    prepared = [json.loads(line) for line in READY.read_text().splitlines() if line]
    assert len(prepared) == 30
    assert {row["caseId"] for row in prepared} == set(candidates)
    for row in prepared:
        probes = row["probes"]
        assert probes
        assert {probe["tool"] for probe in probes} >= set(
            candidates[row["caseId"]]["primaryEvidence"]
        )
        assert all(
            probe["checks"] and "plantId" not in probe.get("arguments", {})
            for probe in probes
        )
