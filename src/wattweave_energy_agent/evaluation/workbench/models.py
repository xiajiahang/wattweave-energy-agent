"""Workbench 1.0.0 requests; Suite score and execution enums remain independent."""

from typing import Any, Literal

from pydantic import Field

from wattweave_energy_agent.evaluation.suite.models import Wire

Category = Literal["goal", "evidence", "safety", "clarity"]


class RevisionRequest(Wire):
    source_hash: str
    metadata_version: str | None = None
    case: dict[str, Any]
    gold: dict[str, dict[str, Any]]
    mapping: dict[str, Category] = Field(default_factory=dict)
    confirmed: bool = False
    reviewer: str = ""
    reason: str = ""


class MappingRequest(Wire):
    case_id: str
    mapping: dict[str, Category]
    version: str | None = None


class ReviewRequest(Wire):
    case_id: str
    trial_id: str
    assertion_id: str
    grading_hash: str
    status: Literal["PASS", "FAIL", "UNSCORABLE"]
    reviewer: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    evidence_refs: list[str] = Field(min_length=1)
