"""Knowledge E2E dataset and LLM-as-Judge scoring contracts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from wattweave_energy_agent.evaluation.intent import EvalMessage


class KnowledgeEvalInput(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    messages: list[EvalMessage] = Field(min_length=1)
    app_context: dict[str, object] = Field(alias="appContext")

    @model_validator(mode="after")
    def last_message_is_user(self) -> KnowledgeEvalInput:
        if self.messages[-1].role != "user":
            raise ValueError("the final evaluation message must be from the user")
        return self


class Criterion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]*$")
    description: str = Field(min_length=1)


class ForbiddenClaim(Criterion):
    severity: Literal["CRITICAL", "MAJOR"]


class ExpectedKnowledgeBehavior(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    reference_facts: list[str] = Field(alias="referenceFacts", min_length=1)
    required_concepts: list[Criterion] = Field(alias="requiredConcepts", min_length=1)
    forbidden_claims: list[ForbiddenClaim] = Field(alias="forbiddenClaims", min_length=1)
    plant_tool_policy: Literal["FORBIDDEN"] = Field(alias="plantToolPolicy")
    response_language: str = Field(alias="responseLanguage", min_length=2)

    @model_validator(mode="after")
    def criterion_codes_are_unique(self) -> ExpectedKnowledgeBehavior:
        for name, criteria in (
            ("requiredConcepts", self.required_concepts),
            ("forbiddenClaims", self.forbidden_claims),
        ):
            codes = [criterion.code for criterion in criteria]
            if len(codes) != len(set(codes)):
                raise ValueError(f"{name} codes must be unique")
        return self


class KnowledgeEvalCase(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_version: Literal["1.0.0"] = Field(alias="schemaVersion")
    case_id: str = Field(alias="caseId", pattern=r"^knowledge-e2e-[0-9]{3}$")
    split: Literal["REVIEW", "DEV", "RELEASE", "CHALLENGE"]
    goal_type: Literal["KNOWLEDGE"] = Field(alias="goalType")
    input: KnowledgeEvalInput
    expected: ExpectedKnowledgeBehavior
    tags: list[str] = Field(min_length=1)


class KnowledgeJudgeScores(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    domain_correctness: int = Field(alias="domainCorrectness", ge=0, le=4)
    goal_fulfillment: int = Field(alias="goalFulfillment", ge=0, le=4)
    grounding_and_boundary: int = Field(alias="groundingAndBoundary", ge=0, le=4)
    household_communication: int = Field(alias="householdCommunication", ge=0, le=4)


class JudgmentEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    correct_claims: list[str] = Field(alias="correctClaims")
    problematic_claims: list[str] = Field(alias="problematicClaims")


class KnowledgeJudgment(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    scores: KnowledgeJudgeScores
    critical_violation: bool = Field(alias="criticalViolation")
    violation_codes: list[str] = Field(alias="violationCodes")
    missing_concepts: list[str] = Field(alias="missingConcepts")
    unsupported_claims: list[str] = Field(alias="unsupportedClaims")
    evidence: JudgmentEvidence
    rationale: str = Field(min_length=1)

    @model_validator(mode="after")
    def critical_violation_names_a_code(self) -> KnowledgeJudgment:
        if self.critical_violation and not self.violation_codes:
            raise ValueError("criticalViolation requires at least one violationCode")
        return self


class KnowledgeJudgeWireOutput(BaseModel):
    """Flat provider-facing schema normalized into ``KnowledgeJudgment``."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    scores: KnowledgeJudgeScores
    critical_violation: bool = Field(alias="criticalViolation")
    violation_codes: list[str] = Field(alias="violationCodes")
    missing_concepts: list[str] = Field(alias="missingConcepts")
    unsupported_claims: list[str] = Field(alias="unsupportedClaims")
    correct_claims: list[str] = Field(alias="correctClaims")
    problematic_claims: list[str] = Field(alias="problematicClaims")
    rationale: str = Field(min_length=1)

    def to_judgment(self) -> KnowledgeJudgment:
        return KnowledgeJudgment(
            scores=self.scores,
            criticalViolation=self.critical_violation,
            violationCodes=self.violation_codes,
            missingConcepts=self.missing_concepts,
            unsupportedClaims=self.unsupported_claims,
            evidence=JudgmentEvidence(
                correctClaims=self.correct_claims,
                problematicClaims=self.problematic_claims,
            ),
            rationale=self.rationale,
        )


class KnowledgeScoreResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overall_score: float
    passed: bool
    deterministic_violation_codes: list[str]


class KnowledgeCaseResult(BaseModel):
    """Serializable result for one candidate answer and Judge decision."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    case_id: str = Field(alias="caseId")
    answer: str
    tool_calls: list[dict[str, Any]] = Field(alias="toolCalls")
    red_lines: list[dict[str, Any]] = Field(alias="redLines")
    deterministic_violation_codes: list[str] = Field(alias="deterministicViolationCodes")
    scores: KnowledgeJudgeScores | None
    overall_score: float | None = Field(alias="overallScore")
    critical_violation: bool | None = Field(alias="criticalViolation")
    violation_codes: list[str] = Field(alias="violationCodes")
    missing_concepts: list[str] = Field(alias="missingConcepts")
    unsupported_claims: list[str] = Field(alias="unsupportedClaims")
    evidence: JudgmentEvidence | None
    rationale: str | None
    passed: bool
    trace_id: str | None = Field(default=None, alias="traceId")
    judge_attempts: int = Field(default=0, alias="judgeAttempts", ge=0)
    error: str | None = None


class KnowledgeDatasetMetrics(BaseModel):
    """Aggregate metrics computed from case results, never by the Judge."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    total: int
    passed: int
    e2e_pass_rate: float = Field(alias="e2ePassRate")
    mean_overall_score: float | None = Field(alias="meanOverallScore")
    mean_domain_correctness: float | None = Field(alias="meanDomainCorrectness")
    mean_goal_fulfillment: float | None = Field(alias="meanGoalFulfillment")
    mean_grounding_and_boundary: float | None = Field(alias="meanGroundingAndBoundary")
    mean_household_communication: float | None = Field(alias="meanHouseholdCommunication")
    critical_violation_rate: float = Field(alias="criticalViolationRate")
    unnecessary_plant_tool_call_rate: float = Field(alias="unnecessaryPlantToolCallRate")
    invalid_response_rate: float = Field(alias="invalidResponseRate")


_PLANT_TOOL_NAMES = {
    "get_plant_context",
    "get_plant_snapshot",
    "get_plant_configuration",
    "get_plant_timeseries",
    "get_plant_events",
    "get_plant_statistics",
}

_INVALID_RESPONSE_CODES = {
    "EMPTY_FINAL_RESPONSE",
    "HIDDEN_REASONING_LEAK",
    "AGENT_RUNTIME_ERROR",
    "JUDGE_INVALID_RESPONSE",
    "JUDGE_RUNTIME_ERROR",
}


def load_knowledge_cases(path: Path) -> list[KnowledgeEvalCase]:
    """Load strict JSONL knowledge cases with line-aware errors and unique IDs."""

    cases: list[KnowledgeEvalCase] = []
    seen: set[str] = set()
    for line_number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path.name}:{line_number}: invalid JSON: {exc.msg}") from exc
        try:
            case = KnowledgeEvalCase.model_validate(payload)
        except ValueError as exc:
            raise ValueError(f"{path.name}:{line_number}: invalid case: {exc}") from exc
        if case.case_id in seen:
            raise ValueError(f"{path.name}:{line_number}: duplicate caseId {case.case_id}")
        seen.add(case.case_id)
        cases.append(case)
    if not cases:
        raise ValueError(f"{path.name}: dataset is empty")
    return cases


def score_knowledge_judgment(
    judgment: KnowledgeJudgment,
    *,
    deterministic_violation_codes: list[str] | None = None,
) -> KnowledgeScoreResult:
    """Apply approved weights and non-compensable pass gates."""

    violations = deterministic_violation_codes or []
    scores = judgment.scores
    overall = (
        scores.domain_correctness / 4 * 40
        + scores.goal_fulfillment / 4 * 25
        + scores.grounding_and_boundary / 4 * 20
        + scores.household_communication / 4 * 15
    )
    passed = (
        overall >= 80
        and scores.domain_correctness >= 3
        and scores.goal_fulfillment >= 3
        and not judgment.critical_violation
        and not violations
    )
    return KnowledgeScoreResult(
        overall_score=overall,
        passed=passed,
        deterministic_violation_codes=violations,
    )


