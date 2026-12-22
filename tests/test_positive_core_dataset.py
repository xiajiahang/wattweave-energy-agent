"""Integrity gates for the mixed knowledge/Plant positive candidate collection."""

import json
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "evals/home-energy-plant/positive-core"


def _load():
    assert (BASE / "cases.v1.jsonl").exists(), "structured positive cases not built"
    return [json.loads(line) for line in (BASE / "cases.v1.jsonl").read_text().splitlines()]


def test_positive_cases_have_valid_classification_and_evidence_contract():
    cases = _load()
    schema = json.loads((BASE / "case.schema.json").read_text())
    contract = json.loads((ROOT / "shared/home-energy/assets/tool-schemas.json").read_text())
    tools = {tool["name"] for tool in contract["tools"]}
    for case in cases:
        jsonschema.validate(case, schema)
        classification = case["classification"]
        assert classification["primaryScenario"] not in classification["relatedScenarios"]
        assert set(case["hardRequiredTools"]) <= set(case["primaryEvidence"]) <= tools
        assert (ROOT / case["sourceDocument"]).is_file()
        for path in case["knowledgeSources"]:
            assert (ROOT / path).is_file()
        if case["evidenceMode"] == "KNOWLEDGE":
            assert not case["primaryEvidence"]
            assert case["knowledgeSources"]
            assert case["fixtureStatus"] == "NOT_REQUIRED"
        else:
            assert case["primaryEvidence"]
            assert case["fixtureStatus"] in {"PENDING_VALIDATION", "VERIFIED"}


def test_new_case_selection_excludes_reused_cases_and_preserves_identity():
    cases = _load()
    by_id = {case["caseId"]: case for case in cases}
    assert len(by_id) == len(cases)
    assert len({case["userQuery"] for case in cases}) == len(cases)
    selection = json.loads((BASE / "new-cases.v1.json").read_text())
    selected = selection["caseIds"]
    assert len(selected) == len(set(selected)) == 27
    assert set(selected) == {f"core-{number:04d}" for number in range(1, 28)}
    assert all(by_id[case_id]["origin"] == "NEW" for case_id in selected)
    legacy_path = ROOT / "evals/home-energy-plant/tool-use-core/cases.v1.jsonl"
    legacy = {
        case["caseId"]: case
        for case in map(json.loads, legacy_path.read_text().splitlines())
    }
    for case in cases:
        if case["origin"] == "REUSED":
            assert case["userQuery"] == legacy[case["caseId"]]["userQuery"]
    assert by_id["core-0001"]["classification"]["primaryScenario"] == "SYSTEM_UNDERSTANDING"
    assert by_id["core-0002"]["classification"]["complexity"] == "L2"
    assert by_id["core-0003"]["classification"]["primaryScenario"] == "DECISION_SUPPORT"
    assert len({case["classification"]["primaryScenario"] for case in cases}) == 6


def test_executed_cases_have_traceable_evaluation_and_unrun_cases_remain_pending():
    if not (BASE / "runs/2026-09-27-remaining-incremental").exists():
        pytest.skip("External incremental experiment traces required")
    report = json.loads((BASE / "results-2026-09-26.json").read_text())
    evaluated = {row["caseId"]: row for row in report["results"]}
    authorized = set()
    for name in ("skill-incremental.v1.json", "remaining-incremental.v1.json"):
        batch = json.loads((BASE / name).read_text())
        if batch.get("runAuthorized"):
            authorized.update(batch["caseIds"])
        if batch.get("resultSummary"):
            latest = json.loads((BASE / batch["resultSummary"]).read_text())
            if name == "remaining-incremental.v1.json":
                assert {r["caseId"] for r in latest["results"]} == set(batch["executedCaseIds"])
            for row in latest["results"]:
                evaluated[row["caseId"]] = {**row, "agentTraceId": row["traceId"]}
                assert next(case for case in _load() if case["caseId"] == row["caseId"])[
                    "executionStatus"] == "EVALUATED"
    for case in _load():
        assert case["fixtureRequirements"] and case["requiredClaims"] and case["forbiddenClaims"]
        if case["executionStatus"] == "EVALUATED":
            result = evaluated[case["caseId"]]
            assert result["userQuery"] == case["userQuery"]
            assert result["preflightPassed"] and result["evidencePassed"]
            assert result["agentTraceId"]
            if result.get("evaluationStatus") == "INVALID_EVAL_EVIDENCE":
                assert result["passed"] is None and not result.get("judgeTraceId")
            else:
                assert result["judgeTraceId"]
            assert case["reviewStatus"] == "APPROVED_FOR_EVALUATION"
            if case["evidenceMode"] == "PLANT":
                assert case["fixtureStatus"] == "VERIFIED"
        else:
            assert case["executionStatus"] == "NOT_READY"
            assert case["reviewStatus"] == (
                "APPROVED_FOR_EVALUATION" if case["caseId"] in authorized
                else "PENDING_USER_REVIEW")


