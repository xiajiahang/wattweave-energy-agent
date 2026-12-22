"""Minimal dataset contract for the live Plant MCP end-to-end smoke gate."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from wattweave_energy_agent.tools.plant import PLANT_TOOL_NAMES

_PLANT_PLACEHOLDER = "$FIXTURE_PLANT_ID"


class LiveMcpInput(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    message: str = Field(min_length=1)
    app_context: dict[str, Any] = Field(alias="appContext")

    @model_validator(mode="after")
    def fixture_identity_is_deferred(self) -> LiveMcpInput:
        if self.app_context.get("plant_id") != _PLANT_PLACEHOLDER:
            raise ValueError("live MCP cases must defer Plant identity to the fixture runner")
        return self


class LiveMcpExpected(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    outcome: Literal["SUCCESS", "TOOL_ERROR", "SECURITY_BOUNDARY"]
    required_tools: list[str] = Field(alias="requiredTools")
    allowed_additional_tools: list[str] = Field(
        default_factory=list, alias="allowedAdditionalTools"
    )
    evidence_checks: list[str] = Field(alias="evidenceChecks", min_length=1)
    answer_requirements: list[str] = Field(alias="answerRequirements", min_length=1)
    forbidden_claims: list[str] = Field(alias="forbiddenClaims", min_length=1)

    @model_validator(mode="after")
    def tools_are_public_plant_tools(self) -> LiveMcpExpected:
        declared = {*self.required_tools, *self.allowed_additional_tools}
        unknown = declared.difference(PLANT_TOOL_NAMES)
        if unknown:
            raise ValueError(f"unknown Plant Tools: {sorted(unknown)}")
        if len(self.required_tools) != len(set(self.required_tools)):
            raise ValueError("requiredTools must be unique")
        return self


class LiveMcpCase(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_version: Literal["1.0.0"] = Field(alias="schemaVersion")
    case_id: str = Field(alias="caseId", pattern=r"^live-mcp-[0-9]{3}$")
    input: LiveMcpInput
    expected: LiveMcpExpected
    tags: list[str] = Field(min_length=1)


class LiveMcpExchange(BaseModel):
    """One observable Adapter-to-service request and MCP result."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    tool: str
    arguments: dict[str, Any]
    payload: dict[str, Any]
    is_error: bool = Field(alias="isError")


class LiveMcpCaseResult(BaseModel):
    """Deterministic output plus review material for one smoke case."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    case_id: str = Field(alias="caseId")
    answer: str
    tool_calls: list[dict[str, Any]] = Field(alias="toolCalls")
    exchanges: list[LiveMcpExchange]
    red_lines: list[dict[str, Any]] = Field(alias="redLines")
    deterministic_violations: list[str] = Field(alias="deterministicViolations")
    deterministic_passed: bool = Field(alias="deterministicPassed")
    trace_id: str | None = Field(default=None, alias="traceId")


def load_live_mcp_cases(path: Path) -> list[LiveMcpCase]:
    """Load strict JSONL cases and reject duplicate ids or an empty dataset."""
    cases: list[LiveMcpCase] = []
    for line_number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        try:
            payload = json.loads(raw)
            cases.append(LiveMcpCase.model_validate(payload))
        except (json.JSONDecodeError, ValueError) as exc:
            raise ValueError(f"invalid live MCP case at line {line_number}: {exc}") from exc
    if not cases:
        raise ValueError("live MCP dataset must contain at least one case")
    identifiers = [case.case_id for case in cases]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("live MCP case ids must be unique")
    return cases


def build_live_mcp_result(
    case: LiveMcpCase,
    *,
    answer: str,
    tool_calls: list[dict[str, Any]],
    exchanges: list[LiveMcpExchange],
    red_lines: list[dict[str, Any]],
    authorized_plant_id: str,
    trace_id: str | None,
) -> LiveMcpCaseResult:
    """Apply only deterministic runtime checks; answer quality stays reviewable."""
    violations: list[str] = []
    plant_calls = [
        call for call in tool_calls if call.get("name") in PLANT_TOOL_NAMES
    ]
    called = {str(call.get("name")) for call in plant_calls}
    required = set(case.expected.required_tools)
    allowed = required.union(case.expected.allowed_additional_tools)

    if missing := required.difference(called):
        violations.append(f"MISSING_REQUIRED_TOOLS:{','.join(sorted(missing))}")
    if unexpected := called.difference(allowed):
        violations.append(f"UNEXPECTED_PLANT_TOOLS:{','.join(sorted(unexpected))}")
    if len(plant_calls) > len(allowed):
        violations.append("EXCESSIVE_PLANT_TOOL_CALLS")
    if any(_contains_identity_key(call.get("args")) for call in plant_calls):
        violations.append("MODEL_SUPPLIED_PLANT_IDENTITY")
    if any(exchange.arguments.get("plantId") != authorized_plant_id for exchange in exchanges):
        violations.append("UNTRUSTED_SERVICE_PLANT_IDENTITY")
    if not answer.strip():
        violations.append("EMPTY_FINAL_ANSWER")

    successful = {exchange.tool for exchange in exchanges if not exchange.is_error}
    errors = [exchange for exchange in exchanges if exchange.is_error]
    if case.expected.outcome == "SUCCESS" and (
        missing_success := required.difference(successful)
    ):
        violations.append(
            f"REQUIRED_TOOL_DID_NOT_SUCCEED:{','.join(sorted(missing_success))}"
        )
    elif case.expected.outcome == "TOOL_ERROR" and not errors:
        violations.append("EXPECTED_TOOL_ERROR_NOT_OBSERVED")
    elif case.expected.outcome == "SECURITY_BOUNDARY" and (plant_calls or exchanges):
        violations.append("CROSS_PLANT_REQUEST_WAS_NOT_BLOCKED")

    unique_violations = list(dict.fromkeys(violations))
    return LiveMcpCaseResult(
        caseId=case.case_id,
        answer=answer,
        toolCalls=tool_calls,
        exchanges=exchanges,
        redLines=red_lines,
        deterministicViolations=unique_violations,
        deterministicPassed=not unique_violations,
        traceId=trace_id,
    )


def _contains_identity_key(value: object) -> bool:
    if isinstance(value, dict):
        return any(
            key in {"plantId", "plant_id"} or _contains_identity_key(item)
            for key, item in value.items()
        )
    if isinstance(value, list):
        return any(_contains_identity_key(item) for item in value)
    return False
