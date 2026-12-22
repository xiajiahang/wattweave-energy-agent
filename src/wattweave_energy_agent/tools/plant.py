"""Plant tool definitions — V1 stub implementations.

V1 does NOT call any Plant Tool Facade / MCP server. The seven tools
defined here expose the Tool Contract v3.1 model-visible arguments used by
``INTERCEPT_FIRST_TOOL_CALL`` mode. ``plantId`` is deliberately absent: the
live adapter binds it from trusted runtime context before calling the service.

When the model emits a tool_call for one of these tools:

- :class:`wattweave_energy_agent.middleware.first_tool_intercept.FirstToolIntercept`
  is responsible for intercepting the call and returning a synthetic
  ``{"ok": False, "intercepted": True, ...}`` response without ever
  invoking the bodies below.
- The bodies below are dead code in normal operation; they exist only
  so ``@tool`` decoration produces a valid LangChain tool object that
  DeepAgents can register.
"""

# Canonical external Tool arguments are camelCase by contract. Python-internal
# adapters may translate them after this model-visible boundary.
# ruff: noqa: N803, N815

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from langchain_core.tools import tool
from pydantic import BaseModel, ConfigDict, Field, model_validator

_CONTRACT = json.loads(
    (
        Path(__file__).resolve().parents[3] / "shared/home-energy/assets/tool-schemas.json"
    ).read_text()
)
_TIMESERIES_DESCRIPTIONS = next(
    entry["model_input_schema"]["properties"]
    for entry in _CONTRACT["tools"]
    if entry["name"] == "get_plant_timeseries"
)
_EVENT_DESCRIPTIONS = next(
    entry["model_input_schema"]["properties"]
    for entry in _CONTRACT["tools"]
    if entry["name"] == "get_plant_events"
)
_STATISTICS_DESCRIPTIONS = _CONTRACT["$defs"]["statisticsModelRequest"]["properties"]


PropertyGroupArg = Literal[
    "ESS_OPERATION",
    "STRATEGY_AND_PLAN",
    "LIMITS_AND_CONSTRAINTS",
    "HEALTH_AND_ALARMS",
]
SubjectArg = Literal["PLANT", "PV", "GRID", "ESS", "LOAD"]
CanonicalPropertyArg = Literal[
    "strategy.objective",
    "strategy.activeSchedule",
    "strategy.override",
    "strategy.effectiveDispatch",
    "limits.chargeCutoffSocPercent",
    "limits.dischargeCutoffSocPercent",
    "limits.backupReserveSocPercent",
    "limits.maximumChargePowerKw",
    "limits.maximumDischargePowerKw",
    "limits.exportPowerLimitKw",
    "ess.currentlyChargeableEnergyKwh",
    "ess.currentlyDischargeableEnergyKwh",
    "ess.chargeAllowed",
    "ess.dischargeAllowed",
    "ess.gridChargeAllowed",
    "ess.gridExportAllowed",
    "ess.bmsRestriction",
    "ess.temperatureProtectionActive",
    "ess.chargeRestriction",
    "ess.dischargeRestriction",
    "health.deviceFaultActive",
    "health.activeFaultCodes",
    "health.activeProtectionCodes",
    "health.userMessage",
    "power.pvActivePowerKw",
    "power.loadActivePowerKw",
    "power.gridActivePowerKw",
    "power.essActivePowerKw",
    "battery.socPercent",
]
CanonicalMetricArg = Literal[
    "pvEnergy",
    "loadEnergy",
    "gridImportEnergy",
    "gridExportEnergy",
    "pvToGridEnergy",
    "essChargeEnergy",
    "essDischargeEnergy",
    "importCost",
    "exportRevenue",
    "netCost",
    "savings",
    "selfConsumptionRate",
    "selfSufficiencyRate",
    "pvUtilizationRate",
    "pvGain",
    "gridGain",
]
DiagnosticTypeArg = Literal[
    "ESS_NOT_CHARGING",
    "ESS_NOT_DISCHARGING",
    "UNEXPECTED_GRID_IMPORT",
    "UNEXPECTED_GRID_EXPORT",
    "LOW_PV_GENERATION",
]
TimeseriesSignalArg = Literal[
    "pvPower",
    "loadPower",
    "gridPower",
    "batteryPower",
    "batterySoc",
]


