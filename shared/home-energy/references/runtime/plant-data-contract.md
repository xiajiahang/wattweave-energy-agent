# Plant Data Interpretation

Read this when returned values need interpretation across data classes. Exact
fields and enums belong to [Tool schemas](../../assets/tool-schemas.json).
Do not load the full schema merely to repeat a clear returned value.

## Static profile and current configuration

Context provides platform-defined system specifications, name, timezone, and
currency. Use the App's unified battery-capacity value without reverse-engineering
device ratings. Currency does not define a tariff or settlement rule.
Configuration provides current strategy, directional SOC cutoffs, power ceilings,
and repeating daily battery plans; it does not prove permission, execution,
health, or historical settings. Plan targets use the shared directional cutoffs,
not independent per-window SOC targets.

## Latest readings and current flow

Snapshot power is a non-negative magnitude; use explicit Grid import/export
and ESS charge/discharge directions. Timeseries Grid power is positive for
import and negative for export; battery power is positive for discharge and
negative for charge (kW). Signed min/max retain both directions.

Each component's dataStatus and updatedAt apply to its properties. A gateway
report does not prove all components updated together. FRESH supports current
facts, STALE only a dated last record, and UNAVAILABLE no record. These states
do not establish connectivity, zero, or idle. Keep other usable groups.

For flow, AVAILABLE means the returned complete current paths; an empty list
means no active flow. PARTIAL supports only the returned paths, not a complete
allocation. UNAVAILABLE supports no current path conclusion, even if empty.
Use the flow time and values; do not allocate or replace paths from component
totals. Current flow is neither period energy nor evidence of its own cause.

## Historical trends and events

Timeseries summaries describe the full source series; representative points
illustrate shape, not every sample. Use returned coverage and actual timestamps.
Do not integrate representatives into energy totals, infer exact event-boundary
values from nearby points, or fill missing segments.

Events describe the returned subject, occurrence, recovery, and platform-resolved
lifecycle. Recovered events are historical, not current faults. An empty list
means no known matching event returned, not a health guarantee. The query window
is not an event duration. Use a matching event's actual interval for downstream
behavior questions; temporal overlap alone does not prove causality.

## Period statistics and economics

Preserve returned intervals, timezone, units, accounting definitions, availability,
and per-metric comparison readiness. An unavailable metric does not invalidate
others. Unfinished periods are valid accumulated values, not automatically
comparable to complete periods. If comparability is not established, report
values separately without a performance judgment.

Use platform KPIs, costs, revenue, attribution, and savings; do not reconstruct
their formulas or tariff settlement from neighboring totals. Simple arithmetic
may compare compatible values; a relative difference needs a non-zero baseline.
A platform calculation is still authoritative returned evidence, not an Agent
inference. An Agent's new arithmetic must have complete compatible inputs and
an explicit operation when material.

Period composition is requested only for asked sources or destinations:
load supply, battery charging supply, or PV destinations. Use returned path
energy and shares, not directional component totals or Snapshot flow. READY
means complete attribution; NOT_READY means unavailable, not zero. Zero-total
shares are null. Composition scope PERIOD covers the primary returned period; TIME_BUCKETS returns each TIME/TREND bucket independently. Request matching metric in metrics and breakdown. Omit composition unless attribution is requested. Comparison TIME/TREND returns both intervals with PERIOD_OFFSET pairs; preserve actual dates and missing values. Omit granularity for platform-selected bounded buckets, or specify exact requested precision.

PRICE_SERIES returns native 15-minute household import tariffs, currency and price unit, including negative prices and null unpublished intervals. It carries no energy predictions or totals. Use the actual interval boundaries and supplied publication timestamps.

Daily or time-of-day features and representative windows are bounded views:
use platform summaries for whole-period extrema and trends, not extrema guessed
from a displayed subset. High consumption in a window is not proof it caused a
period increase. Low cost is not low unit price; historic export is not future
surplus. Published future price windows do not provide future energy evidence.

## Cross-source fit and limits

Combine evidence only with compatible scope, time, units, definitions, and
availability. If sources conflict, first check whether they refer to different
times or to settings versus behavior; retain supported facts and disclose a
material unresolved conflict, rather than selecting the convenient value.

Null, missing, unsupported, stale, incomplete, and Tool failure are not numeric
zero. Use only the bounded refresh allowed by the System Prompt. Do not infer a
device fault from a Tool error. Platform normalization, flow allocation, event
lifecycle, comparison readiness, and fixed diagnosis remain platform-owned.
