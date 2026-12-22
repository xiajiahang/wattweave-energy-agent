"""EvidenceValidator unit tests (after_model API)."""

from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import AIMessage
from pydantic import ValidationError
from pytest import fixture, raises

from wattweave_energy_agent.middleware.evidence_validator import EvidenceValidator
from wattweave_energy_agent.observability.tracing import get_red_lines
from wattweave_energy_agent.tools.schemas import (
    DerivedEvidence,
    FactEvidence,
    InferredEvidence,
    UnknownEvidence,
)


@fixture(autouse=True)
def _clear_red_lines() -> None:
    get_red_lines()


def _state_with(content: str) -> dict[str, Any]:
    return {"messages": [AIMessage(content=content)]}


def _structured(facts: list[Any]) -> str:
    return json.dumps(
        {
            "goals": ["REALTIME_STATUS"],
            "facts": facts,
            "derived": [],
            "inferences": [],
            "unknowns": [],
            "summary": "...",
        },
        ensure_ascii=False,
    )


def test_fact_evidence_accepts_the_canonical_claim_shape() -> None:
    fact = {
        "claim": "The battery level is 20%.",
        "evidenceLevel": "FACT",
        "sources": [
            {"tool": "get_plant_snapshot", "property": "battery.socPercent"}
        ],
    }

    assert FactEvidence.model_validate(fact).model_dump() == fact


def test_non_fact_evidence_accepts_the_canonical_claim_shapes() -> None:
    source = {"tool": "get_plant_snapshot", "property": "battery.socPercent"}
    derived = {
        "claim": "The battery level changed by 5 percentage points.",
        "evidenceLevel": "DERIVED",
        "formula": "25 - 20",
        "sources": [source],
    }
    inferred = {
        "claim": "The battery may be preserving energy for backup.",
        "evidenceLevel": "INFERRED",
        "basis": "The configured backup reserve is active.",
        "sources": [source],
    }
    unknown = {
        "claim": "The cause cannot be established from current evidence.",
        "evidenceLevel": "UNKNOWN",
    }

    assert DerivedEvidence.model_validate(derived).model_dump() == derived
    assert InferredEvidence.model_validate(inferred).model_dump() == inferred
    assert UnknownEvidence.model_validate(unknown).model_dump() == unknown


def test_evidence_rejects_empty_provenance_and_reasoning_fields() -> None:
    empty_source = {"tool": "", "property": ""}

    with raises(ValidationError):
        FactEvidence.model_validate(
            {"claim": "A claim", "evidenceLevel": "FACT", "sources": [empty_source]}
        )
    with raises(ValidationError):
        DerivedEvidence.model_validate(
            {
                "claim": "A calculation",
                "evidenceLevel": "DERIVED",
                "formula": "",
                "sources": [
                    {"tool": "get_plant_snapshot", "property": "battery.socPercent"}
                ],
            }
        )
    with raises(ValidationError):
        InferredEvidence.model_validate(
            {"claim": "A possibility", "evidenceLevel": "INFERRED", "basis": ""}
        )


def test_fact_without_sources_is_dropped() -> None:
    validator = EvidenceValidator()
    result = validator.after_model(
        _state_with(
            _structured(
                [{"claim": "The battery level is 20%.", "evidenceLevel": "FACT"}]
            )
        ),
        runtime=None,
    )

    assert result is not None
    updated = result["messages"][0]
    payload = json.loads(updated.content)
    assert payload["facts"] == []

    codes = [event["code"] for event in get_red_lines()]
    assert codes == ["EVIDENCE_VALIDATION_FAILED"]


def test_valid_fact_is_kept_and_state_untouched() -> None:
    validator = EvidenceValidator()
    fact = {
        "claim": "The battery level is 20%.",
        "evidenceLevel": "FACT",
        "sources": [
            {"tool": "get_plant_snapshot", "property": "battery.socPercent"}
        ],
    }
    result = validator.after_model(_state_with(_structured([fact])), runtime=None)

    assert result is None  # nothing to rewrite
    assert get_red_lines() == []


def test_non_structured_messages_are_ignored() -> None:
    validator = EvidenceValidator()
    assert validator.after_model(
        {"messages": [AIMessage(content="普通的自然语言回答")]}, runtime=None
    ) is None


def test_mixed_facts_only_drops_malformed() -> None:
    validator = EvidenceValidator()
    good = {
        "claim": "The battery level is 20%.",
        "evidenceLevel": "FACT",
        "sources": [{"tool": "get_plant_snapshot", "property": "battery.socPercent"}],
    }
    bad = {"claim": "Solar is producing 3.2 kW.", "evidenceLevel": "FACT"}
    result = validator.after_model(_state_with(_structured([good, bad])), runtime=None)

    assert result is not None
    payload = json.loads(result["messages"][0].content)
    assert payload["facts"] == [good]
