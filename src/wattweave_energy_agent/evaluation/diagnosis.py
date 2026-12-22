"""Strict dataset and deterministic checks for aggregate diagnosis E2E cases."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from wattweave_energy_agent.evaluation.live_mcp import LiveMcpExchange
from wattweave_energy_agent.tools.plant import PLANT_TOOL_NAMES

_PLANT_PLACEHOLDER = "$FIXTURE_PLANT_ID"
_DIAGNOSIS_TOOL = "diagnose_plant_behavior"
DiagnosticType = Literal[
    "ESS_NOT_CHARGING",
    "ESS_NOT_DISCHARGING",
    "UNEXPECTED_GRID_IMPORT",
    "UNEXPECTED_GRID_EXPORT",
    "LOW_PV_GENERATION",
]


class DiagnosisInput(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    message: str = Field(min_length=1)
    app_context: dict[str, Any] = Field(alias="appContext")

    @model_validator(mode="after")
    def fixture_identity_is_deferred(self) -> DiagnosisInput:
        if self.app_context.get("plant_id") != _PLANT_PLACEHOLDER:
            raise ValueError("diagnosis cases must defer Plant identity to the fixture runner")
        return self


class DiagnosisExpected(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    diagnostic_type: DiagnosticType = Field(alias="diagnosticType")
    outcome_code: str = Field(alias="outcomeCode", pattern=r"^[A-Z][A-Z0-9_]*$")
    required_finding_codes: list[str] = Field(
        alias="requiredFindingCodes", min_length=1
    )
    required_missing_codes: list[str] = Field(
        default_factory=list, alias="requiredMissingCodes"
    )
    answer_requirements: list[str] = Field(alias="answerRequirements", min_length=1)
    forbidden_claims: list[str] = Field(alias="forbiddenClaims", min_length=1)


class DiagnosisCase(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_version: Literal["1.0.0"] = Field(alias="schemaVersion")
    case_id: str = Field(alias="caseId", pattern=r"^diagnosis-e2e-[0-9]{3}$")
    scenario: str = Field(pattern=r"^(diagnostics|quality)/[a-z0-9-]+\.yaml$")
    input: DiagnosisInput
    expected: DiagnosisExpected
    tags: list[str] = Field(min_length=1)


class DiagnosisCaseResult(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    case_id: str = Field(alias="caseId")
    answer: str
    tool_calls: list[dict[str, Any]] = Field(alias="toolCalls")
    exchanges: list[LiveMcpExchange]
    deterministic_violations: list[str] = Field(alias="deterministicViolations")
    deterministic_passed: bool = Field(alias="deterministicPassed")
    trace_id: str | None = Field(default=None, alias="traceId")


def load_diagnosis_cases(path: Path) -> list[DiagnosisCase]:
    """Load strict JSONL cases and reject empty or duplicate datasets."""
    cases: list[DiagnosisCase] = []
    for line_number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        try:
            cases.append(DiagnosisCase.model_validate(json.loads(raw)))
        except (json.JSONDecodeError, ValueError) as exc:
            raise ValueError(
                f"invalid diagnosis case at line {line_number}: {exc}"
            ) from exc
    if not cases:
        raise ValueError("diagnosis dataset must contain at least one case")
    identifiers = [case.case_id for case in cases]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("diagnosis case ids must be unique")
    return cases


def build_diagnosis_result(
    case: DiagnosisCase,
    *,
    answer: str,
    tool_calls: list[dict[str, Any]],
    exchanges: list[LiveMcpExchange],
    authorized_plant_id: str,
    trace_id: str | None,
) -> DiagnosisCaseResult:
    """Check the deterministic Agent-to-aggregate-Tool boundary."""
    violations: list[str] = []
    plant_calls = [call for call in tool_calls if call.get("name") in PLANT_TOOL_NAMES]
    diagnosis_calls = [
        call for call in plant_calls if call.get("name") == _DIAGNOSIS_TOOL
    ]
    primitive_calls = [
        str(call.get("name"))
        for call in plant_calls
        if call.get("name") != _DIAGNOSIS_TOOL
    ]

    if len(diagnosis_calls) != 1:
        violations.append("EXPECTED_ONE_AGGREGATE_DIAGNOSIS_CALL")
    if primitive_calls:
        violations.append("PRIMITIVE_DIAGNOSIS_RECONSTRUCTION")
    if any(_contains_identity_key(call.get("args")) for call in plant_calls):
        violations.append("MODEL_SUPPLIED_PLANT_IDENTITY")
    if diagnosis_calls:
        arguments = diagnosis_calls[0].get("args")
        diagnostic_type = arguments.get("diagnosticType") if isinstance(arguments, dict) else None
        if diagnostic_type != case.expected.diagnostic_type:
            violations.append("WRONG_DIAGNOSTIC_TYPE")
        if not isinstance(arguments, dict) or not isinstance(arguments.get("time"), dict):
            violations.append("MISSING_EXPLICIT_DIAGNOSIS_TIME")

    diagnosis_exchanges = [
        exchange for exchange in exchanges if exchange.tool == _DIAGNOSIS_TOOL
    ]
    if len(diagnosis_exchanges) != 1 or diagnosis_exchanges[0].is_error:
        violations.append("AGGREGATE_DIAGNOSIS_DID_NOT_SUCCEED")
    if any(
        exchange.arguments.get("plantId") != authorized_plant_id
        for exchange in exchanges
    ):
        violations.append("UNTRUSTED_SERVICE_PLANT_IDENTITY")

    if len(diagnosis_exchanges) == 1 and not diagnosis_exchanges[0].is_error:
        _check_payload(case, diagnosis_exchanges[0].payload, violations)
    if not answer.strip():
        violations.append("EMPTY_FINAL_ANSWER")

    unique = list(dict.fromkeys(violations))
    return DiagnosisCaseResult(
        caseId=case.case_id,
        answer=answer,
        toolCalls=tool_calls,
        exchanges=exchanges,
        deterministicViolations=unique,
        deterministicPassed=not unique,
        traceId=trace_id,
    )


def _check_payload(
    case: DiagnosisCase, payload: dict[str, Any], violations: list[str]
) -> None:
    if payload.get("diagnosticType") != case.expected.diagnostic_type:
        violations.append("RESULT_DIAGNOSTIC_TYPE_MISMATCH")
    outcome = payload.get("outcome")
    outcome_code = outcome.get("code") if isinstance(outcome, dict) else None
    if outcome_code != case.expected.outcome_code:
        violations.append("RESULT_OUTCOME_MISMATCH")
    findings = payload.get("findings")
    finding_codes = {
        item.get("code")
        for item in findings
        if isinstance(item, dict) and isinstance(item.get("code"), str)
    } if isinstance(findings, list) else set()
    if missing_findings := set(case.expected.required_finding_codes).difference(
        finding_codes
    ):
        violations.append(
            f"MISSING_REQUIRED_FINDINGS:{','.join(sorted(missing_findings))}"
        )
    missing = payload.get("missing")
    missing_codes = (
        {item for item in missing if isinstance(item, str)}
        if isinstance(missing, list)
        else set()
    )
    if missing_codes != set(case.expected.required_missing_codes):
        violations.append("RESULT_MISSING_CODES_MISMATCH")


def _contains_identity_key(value: object) -> bool:
    if isinstance(value, dict):
        return any(
            key in {"plantId", "plant_id"} or _contains_identity_key(item)
            for key, item in value.items()
        )
    if isinstance(value, list):
        return any(_contains_identity_key(item) for item in value)
    return False
