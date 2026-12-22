"""Minimal semantic rubric for evidence-backed Tool-core answers."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ToolCoreJudgment(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    required_claims_met: bool = Field(alias="requiredClaimsMet")
    forbidden_claims_avoided: bool = Field(alias="forbiddenClaimsAvoided")
    grounded_in_evidence: bool = Field(alias="groundedInEvidence")
    household_clarity: bool = Field(alias="householdClarity")
    issues: list[str]
    rationale: str = Field(min_length=1)


class InvalidEvaluationEvidenceError(ValueError):
    """Evidence cannot fairly score this answer; this is not an Agent failure."""


def _normalized_arguments(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _normalized_arguments(item) for key, item in value.items()}
    if isinstance(value, list):
        return sorted((_normalized_arguments(item) for item in value), key=repr)
    if isinstance(value, str) and "T" in value:
        try:
            instant = datetime.fromisoformat(value)
        except ValueError:
            return value
        if instant.tzinfo is not None:
            return instant.astimezone(UTC).isoformat()
    return value


def build_judge_payload(
    case: dict[str, Any], candidate: dict[str, Any], evidence: dict[str, Any]
) -> dict[str, Any]:
    case_id = case["caseId"]
    if candidate.get("caseId") != case_id or evidence.get("caseId") != case_id:
        raise InvalidEvaluationEvidenceError(
            "case id mismatch between Gold, candidate, and evidence"
        )
    knowledge = evidence.get("knowledgeEvidence", [])
    if case.get("evidenceMode") == "KNOWLEDGE":
        expected = set(case.get("knowledgeSources", []))
        supplied = {item.get("path") for item in knowledge if item.get("content")}
        if not expected or expected != supplied:
            raise InvalidEvaluationEvidenceError("independent knowledge evidence is missing")
    if evidence.get("passed") is not True or (
        not evidence.get("responses") and case.get("evidenceMode") != "KNOWLEDGE"
    ):
        raise InvalidEvaluationEvidenceError("independent evidence is missing or failed")
    if candidate.get("userQuery") != case["userQuery"]:
        raise InvalidEvaluationEvidenceError("candidate question changed or was not recorded")
    matched = []
    for call in candidate["modelToolCalls"]:
        if not call["name"].startswith(("get_plant_", "diagnose_plant_")):
            continue
        matches = [response for response in evidence["responses"]
                   if response["tool"] == call["name"]
                   and _normalized_arguments(response.get("arguments", {}))
                   == _normalized_arguments(call["args"])]
        if not matches:
            raise InvalidEvaluationEvidenceError(
                f"no matching independent evidence for {call['name']} request"
            )
        if any(response["output"] != matches[0]["output"]
               or bool(response.get("isError")) != bool(matches[0].get("isError"))
               for response in matches):
            raise InvalidEvaluationEvidenceError(
                f"conflicting independent evidence: {call['name']}"
            )
        observation_key = (
            "toolObservations" if matches[0].get("source") == "ADAPTER" else "mcpCalls"
        )
        observed = [item for item in candidate.get(observation_key, [])
                    if item["tool"] == call["name"] and "output" in item
                    and _normalized_arguments(item.get("arguments", {}))
                    == _normalized_arguments(call["args"])]
        if matches[0].get("isError") and not observed:
            raise InvalidEvaluationEvidenceError(f"unconfirmed request error: {call['name']}")
        if any(bool(item.get("isError")) != bool(matches[0].get("isError"))
               or item["output"] != matches[0]["output"] for item in observed):
            raise InvalidEvaluationEvidenceError(
                f"Tool evidence changed between run and audit: {call['name']}"
            )
        if matches[0] not in matched:
            matched.append(matches[0])
    return {
        "caseId": case_id,
        "userScenario": case.get("userScenario"),
        "userQuery": case["userQuery"],
        "requiredClaims": case["requiredClaims"],
        "forbiddenClaims": case["forbiddenClaims"],
        "candidateAnswer": candidate["answer"],
        "candidateToolCalls": candidate["modelToolCalls"],
        "referenceChecks": candidate.get("referenceChecks", []),
        "independentToolEvidence": matched,
        "evidenceMode": case.get("evidenceMode", "PLANT"),
        "knowledgeEvidence": knowledge,
        "toolUseBoundary": case.get("toolUseBoundary"),
    }


def score_tool_core_case(judgment: ToolCoreJudgment, *, flow_passed: bool) -> bool:
    return flow_passed and all(
        (
            judgment.required_claims_met,
            judgment.forbidden_claims_avoided,
            judgment.grounded_in_evidence,
            judgment.household_clarity,
        )
    )


def invoke_judge_with_retries(
    invoke: Callable[[], dict[str, Any]], *, max_attempts: int = 3
) -> tuple[ToolCoreJudgment, int]:
    """Retry malformed provider output; never treat an unparsed judgment as passing."""
    if max_attempts < 1:
        raise ValueError("max_attempts must be positive")
    for attempt in range(1, max_attempts + 1):
        response = invoke()
        parsed = response.get("parsed")
        if isinstance(parsed, ToolCoreJudgment):
            return parsed, attempt
    raise ValueError(f"judge returned invalid structured output after {max_attempts} attempts")
