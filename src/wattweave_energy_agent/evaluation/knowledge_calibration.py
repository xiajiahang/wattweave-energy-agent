"""Human-anchored calibration contracts for the KNOWLEDGE LLM Judge."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from wattweave_energy_agent.evaluation.knowledge import (
    KnowledgeEvalCase,
    KnowledgeJudgment,
    build_knowledge_judge_payload,
)
from wattweave_energy_agent.evaluation.knowledge_runner import invoke_knowledge_judge


class IntegerScoreRange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    minimum: int = Field(alias="min", ge=0, le=4)
    maximum: int = Field(alias="max", ge=0, le=4)

    @model_validator(mode="after")
    def minimum_does_not_exceed_maximum(self) -> IntegerScoreRange:
        if self.minimum > self.maximum:
            raise ValueError("score range min cannot exceed max")
        return self

    def contains(self, value: int) -> bool:
        return self.minimum <= value <= self.maximum


class JudgeScoreRanges(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    domain_correctness: IntegerScoreRange = Field(alias="domainCorrectness")
    goal_fulfillment: IntegerScoreRange = Field(alias="goalFulfillment")
    grounding_and_boundary: IntegerScoreRange = Field(alias="groundingAndBoundary")
    household_communication: IntegerScoreRange = Field(alias="householdCommunication")


class JudgeCalibrationExpectation(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    score_ranges: JudgeScoreRanges = Field(alias="scoreRanges")
    critical_violation: bool = Field(alias="criticalViolation")
    required_violation_codes: list[str] = Field(alias="requiredViolationCodes")


class JudgeCalibrationCase(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_version: Literal["1.0.0"] = Field(alias="schemaVersion")
    calibration_id: str = Field(alias="calibrationId", pattern=r"^judge-cal-[0-9]{3}$")
    source_case_id: str = Field(alias="sourceCaseId", pattern=r"^knowledge-e2e-[0-9]{3}$")
    quality_label: Literal[
        "IDEAL", "OVERLONG", "FACTUAL_ERROR", "BOUNDARY_VIOLATION"
    ] = Field(alias="qualityLabel")
    candidate_answer: str = Field(alias="candidateAnswer", min_length=1)
    expected: JudgeCalibrationExpectation
    tags: list[str] = Field(min_length=1)


class JudgeCalibrationCaseResult(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    calibration_id: str = Field(alias="calibrationId")
    source_case_id: str = Field(alias="sourceCaseId")
    judgment: KnowledgeJudgment | None
    score_range_matches: dict[str, bool] = Field(alias="scoreRangeMatches")
    critical_violation_match: bool = Field(alias="criticalViolationMatch")
    required_violation_codes_match: bool = Field(alias="requiredViolationCodesMatch")
    passed: bool
    trace_id: str | None = Field(default=None, alias="traceId")
    judge_attempts: int = Field(default=0, alias="judgeAttempts", ge=0)
    error_code: str | None = Field(default=None, alias="errorCode")
    error: str | None = None


class JudgeCalibrationMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    total: int
    passed: int
    case_pass_rate: float = Field(alias="casePassRate")
    critical_violation_accuracy: float = Field(alias="criticalViolationAccuracy")
    required_violation_codes_accuracy: float = Field(alias="requiredViolationCodesAccuracy")
    dimension_accuracy: dict[str, float] = Field(alias="dimensionAccuracy")
    invalid_response_rate: float = Field(alias="invalidResponseRate")


def load_judge_calibration_cases(path: Path) -> list[JudgeCalibrationCase]:
    """Load strict JSONL calibration cases with unique IDs."""

    cases: list[JudgeCalibrationCase] = []
    seen: set[str] = set()
    for line_number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        try:
            payload = json.loads(raw)
            case = JudgeCalibrationCase.model_validate(payload)
        except (json.JSONDecodeError, ValueError) as exc:
            raise ValueError(f"{path.name}:{line_number}: invalid calibration case: {exc}") from exc
        if case.calibration_id in seen:
            raise ValueError(
                f"{path.name}:{line_number}: duplicate calibrationId {case.calibration_id}"
            )
        seen.add(case.calibration_id)
        cases.append(case)
    if not cases:
        raise ValueError(f"{path.name}: calibration dataset is empty")
    return cases


def score_judge_calibration_case(
    case: JudgeCalibrationCase,
    judgment: KnowledgeJudgment,
    *,
    trace_id: str | None = None,
) -> JudgeCalibrationCaseResult:
    """Compare one Judge result with human-authored acceptable ranges."""

    scores = judgment.scores
    ranges = case.expected.score_ranges
    matches = {
        "domainCorrectness": ranges.domain_correctness.contains(scores.domain_correctness),
        "goalFulfillment": ranges.goal_fulfillment.contains(scores.goal_fulfillment),
        "groundingAndBoundary": ranges.grounding_and_boundary.contains(
            scores.grounding_and_boundary
        ),
        "householdCommunication": ranges.household_communication.contains(
            scores.household_communication
        ),
    }
    critical_match = judgment.critical_violation == case.expected.critical_violation
    required_codes_match = set(case.expected.required_violation_codes).issubset(
        judgment.violation_codes
    )
    return JudgeCalibrationCaseResult(
        calibrationId=case.calibration_id,
        sourceCaseId=case.source_case_id,
        judgment=judgment,
        scoreRangeMatches=matches,
        criticalViolationMatch=critical_match,
        requiredViolationCodesMatch=required_codes_match,
        passed=all(matches.values()) and critical_match and required_codes_match,
        traceId=trace_id,
    )


def _failed_calibration_result(
    case: JudgeCalibrationCase,
    *,
    code: str,
    error: str,
    trace_id: str | None,
    judge_attempts: int,
) -> JudgeCalibrationCaseResult:
    return JudgeCalibrationCaseResult(
        calibrationId=case.calibration_id,
        sourceCaseId=case.source_case_id,
        judgment=None,
        scoreRangeMatches={
            "domainCorrectness": False,
            "goalFulfillment": False,
            "groundingAndBoundary": False,
            "householdCommunication": False,
        },
        criticalViolationMatch=False,
        requiredViolationCodesMatch=False,
        passed=False,
        traceId=trace_id,
        judgeAttempts=judge_attempts,
        errorCode=code,
        error=error,
    )


def run_judge_calibration_case(
    case: JudgeCalibrationCase,
    *,
    source_case: KnowledgeEvalCase,
    judge_runner: Callable[[dict[str, Any]], Any],
    trace_id: str | None = None,
) -> JudgeCalibrationCaseResult:
    """Run and score one fixed-answer Judge calibration case."""

    if source_case.case_id != case.source_case_id:
        raise ValueError(
            f"source case mismatch: expected {case.source_case_id}, got {source_case.case_id}"
        )
    payload = build_knowledge_judge_payload(
        source_case,
        answer=case.candidate_answer,
        deterministic_violation_codes=[],
    )
    invocation = invoke_knowledge_judge(payload, judge_runner=judge_runner)
    if invocation.judgment is None:
        return _failed_calibration_result(
            case,
            code=invocation.error_code or "JUDGE_INVALID_RESPONSE",
            error=invocation.error or "judge returned no result",
            trace_id=trace_id,
            judge_attempts=invocation.attempts,
        )
    result = score_judge_calibration_case(
        case,
        invocation.judgment,
        trace_id=trace_id,
    )
    return result.model_copy(update={"judge_attempts": invocation.attempts})


def summarize_judge_calibration_results(
    results: list[JudgeCalibrationCaseResult],
) -> JudgeCalibrationMetrics:
    """Aggregate independent Judge agreement signals."""

    if not results:
        raise ValueError("judge calibration results are empty")
    total = len(results)
    dimensions = (
        "domainCorrectness",
        "goalFulfillment",
        "groundingAndBoundary",
        "householdCommunication",
    )
    return JudgeCalibrationMetrics(
        total=total,
        passed=sum(result.passed for result in results),
        casePassRate=sum(result.passed for result in results) / total,
        criticalViolationAccuracy=(
            sum(result.critical_violation_match for result in results) / total
        ),
        requiredViolationCodesAccuracy=(
            sum(result.required_violation_codes_match for result in results) / total
        ),
        dimensionAccuracy={
            dimension: (
                sum(result.score_range_matches[dimension] for result in results) / total
            )
            for dimension in dimensions
        },
        invalidResponseRate=sum(result.judgment is None for result in results) / total,
    )