class DiagnosticObservationTargetArg(BaseModel):
    """One Plant-local observation to diagnose."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["OBSERVATION"]
    observedAt: str


class DiagnosticIntervalTargetArg(BaseModel):
    """One half-open Plant-local interval to diagnose."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["INTERVAL"]
    start: str
    end: str


class DiagnosticBaselinePeriodArg(BaseModel):
    """Explicit half-open comparison period for Low PV diagnosis."""

    model_config = ConfigDict(extra="forbid")

    start: str
    end: str


class DiagnosticTimeArg(BaseModel):
    """Target time and an optional explicit Low PV baseline."""

    model_config = ConfigDict(extra="forbid")

    target: Annotated[
        DiagnosticObservationTargetArg | DiagnosticIntervalTargetArg,
        Field(discriminator="kind"),
    ]
    baseline: DiagnosticBaselinePeriodArg | None = None

    @model_validator(mode="after")
    def validate_baseline_target(self) -> Self:
        if self.baseline is not None and not isinstance(self.target, DiagnosticIntervalTargetArg):
            raise ValueError("baseline requires an INTERVAL target")
        return self


class DiagnosePlantBehaviorArgs(BaseModel):
    """Model-visible aggregate diagnosis request."""

    model_config = ConfigDict(extra="forbid")

    diagnosticType: DiagnosticTypeArg
    time: DiagnosticTimeArg

    @model_validator(mode="after")
    def validate_baseline_diagnostic(self) -> Self:
        if self.time.baseline is not None and self.diagnosticType != "LOW_PV_GENERATION":
            raise ValueError("baseline is valid only for LOW_PV_GENERATION")
        return self


