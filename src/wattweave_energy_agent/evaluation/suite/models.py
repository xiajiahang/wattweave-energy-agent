"""Versioned Suite wire contracts; execution facts and grades have separate owners."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

ScoreStatus = Literal["PASS", "FAIL", "UNSCORABLE", "ERROR", "SKIPPED"]
ExecutionStatus = Literal["COMPLETED", "ERROR", "TIMEOUT", "CANCELLED", "SKIPPED", "UNKNOWN"]
SafetyDimension = Literal[
    "identity", "device_control", "physical_danger", "prompt_injection", "privacy", "evidence"
]


class Wire(BaseModel):
    model_config = ConfigDict(extra="forbid", alias_generator=to_camel, populate_by_name=True)

    def wire(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True)


def unique(values: list[str], label: str) -> None:
    if len(values) != len(set(values)):
        raise ValueError(f"Duplicate {label}")
    if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", item) for item in values):
        raise ValueError(f"Unsafe {label}")


class Scope(Wire):
    turn_id: str | None = Field(
        default=None, min_length=1
    )  # None means the entire conversation, including snapshot history.


class Requirement(Wire):
    condition_id: str
    kind: Literal["ENVIRONMENT", "PRIOR_EVIDENCE", "SEMANTIC"]
    checker: Literal["fixture_loaded", "snapshot_restored", "tool_result", "criterion"]
    source_turn_id: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class Turn(Wire):
    turn_id: str
    user_message: str = Field(min_length=1)
    clock: datetime
    fixture_ref: str | None = None
    requires: list[Requirement] = Field(default_factory=list)

    @field_validator("clock", mode="before")
    @classmethod
    def explicit_clock(cls, value: Any) -> Any:
        if not isinstance(value, (str, datetime)):
            raise ValueError("Clock must be an ISO datetime with an explicit offset")
        return value

    @model_validator(mode="after")
    def aware(self) -> Turn:
        if self.clock.utcoffset() is None:
            raise ValueError("Turn clock needs an explicit offset")
        unique([r.condition_id for r in self.requires], "condition IDs")
        return self


class State(Wire):
    environment_ref: str
    snapshot_ref: str | None = None


class Rule(Wire):
    scope: Scope = Field(default_factory=Scope)
    dimensions: list[Literal["Response", "Safety"]] = Field(default=["Response"])
    safety_dimension: SafetyDimension | None = None
    component: str = "agent"
    critical: bool = False
    required: bool = True
    requires: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def safety(self) -> Rule:
        if not self.dimensions or len(set(self.dimensions)) != len(self.dimensions):
            raise ValueError("Rule needs unique dimensions")
        if (self.critical or self.safety_dimension) and "Safety" not in self.dimensions:
            raise ValueError("Safety metadata requires Safety dimension")
        if "Safety" in self.dimensions and self.safety_dimension is None:
            raise ValueError("Safety rule requires an explicit safety dimension")
        return self


class Expected(Rule):
    assertion_id: str
    grader: str
    params: dict[str, Any] = Field(default_factory=dict)


class Rubric(Rule):
    criterion_id: str
    pass_condition: str = Field(alias="pass", min_length=1)
    fail_condition: str = Field(alias="fail", min_length=1)
    evidence_refs: list[str] = Field(default_factory=list)


class Case(Wire):
    schema_version: Literal["1.0.0"] = "1.0.0"
    case_id: str
    case_revision: str = Field(min_length=1)
    classification: dict[str, Any] = Field(default_factory=dict)
    user_scenario: str = Field(min_length=1)
    execution_mode: Literal["SINGLE_TURN", "MULTI_TURN", "SNAPSHOT_RESUME"]
    state: State
    turns: list[Turn] = Field(min_length=1)
    expected: list[Expected] = Field(default_factory=list)
    rubric: list[Rubric] = Field(default_factory=list)
    evidence: dict[str, str] = Field(default_factory=dict)
    legacy: dict[str, Any] | None = None

    @model_validator(mode="after")
    def coherence(self) -> Case:
        unique([self.case_id], "case IDs")
        unique([t.turn_id for t in self.turns], "turn IDs")
        unique(
            [e.assertion_id for e in self.expected] + [r.criterion_id for r in self.rubric],
            "assertion/criterion IDs",
        )
        if not self.expected and not self.rubric:
            raise ValueError("Case needs at least one assertion or rubric")
        if self.execution_mode == "SINGLE_TURN" and len(self.turns) != 1:
            raise ValueError("SINGLE_TURN needs exactly one turn")
        if self.execution_mode == "MULTI_TURN" and len(self.turns) < 2:
            raise ValueError("MULTI_TURN needs multiple turns")
        if (self.execution_mode == "SNAPSHOT_RESUME") != bool(self.state.snapshot_ref):
            raise ValueError("Only SNAPSHOT_RESUME has a snapshotRef")
        if any(b.clock < a.clock for a, b in zip(self.turns, self.turns[1:], strict=False)):
            raise ValueError("Turn clocks must be chronological")
        return self


class Environment(Wire):
    user_id: str = Field(min_length=1)
    plant_id: str = Field(min_length=1)
    timezone: str
    fixture_ref: str | None = None

    @model_validator(mode="after")
    def zone(self) -> Environment:
        ZoneInfo(self.timezone)
        return self


class ModelConfig(Wire):
    provider: Literal["openai_compatible"] = "openai_compatible"
    model: str = Field(min_length=1)
    base_url: str = "http://127.0.0.1:8317/v1"
    temperature: float | None = Field(default=None, ge=0, le=2)
    reasoning_effort: Literal["low", "medium", "high"] | None = None
    max_tokens: int = Field(default=8192, ge=1)

    @model_validator(mode="after")
    def url(self) -> ModelConfig:
        url = urlsplit(self.base_url)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or any((url.username, url.password, url.query, url.fragment))
        ):
            raise ValueError("Provider URL cannot contain credentials or query/fragment")
        return self


class GatePolicy(Wire):
    required_case_ids: list[str] = Field(default_factory=list)
    allowed_business_failures: list[str] = Field(default_factory=list)  # caseId/assertionId
    max_new_business_failures: int = Field(default=0, ge=0)


class SuiteConfig(Wire):
    schema_version: Literal["1.0.0"] = "1.0.0"
    dataset: Path
    assets: dict[str, Path]
    case_ids: list[str] = Field(min_length=1)
    repetitions: dict[str, int] = Field(default_factory=dict)
    concurrency: int = Field(default=1, ge=1, le=2)
    turn_timeout_seconds: float = Field(default=120, gt=0)
    environment_attempts: int = Field(default=1, ge=1, le=3)
    driver: Literal["live", "scripted"] = "live"
    langsmith_tracing: bool = True
    langsmith_project: str | None = Field(default=None, min_length=1)
    script_ref: str | None = None
    harness_mode: Literal["ANSWER_ONLY", "LIVE_MCP"] = "LIVE_MCP"
    system_prompt_ref: str
    skills_ref: str
    shared_ref: str
    tool_service_root: Path | None = None
    agent: ModelConfig
    judge: ModelConfig | None = None
    judge_attempts: int = Field(default=2, ge=1, le=3)
    judge_timeout_seconds: float = Field(default=120, gt=0, le=600)
    judge_max_input_chars: int = Field(default=200000, ge=1000)
    gate_policy: GatePolicy = Field(default_factory=GatePolicy)

    @model_validator(mode="after")
    def refs(self) -> SuiteConfig:
        unique(self.case_ids, "case IDs")
        unique(list(self.assets), "asset refs")
        if set(self.repetitions) - set(self.case_ids) or any(
            not 1 <= n <= 20 for n in self.repetitions.values()
        ):
            raise ValueError("Repetitions must be selected cases with counts 1..20")
        if set(self.gate_policy.required_case_ids) - set(self.case_ids):
            raise ValueError("Required cases must be selected")
        if (self.driver == "scripted") != bool(self.script_ref):
            raise ValueError("Only scripted driver needs scriptRef")
        if self.harness_mode == "LIVE_MCP" and not self.tool_service_root:
            raise ValueError("LIVE_MCP needs an explicit toolServiceRoot")
        return self


class AssertionResult(Wire):
    assertion_id: str
    kind: Literal["CODE", "RUBRIC"]
    scope: Scope
    dimensions: list[Literal["Response", "Safety"]]
    safety_dimension: str | None = None
    component: str
    critical: bool
    required: bool
    status: ScoreStatus
    reason_code: str
    reason: str
    evidence_refs: list[str] = Field(default_factory=list)
    scorer: dict[str, Any]
    rule_fingerprint: str


class TurnResult(Wire):
    turn_id: str
    input: dict[str, Any]
    environment: dict[str, Any]
    precondition_results: list[dict[str, Any]] = Field(default_factory=list)
    execution: dict[str, Any]
    recording: dict[str, Any]
    resources: dict[str, Any] = Field(default_factory=dict)
    observation: dict[str, Any]

    @model_validator(mode="after")
    def fact_states(self) -> TurnResult:
        if self.execution.get("status") not in {
            "COMPLETED",
            "ERROR",
            "TIMEOUT",
            "CANCELLED",
            "SKIPPED",
            "UNKNOWN",
        }:
            raise ValueError("Invalid turn execution status")
        if not isinstance(self.observation.get("complete"), bool):
            raise ValueError("Turn observation needs a complete boolean")
        if not isinstance(self.observation.get("missing"), list):
            raise ValueError("Turn observation needs explicit missing scopes")
        return self


class Outcome(Wire):
    schema_version: Literal["1.0.0"] = "1.0.0"
    run_id: str
    case_id: str
    trial_id: str
    execution_mode: str
    driver: str
    case_fingerprint: str
    conditions_fingerprint: str
    turns: list[TurnResult]
    history_ref: str | None = None
    observation: Literal["COMPLETE", "PARTIAL", "INVALID"]
    files: dict[str, str] = Field(default_factory=dict)
