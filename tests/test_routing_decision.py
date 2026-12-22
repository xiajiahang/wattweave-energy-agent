"""Strict routing-decision contract tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from wattweave_energy_agent.routing import RoutingDecision


def test_accepts_step_one_knowledge_decision() -> None:
    decision = RoutingDecision.model_validate(
        {
            "domainStatus": "HOME_ENERGY",
            "intent": "KNOWLEDGE",
            "diagnosticScenario": None,
        }
    )

    assert decision.model_dump(by_alias=True) == {
        "domainStatus": "HOME_ENERGY",
        "intent": "KNOWLEDGE",
        "diagnosticScenario": None,
    }


def test_rejects_unknown_diagnostic_scenario() -> None:
    with pytest.raises(ValidationError):
        RoutingDecision.model_validate(
            {
                "domainStatus": "HOME_ENERGY",
                "intent": "DIAGNOSIS",
                "diagnosticScenario": "BATTERY_UNDERPERFORMANCE",
            }
        )


def test_rejects_diagnostic_scenario_for_unrelated_intent() -> None:
    with pytest.raises(ValidationError):
        RoutingDecision.model_validate(
            {
                "domainStatus": "HOME_ENERGY",
                "intent": "PERIOD_STATISTICS",
                "diagnosticScenario": "LOW_PV_GENERATION",
            }
        )


def test_rejects_execution_planning_fields() -> None:
    with pytest.raises(ValidationError):
        RoutingDecision.model_validate(
            {
                "domainStatus": "HOME_ENERGY",
                "intent": "KNOWLEDGE",
                "diagnosticScenario": None,
                "executionMode": "DIRECT_DOMAIN_RESPONSE",
            }
        )


def test_accepts_diagnostic_scenario_only_for_diagnosis() -> None:
    decision = RoutingDecision.model_validate(
        {
            "domainStatus": "HOME_ENERGY",
            "intent": "DIAGNOSIS",
            "diagnosticScenario": "ESS_NOT_CHARGING",
        }
    )

    assert decision.model_dump(by_alias=True) == {
        "domainStatus": "HOME_ENERGY",
        "intent": "DIAGNOSIS",
        "diagnosticScenario": "ESS_NOT_CHARGING",
    }


def test_rejects_legacy_diagnosis_intent() -> None:
    with pytest.raises(ValidationError):
        RoutingDecision.model_validate(
            {
                "domainStatus": "HOME_ENERGY",
                "intent": "FAULT_DIAGNOSIS",
                "diagnosticScenario": None,
            }
        )


def test_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        RoutingDecision.model_validate(
            {
                "domainStatus": "HOME_ENERGY",
                "intent": "KNOWLEDGE",
                "diagnosticScenario": None,
                "unexpected": "value",
            }
        )


@pytest.mark.parametrize("domain_status", ["OUT_OF_DOMAIN", "UNRESOLVED"])
def test_accepts_non_domain_outcome_without_intent(domain_status: str) -> None:
    decision = RoutingDecision.model_validate(
        {
            "domainStatus": domain_status,
            "intent": None,
            "diagnosticScenario": None,
        }
    )

    assert decision.model_dump(by_alias=True) == {
        "domainStatus": domain_status,
        "intent": None,
        "diagnosticScenario": None,
    }


def test_rejects_home_energy_without_intent() -> None:
    with pytest.raises(ValidationError):
        RoutingDecision.model_validate(
            {
                "domainStatus": "HOME_ENERGY",
                "intent": None,
                "diagnosticScenario": None,
            }
        )


def test_rejects_intent_for_out_of_domain() -> None:
    with pytest.raises(ValidationError):
        RoutingDecision.model_validate(
            {
                "domainStatus": "OUT_OF_DOMAIN",
                "intent": "KNOWLEDGE",
                "diagnosticScenario": None,
            }
        )