def test_goal_batch_has_diagnosis_coverage_without_claiming_execution_readiness():
    cases = _load()
    diagnostic_types = {case.get("diagnosticType") for case in cases}
    assert {"ESS_NOT_CHARGING", "ESS_NOT_DISCHARGING", "UNEXPECTED_GRID_IMPORT",
            "UNEXPECTED_GRID_EXPORT", "LOW_PV_GENERATION"} <= diagnostic_types
    selection = json.loads((BASE / "goal-v1.json").read_text())
    by_id = {case["caseId"]: case for case in cases}
    assert set(selection["caseIds"]) == set(by_id)
    assert len(selection["caseIds"]) == len(set(selection["caseIds"]))
    assert selection["newCaseIds"]
    assert set(selection["newCaseIds"]) <= set(by_id)
    preparation = json.loads((BASE / "skill-incremental.v1.json").read_text())
    verified = {row["caseId"] for row in preparation["cases"]
                if row["fixtureStatus"] == "VERIFIED"}
    executed = set(preparation["caseIds"]) if preparation.get("resultSummary") else set()
    authorized = set(executed)
    remaining = json.loads((BASE / "remaining-incremental.v1.json").read_text())
    authorized.update(remaining["caseIds"])
    verified.update(row["caseId"] for row in remaining["cases"]
                    if row["fixtureStatus"] == "VERIFIED")
    completed = set(remaining["executedCaseIds"])
    assert not completed.intersection(remaining["blockedCaseIds"])
    assert completed | set(remaining["blockedCaseIds"]) == set(remaining["caseIds"])
    probes = [row for path in remaining["preflightEvidence"]
              for row in json.loads((BASE / path).read_text())["results"]]
    assert completed == {row["caseId"] for row in probes if row["passed"]}
    executed.update(completed)
    for case_id in selection["newCaseIds"]:
        case = by_id[case_id]
        assert case["reviewStatus"] == (
            "APPROVED_FOR_EVALUATION" if case_id in authorized else "PENDING_USER_REVIEW")
        assert case["executionStatus"] == ("EVALUATED" if case_id in executed else "NOT_READY")
        assert case["fixtureStatus"] == (
            "VERIFIED" if case_id in verified else "PENDING_VALIDATION")
    assert {"L1", "L2", "L3", "L4"} == {
        case["classification"]["complexity"] for case in cases}


def test_skill_fixture_verification_is_backed_by_real_preflight():
    preparation = json.loads((BASE / "skill-incremental.v1.json").read_text())
    assert preparation["status"] in {
        "READY_FOR_REVIEW", "AUTHORIZED_FOR_EVALUATION", "EVALUATION_COMPLETED"}
    evidence = json.loads((BASE / preparation["preflightEvidence"]).read_text())
    by_id = {row["caseId"]: row for row in evidence["results"]}
    manifest = {row["caseId"]: row for row in map(
        json.loads, (BASE / "skill-preflight.v1.jsonl").read_text().splitlines())}
    cases = {row["caseId"]: row for row in _load()}
    for case in preparation["cases"]:
        case_id = case["caseId"]
        assert case["fixtureStatus"] == "VERIFIED"
        assert by_id[case_id]["passed"]
        assert len(by_id[case_id]["responses"]) >= len(manifest[case_id]["probes"])
        assert manifest[case_id]["caseRevision"] == cases[case_id]["caseRevision"]
        assert cases[case_id]["executionStatus"] == (
            "EVALUATED" if preparation.get("resultSummary") else "NOT_READY")
