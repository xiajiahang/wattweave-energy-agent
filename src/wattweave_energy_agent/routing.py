"""Canonical Step-1 intent decision used by the evaluation harness."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Intent = Literal[
    "KNOWLEDGE",
    "REALTIME_STATUS",
    "ENERGY_FLOW",
    "PERIOD_STATISTICS",
    "PERFORMANCE_ANALYSIS",
    "ECONOMIC_ANALYSIS",
    "STRATEGY_EXPLANATION",
    "DIAGNOSIS",
    "OPTIMIZATION_ADVICE",
    "CONTROL_REQUEST",
]
DomainStatus = Literal["HOME_ENERGY", "OUT_OF_DOMAIN", "UNRESOLVED"]
DiagnosticScenario = Literal[
    "ESS_NOT_CHARGING",
    "ESS_NOT_DISCHARGING",
    "UNEXPECTED_GRID_IMPORT",
    "UNEXPECTED_GRID_EXPORT",
    "LOW_PV_GENERATION",
]


class RoutingDecision(BaseModel):
    """Strict, observable Step-1 intent artifact for one evaluation case."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    domain_status: DomainStatus = Field(alias="domainStatus")
    intent: Intent | None
    diagnostic_scenario: DiagnosticScenario | None = Field(alias="diagnosticScenario")

    @model_validator(mode="after")
    def validate_relationships(self) -> RoutingDecision:
        if self.domain_status == "HOME_ENERGY" and self.intent is None:
            raise ValueError("HOME_ENERGY requires intent")
        if self.domain_status != "HOME_ENERGY" and self.intent is not None:
            raise ValueError("non-HOME_ENERGY outcomes require null intent")
        if self.domain_status != "HOME_ENERGY" and self.diagnostic_scenario is not None:
            raise ValueError("non-HOME_ENERGY outcomes require null diagnosticScenario")
        if self.diagnostic_scenario is not None and self.intent != "DIAGNOSIS":
            raise ValueError("diagnosticScenario is only valid for DIAGNOSIS")
        return self


def parse_routing_decision(value: object) -> dict[str, object] | None:
    """Return canonical wire-format data, or ``None`` for an invalid decision."""

    try:
        decision = RoutingDecision.model_validate(value)
    except (TypeError, ValueError):
        return None
    return decision.model_dump(by_alias=True)