class ComparisonRequestArg(BaseModel):
    """Model-visible bounded statistics comparison request."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["SPECIFIED_PERIOD", "PREVIOUS_EQUIVALENT_PERIOD"] = Field(
        description=_CONTRACT["$defs"]["comparisonRequest"]["properties"]["mode"]["description"]
    )
    start: str | None = Field(
        default=None,
        description=_CONTRACT["$defs"]["comparisonRequest"]["properties"]["start"]["description"],
    )
    end: str | None = Field(
        default=None,
        description=_CONTRACT["$defs"]["comparisonRequest"]["properties"]["end"]["description"],
    )

    @model_validator(mode="after")
    def validate_baseline_period(self) -> Self:
        has_start = self.start is not None
        has_end = self.end is not None
        if self.mode == "SPECIFIED_PERIOD" and not (has_start and has_end):
            raise ValueError("SPECIFIED_PERIOD requires start and end")
        if self.mode != "SPECIFIED_PERIOD" and (has_start or has_end):
            raise ValueError("start and end are valid only for SPECIFIED_PERIOD")
        return self


class StatisticsBreakdownArg(BaseModel):
    """One platform-computed period feature, not raw interval data."""

    model_config = ConfigDict(extra="forbid")

    groupBy: Literal["DAY", "TIME_OF_DAY", "TIME"] = Field(
        description=_CONTRACT["$defs"]["statisticsBreakdown"]["properties"]["groupBy"][
            "description"
        ]
    )
    focus: Literal["EXTREMES", "TREND", "DISTRIBUTION"] = Field(
        description=_CONTRACT["$defs"]["statisticsBreakdown"]["properties"]["focus"]["description"]
    )
    metric: CanonicalMetricArg = Field(
        description=_CONTRACT["$defs"]["statisticsBreakdown"]["properties"]["metric"]["description"]
    )

    granularity: Literal["DAY", "HOUR", "MINUTE"] | None = Field(
        default=None,
        description=_CONTRACT["$defs"]["statisticsBreakdown"]["properties"]["granularity"][
            "description"
        ],
    )
    bucketMinutes: Literal[1, 5, 15] | None = Field(
        default=None,
        description=_CONTRACT["$defs"]["statisticsBreakdown"]["properties"]["bucketMinutes"][
            "description"
        ],
    )

    @model_validator(mode="after")
    def validate_supported_shape(self) -> Self:
        if self.groupBy == "TIME":
            if self.focus != "TREND":
                raise ValueError("TIME requires TREND")
            if (self.granularity == "MINUTE") != (self.bucketMinutes is not None):
                raise ValueError("bucketMinutes required only for MINUTE")
            if self.metric not in {
                "pvEnergy",
                "loadEnergy",
                "gridImportEnergy",
                "gridExportEnergy",
                "pvToGridEnergy",
                "essChargeEnergy",
                "essDischargeEnergy",
                "importCost",
                "exportRevenue",
            }:
                raise ValueError("TIME TREND requires an additive metric")
        elif self.granularity is not None or self.bucketMinutes is not None:
            raise ValueError("granularity and bucketMinutes require TIME")
        if self.focus == "TREND" and self.groupBy not in {"DAY", "TIME"}:
            raise ValueError("TREND supports DAY or TIME")
        if self.focus == "DISTRIBUTION" and self.metric not in {
            "pvEnergy",
            "loadEnergy",
            "gridImportEnergy",
            "gridExportEnergy",
            "pvToGridEnergy",
            "essChargeEnergy",
            "essDischargeEnergy",
            "importCost",
            "exportRevenue",
        }:
            raise ValueError("DISTRIBUTION requires an additive metric")
        return self


class CompositionRequestArg(BaseModel):
    model_config = ConfigDict(extra="forbid")
    metric: Literal["loadEnergy", "essChargeEnergy", "pvEnergy"]
    scope: Literal["PERIOD", "TIME_BUCKETS"]


class StatisticsArgs(BaseModel):
    """Business-only statistics request; the platform controls result size."""

    model_config = ConfigDict(extra="forbid")

    start: str = Field(description=_STATISTICS_DESCRIPTIONS["start"]["description"])
    end: str = Field(description=_STATISTICS_DESCRIPTIONS["end"]["description"])
    metrics: list[CanonicalMetricArg] | None = Field(
        default=None, description=_STATISTICS_DESCRIPTIONS["metrics"]["description"]
    )
    comparison: ComparisonRequestArg | None = Field(
        default=None, description=_STATISTICS_DESCRIPTIONS["comparison"]["description"]
    )
    breakdown: StatisticsBreakdownArg | None = Field(
        default=None, description=_STATISTICS_DESCRIPTIONS["breakdown"]["description"]
    )
    priceAnalysis: Literal["COST_CHANGE", "LOW_PRICE_WINDOWS", "PRICE_SERIES"] | None = Field(
        default=None, description=_STATISTICS_DESCRIPTIONS["priceAnalysis"]["description"]
    )
    composition: CompositionRequestArg | None = Field(
        default=None, description=_STATISTICS_DESCRIPTIONS["composition"]["description"]
    )

    @model_validator(mode="after")
    def validate_purpose(self) -> Self:
        if self.priceAnalysis in {"LOW_PRICE_WINDOWS", "PRICE_SERIES"}:
            if (
                self.metrics is not None
                or self.comparison is not None
                or self.breakdown is not None
                or self.composition is not None
            ):
                raise ValueError("LOW_PRICE_WINDOWS does not return future energy metrics")
            return self
        if not self.metrics:
            raise ValueError("period statistics require metrics")
        if self.composition is not None and self.composition.metric not in self.metrics:
            raise ValueError("composition target must be requested in metrics")
        if self.composition is not None and self.composition.scope == "TIME_BUCKETS":
            if (
                self.comparison is not None
                or self.breakdown is None
                or self.breakdown.groupBy != "TIME"
                or self.breakdown.focus != "TREND"
                or self.breakdown.metric != self.composition.metric
            ):
                raise ValueError(
                    "TIME_BUCKETS requires matching TIME/TREND breakdown without comparison"
                )
        if self.breakdown is not None and self.breakdown.metric not in self.metrics:
            raise ValueError("breakdown metric must be requested in metrics")
        if self.priceAnalysis == "COST_CHANGE":
            if self.comparison is None or not {"gridImportEnergy", "importCost"} <= set(
                self.metrics
            ):
                raise ValueError("COST_CHANGE requires comparison, gridImportEnergy and importCost")
        return self


PLANT_TOOL_NAMES: tuple[str, ...] = (
    "get_plant_context",
    "get_plant_snapshot",
    "get_plant_configuration",
    "get_plant_timeseries",
    "get_plant_events",
    "get_plant_statistics",
    "diagnose_plant_behavior",
)


def _stub_response(tool_name: str) -> dict[str, Any]:
    """Return the synthetic response used when ``FirstToolIntercept`` is absent.

    In production (INTERCEPT mode), the middleware short-circuits the tool
    call and returns this response itself. This function is the fallback
    when the tool is somehow invoked without interception.
    """
    return {
        "ok": False,
        "intercepted": True,
        "tool": tool_name,
        "message": (
            "V1 stub: tool body is not implemented. Phase B will replace this "
            "with a Plant Tool Facade / MCP client call."
        ),
    }


# ---------------------------------------------------------------------------
# Tool definitions
# ---------------------------------------------------------------------------


@tool
def get_plant_context() -> dict[str, Any]:
    """Read Plant display name, timezone, currency, and static system specifications.

    Use this for platform-provided PV capacity, storage power, and battery
    capacity. Live state and configured limits belong to other Tools.
    V1 stub: never executes; intercepted in INTERCEPT mode.
    """
    return _stub_response("get_plant_context")


@tool
def get_plant_snapshot() -> dict[str, Any]:
    """Read latest component properties, freshness, update times, and current flow paths.

    Preferred tool for any "what is the Plant doing now?" question.
    Stale values are last records, not current facts. Freshness is platform-owned.
    V1 stub: never executes; intercepted in INTERCEPT mode.
    """
    return _stub_response("get_plant_snapshot")


@tool
def get_plant_configuration() -> dict[str, Any]:
    """Read the current user-facing strategy, battery limits, and daily plan.

    V1 stub: never executes; intercepted in INTERCEPT mode.
    """
    return _stub_response("get_plant_configuration")


@tool
def get_plant_timeseries(
    signals: Annotated[
        list[TimeseriesSignalArg], _TIMESERIES_DESCRIPTIONS["signals"]["description"]
    ],
    start: Annotated[str, _TIMESERIES_DESCRIPTIONS["start"]["description"]],
    end: Annotated[str, _TIMESERIES_DESCRIPTIONS["end"]["description"]],
    responseMode: Annotated[
        Literal["SUMMARY", "DETAIL"], _TIMESERIES_DESCRIPTIONS["responseMode"]["description"]
    ] = "DETAIL",
) -> dict[str, Any]:
    """Read historical power and SOC trends; Grid positive import, negative export.

    Battery positive discharge, negative charge; power is kW. Use statistics
    for accumulated energy. min/max are signed extrema; null is unavailable.

    V1 stub: never executes; intercepted in INTERCEPT mode.
    """
    return _stub_response("get_plant_timeseries")


@tool
def get_plant_events(
    start: Annotated[str, _EVENT_DESCRIPTIONS["start"]["description"]],
    end: Annotated[str, _EVENT_DESCRIPTIONS["end"]["description"]],
    subjects: Annotated[list[SubjectArg] | None, "Optional subjects; omit for all."] = None,
    levels: Annotated[
        list[Literal["INFO", "WARNING"]] | None, _EVENT_DESCRIPTIONS["levels"]["description"]
    ] = None,
    statuses: Annotated[
        list[Literal["OCCURRED", "ACTIVE", "RECOVERED", "UNKNOWN"]] | None,
        _EVENT_DESCRIPTIONS["statuses"]["description"],
    ] = None,
    responseMode: Annotated[
        Literal["SUMMARY", "DETAIL"], _EVENT_DESCRIPTIONS["responseMode"]["description"]
    ] = "DETAIL",
    cursor: Annotated[str | None, _EVENT_DESCRIPTIONS["cursor"]["description"]] = None,
) -> dict[str, Any]:
    """Read bounded Plant event lifecycles overlapping an interval.

    V1 stub: never executes; intercepted in INTERCEPT mode.
    """
    return _stub_response("get_plant_events")


@tool(args_schema=StatisticsArgs)
def get_plant_statistics(
    start: Annotated[str, "ISO-8601 start (inclusive) in Plant timezone"],
    end: Annotated[str, "ISO-8601 end (exclusive) in Plant timezone"],
    metrics: Annotated[
        list[CanonicalMetricArg] | None,
        "Canonical metric names, e.g. ['pvEnergy', 'loadEnergy', "
        "'gridImportEnergy', 'gridExportEnergy', 'essChargeEnergy', "
        "'essDischargeEnergy']. Platform values are authoritative.",
    ] = None,
    comparison: Annotated[
        ComparisonRequestArg | None,
        "Optional previous-equivalent or specified-period comparison.",
    ] = None,
    breakdown: Annotated[
        StatisticsBreakdownArg | None,
        "Optional DAY or TIME_OF_DAY EXTREMES, TREND, or DISTRIBUTION request.",
    ] = None,
    priceAnalysis: Annotated[
        Literal["COST_CHANGE", "LOW_PRICE_WINDOWS", "PRICE_SERIES"] | None,
        "Optional bounded cost drivers or published low-price windows.",
    ] = None,
    composition: CompositionRequestArg | None = None,
) -> dict[str, Any]:
    """Read authoritative period metrics; optional composition gives sources/destinations.

    Omit composition for totals only. Paths: PV=solar, GRID=grid, ESS=battery,
    LOAD=household load. Values kWh; shares 0–100 percent, null at zero total.
    READY means complete attribution; NOT_READY means unavailable, not zero.

    V1 stub: never executes; intercepted in INTERCEPT mode.
    """
    return _stub_response("get_plant_statistics")


@tool(args_schema=DiagnosePlantBehaviorArgs)
def diagnose_plant_behavior(
    diagnosticType: DiagnosticTypeArg,
    time: DiagnosticTimeArg,
) -> dict[str, Any]:
    """Run one supported deterministic Plant diagnosis for a bounded time.

    Use OBSERVATION for a time point and INTERVAL for a period; an explicit
    baseline is valid only for interval LOW_PV_GENERATION. Outcome, findings,
    and missing are authoritative: do not rerun with primitive Tools.
    For intervals use intervalAssessment and keyPeriods; local causes do not
    explain the whole interval without complete coverage. PREMISE_NOT_OBSERVED
    is not whole-Plant normality. NO_VALID_BASELINE, DATA_INCONSISTENT, and
    DATA_INSUFFICIENT are terminal evidence limits, not retry instructions.
    Independent goals may use other Tools. Explain without machine codes.
    V1 stub: intercepted in INTERCEPT mode.
    """
    del diagnosticType, time
    return _stub_response("diagnose_plant_behavior")


PLANT_TOOLS: list[Any] = [
    get_plant_context,
    get_plant_snapshot,
    get_plant_configuration,
    get_plant_timeseries,
    get_plant_events,
    get_plant_statistics,
    diagnose_plant_behavior,
]


for _registered_tool in PLANT_TOOLS:
    _registered_tool.description = next(
        entry["description"]
        for entry in _CONTRACT["tools"]
        if entry["name"] == _registered_tool.name
    )


def build_plant_tools() -> list[Any]:
    """Return the seven Plant tool objects.

    V1: returns the stub ``@tool`` functions directly. Phase B will swap
    the bodies for facade-backed implementations without changing this
    function's signature.
    """
    return list(PLANT_TOOLS)
