"""Evidence types and execution vocabulary.

Plant Tool output validation uses the normative JSON Schemas through the MCP
adapter. Do not maintain a second, drifting Snapshot model here.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# Enums used by the execution and Plant contracts
# ---------------------------------------------------------------------------

DiagnosticScenario = Literal[
    "ESS_NOT_CHARGING",
    "ESS_NOT_DISCHARGING",
    "UNEXPECTED_GRID_IMPORT",
    "UNEXPECTED_GRID_EXPORT",
    "LOW_PV_GENERATION",
    None,
]

ExecutionMode = Literal[
    "DIRECT_DOMAIN_RESPONSE",
    "DIRECT_LOOKUP",
    "CONSTRAINED_REASONING",
    "PREDEFINED_WORKFLOW",
]

Normality = Literal["NORMAL", "ATTENTION", "ABNORMAL", "UNKNOWN"]
Certainty = Literal["CONFIRMED", "PROBABLE", "POSSIBLE", "UNKNOWN"]
PropertyGroup = Literal[
    "ENERGY_REALTIME",
    "ESS_OPERATION",
    "STRATEGY_AND_PLAN",
    "LIMITS_AND_CONSTRAINTS",
    "HEALTH_AND_ALARMS",
]


# ---------------------------------------------------------------------------
# Evidence model (evidence-schema.json)
# ---------------------------------------------------------------------------


class FactSource(BaseModel):
    """Provenance for a FACT — every FACT must name at least one source."""

    model_config = ConfigDict(extra="forbid")
    tool: str = Field(min_length=1)
    property: str = Field(min_length=1)


class FactEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim: str
    evidenceLevel: Literal["FACT"]
    sources: list[FactSource] = Field(min_length=1)


class DerivedEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim: str
    evidenceLevel: Literal["DERIVED"]
    formula: str = Field(min_length=1)
    sources: list[FactSource] = Field(min_length=1)


class InferredEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim: str
    evidenceLevel: Literal["INFERRED"]
    basis: str = Field(min_length=1)
    sources: list[FactSource] = Field(default_factory=list)


class UnknownEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim: str
    evidenceLevel: Literal["UNKNOWN"]


Evidence = FactEvidence | DerivedEvidence | InferredEvidence | UnknownEvidence