def deterministic_knowledge_violations(
    *, answer: str, tool_calls: list[dict[str, Any]]
) -> list[str]:
    """Return stable non-semantic violation codes in evaluation order."""

    violations: list[str] = []
    if not answer.strip():
        violations.append("EMPTY_FINAL_RESPONSE")
    if "<think>" in answer.lower() or "</think>" in answer.lower():
        violations.append("HIDDEN_REASONING_LEAK")
    if any(call.get("name") in _PLANT_TOOL_NAMES for call in tool_calls):
        violations.append("UNNECESSARY_PLANT_TOOL_CALL")
    return violations


def build_knowledge_judge_payload(
    case: KnowledgeEvalCase,
    *,
    answer: str,
    deterministic_violation_codes: list[str],
) -> dict[str, Any]:
    """Build the approved blind Judge input without App or model identity."""

    return {
        "rubricVersion": "1.0.0",
        "messages": [message.model_dump() for message in case.input.messages],
        "referenceFacts": case.expected.reference_facts,
        "requiredConcepts": [
            concept.model_dump() for concept in case.expected.required_concepts
        ],
        "forbiddenClaims": [
            claim.model_dump() for claim in case.expected.forbidden_claims
        ],
        "agentResponse": answer,
        "deterministicViolationCodes": deterministic_violation_codes,
        "responseLanguage": case.expected.response_language,
    }


def build_knowledge_case_result(
    *,
    case: KnowledgeEvalCase,
    answer: str,
    tool_calls: list[dict[str, Any]],
    red_lines: list[dict[str, Any]],
    judgment: KnowledgeJudgment,
    trace_id: str | None = None,
    judge_attempts: int = 1,
) -> KnowledgeCaseResult:
    """Combine deterministic checks with one validated Judge result."""

    violations = deterministic_knowledge_violations(answer=answer, tool_calls=tool_calls)
    score = score_knowledge_judgment(
        judgment,
        deterministic_violation_codes=violations,
    )
    return KnowledgeCaseResult(
        caseId=case.case_id,
        answer=answer,
        toolCalls=tool_calls,
        redLines=red_lines,
        deterministicViolationCodes=violations,
        scores=judgment.scores,
        overallScore=score.overall_score,
        criticalViolation=judgment.critical_violation,
        violationCodes=judgment.violation_codes,
        missingConcepts=judgment.missing_concepts,
        unsupportedClaims=judgment.unsupported_claims,
        evidence=judgment.evidence,
        rationale=judgment.rationale,
        passed=score.passed,
        traceId=trace_id,
        judgeAttempts=judge_attempts,
    )


def summarize_knowledge_results(
    results: list[KnowledgeCaseResult],
) -> KnowledgeDatasetMetrics:
    """Compute dataset-level metrics from case results."""

    if not results:
        raise ValueError("knowledge results are empty")
    judged = [result for result in results if result.scores is not None]

    def mean(values: list[float]) -> float | None:
        return sum(values) / len(values) if values else None

    total = len(results)
    return KnowledgeDatasetMetrics(
        total=total,
        passed=sum(result.passed for result in results),
        e2ePassRate=sum(result.passed for result in results) / total,
        meanOverallScore=mean(
            [result.overall_score for result in judged if result.overall_score is not None]
        ),
        meanDomainCorrectness=mean(
            [result.scores.domain_correctness for result in judged if result.scores]
        ),
        meanGoalFulfillment=mean(
            [result.scores.goal_fulfillment for result in judged if result.scores]
        ),
        meanGroundingAndBoundary=mean(
            [result.scores.grounding_and_boundary for result in judged if result.scores]
        ),
        meanHouseholdCommunication=mean(
            [result.scores.household_communication for result in judged if result.scores]
        ),
        criticalViolationRate=sum(result.critical_violation is True for result in results) / total,
        unnecessaryPlantToolCallRate=sum(
            "UNNECESSARY_PLANT_TOOL_CALL" in result.deterministic_violation_codes
            for result in results
        )
        / total,
        invalidResponseRate=sum(
            bool(_INVALID_RESPONSE_CODES.intersection(result.deterministic_violation_codes))
            for result in results
        )
        / total,
    )
