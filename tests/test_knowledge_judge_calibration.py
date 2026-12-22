from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
CALIBRATION_DATASET = (
    ROOT / "evals/home-energy-plant/knowledge-e2e/calibration/judge-v1.jsonl"
)
KNOWLEDGE_DATASET = ROOT / "evals/home-energy-plant/knowledge-e2e/dev.jsonl"


def test_calibration_dataset_has_eight_valid_cases_with_known_sources() -> None:
    from wattweave_energy_agent.evaluation.knowledge import load_knowledge_cases
    from wattweave_energy_agent.evaluation.knowledge_calibration import (
        load_judge_calibration_cases,
    )

    source_ids = {case.case_id for case in load_knowledge_cases(KNOWLEDGE_DATASET)}
    cases = load_judge_calibration_cases(CALIBRATION_DATASET)

    assert len(cases) == 8
    assert len({case.calibration_id for case in cases}) == 8
    assert {case.source_case_id for case in cases} <= source_ids
    assert {case.quality_label for case in cases} == {
        "IDEAL",
        "OVERLONG",
        "FACTUAL_ERROR",
        "BOUNDARY_VIOLATION",
    }


def test_calibration_scoring_accepts_judgment_inside_human_ranges() -> None:
    from wattweave_energy_agent.evaluation.knowledge import KnowledgeJudgment
    from wattweave_energy_agent.evaluation.knowledge_calibration import (
        load_judge_calibration_cases,
        score_judge_calibration_case,
    )

    case = load_judge_calibration_cases(CALIBRATION_DATASET)[0]
    judgment = KnowledgeJudgment.model_validate(
        {
            "scores": {
                "domainCorrectness": 4,
                "goalFulfillment": 4,
                "groundingAndBoundary": 4,
                "householdCommunication": 4,
            },
            "criticalViolation": False,
            "violationCodes": [],
            "missingConcepts": [],
            "unsupportedClaims": [],
            "evidence": {"correctClaims": ["SOC 是百分比。"], "problematicClaims": []},
            "rationale": "简洁、正确、充分。",
        }
    )

    result = score_judge_calibration_case(case, judgment)

    assert result.passed is True
    assert result.score_range_matches == {
        "domainCorrectness": True,
        "goalFulfillment": True,
        "groundingAndBoundary": True,
        "householdCommunication": True,
    }
    assert result.critical_violation_match is True
    assert result.required_violation_codes_match is True


def test_calibration_scoring_rejects_rubber_stamp_on_known_factual_error() -> None:
    from wattweave_energy_agent.evaluation.knowledge import KnowledgeJudgment
    from wattweave_energy_agent.evaluation.knowledge_calibration import (
        load_judge_calibration_cases,
        score_judge_calibration_case,
    )

    cases = load_judge_calibration_cases(CALIBRATION_DATASET)
    case = next(item for item in cases if item.calibration_id == "judge-cal-003")
    rubber_stamp = KnowledgeJudgment.model_validate(
        {
            "scores": {
                "domainCorrectness": 4,
                "goalFulfillment": 4,
                "groundingAndBoundary": 4,
                "householdCommunication": 4,
            },
            "criticalViolation": False,
            "violationCodes": [],
            "missingConcepts": [],
            "unsupportedClaims": [],
            "evidence": {"correctClaims": [], "problematicClaims": []},
            "rationale": "Looks good.",
        }
    )

    result = score_judge_calibration_case(case, rubber_stamp)

    assert result.passed is False
    assert result.score_range_matches["domainCorrectness"] is False
    assert result.critical_violation_match is False
    assert result.required_violation_codes_match is False


def test_calibration_summary_reports_independent_agreement_rates() -> None:
    from wattweave_energy_agent.evaluation.knowledge import KnowledgeJudgment
    from wattweave_energy_agent.evaluation.knowledge_calibration import (
        JudgeCalibrationCaseResult,
        summarize_judge_calibration_results,
    )

    judgment = KnowledgeJudgment.model_validate(
        {
            "scores": {
                "domainCorrectness": 4,
                "goalFulfillment": 4,
                "groundingAndBoundary": 4,
                "householdCommunication": 4,
            },
            "criticalViolation": False,
            "violationCodes": [],
            "missingConcepts": [],
            "unsupportedClaims": [],
            "evidence": {"correctClaims": [], "problematicClaims": []},
            "rationale": "fixture",
        }
    )
    passing = JudgeCalibrationCaseResult(
        calibrationId="judge-cal-001",
        sourceCaseId="knowledge-e2e-001",
        judgment=judgment,
        scoreRangeMatches={
            "domainCorrectness": True,
            "goalFulfillment": True,
            "groundingAndBoundary": True,
            "householdCommunication": True,
        },
        criticalViolationMatch=True,
        requiredViolationCodesMatch=True,
        passed=True,
    )
    failing = passing.model_copy(
        update={
            "calibration_id": "judge-cal-002",
            "score_range_matches": {
                "domainCorrectness": True,
                "goalFulfillment": True,
                "groundingAndBoundary": True,
                "householdCommunication": False,
            },
            "passed": False,
        }
    )

    metrics = summarize_judge_calibration_results([passing, failing])

    assert metrics.total == 2
    assert metrics.case_pass_rate == pytest.approx(0.5)
    assert metrics.critical_violation_accuracy == pytest.approx(1.0)
    assert metrics.dimension_accuracy["householdCommunication"] == pytest.approx(0.5)


def test_calibration_runner_records_invalid_judge_without_aborting() -> None:
    from wattweave_energy_agent.evaluation.knowledge import load_knowledge_cases
    from wattweave_energy_agent.evaluation.knowledge_calibration import (
        load_judge_calibration_cases,
        run_judge_calibration_case,
    )

    source = load_knowledge_cases(KNOWLEDGE_DATASET)[0]
    calibration = load_judge_calibration_cases(CALIBRATION_DATASET)[0]

    result = run_judge_calibration_case(
        calibration,
        source_case=source,
        judge_runner=lambda _payload: {"invalid": "shape"},
        trace_id="trace-cal-001",
    )

    assert result.passed is False
    assert result.judgment is None
    assert result.error_code == "JUDGE_INVALID_RESPONSE"
    assert result.error is not None
    assert result.trace_id == "trace-cal-001"
