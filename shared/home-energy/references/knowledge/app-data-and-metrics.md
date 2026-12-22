# App Data and Metrics

Use this reference to explain what WATTWEAVE household energy data points represent,
which time boundary each one describes, and what conclusions they do or do not
support. Start from the data point the user is asking about. Units are metadata,
not the subject of a general lesson. Use household-facing names here; load the
[Plant data contract](../runtime/plant-data-contract.md) only when canonical
fields, signs, enums, or Tool integration details matter.

## Current Plant data points

Current data describes one observation time, not an accumulated day or month.

| Data point | Unit | What it represents | Interpretation boundary |
|---|---:|---|---|
| **Solar power** | kW | Power currently produced by PV inside the Plant boundary | It is not expected or available solar power and does not by itself show period generation. |
| **Home-use power** | kW | Current aggregate demand represented by WATTWEAVE for the Plant's Load boundary | It is not a per-appliance breakdown unless a separate supported point provides one. |
| **Grid exchange power and direction** | kW | Current power imported from or exported to the Grid | Import and export are opposite directions of one bidirectional boundary; use the reported direction or canonical sign rule. |
| **ESS exchange power and direction** | kW | Current power entering the ESS while charging or leaving it while discharging | It describes current exchange, not stored energy, usable capacity, or period throughput. |
| **Battery level (SOC)** | % | Current battery energy state reported by WATTWEAVE | It does not replace the platform-provided currently chargeable or dischargeable energy and does not state remaining runtime by itself. |
| **Component states** | — | Current normalized operating states for PV, Grid, ESS, and Load | A state describes observed operation; it does not alone prove the strategy or cause behind it. |
| **Observation time and quality** | — | When the current values apply and whether they are fresh, complete, and mutually usable | Values from different times or with inadequate quality must not be presented as one current state. |

## Realtime energy-flow data

WATTWEAVE supplies current source-to-sink paths, their availability scope, and the
power on each reported path. This is distinct from the aggregate PV, Load, Grid,
and ESS powers and is authoritative for questions such as “where is the power
coming from?” or “where is it going?”. Use the reported paths; do not reconstruct
an authoritative split from the aggregate powers.

Realtime paths describe what is happening at the observation time. They do not
alone explain why it is happening and do not describe energy accumulated across
a period. Load [Home energy system](home-energy-system.md) for the household flow
model and the boundary between current flow and causal explanation.

## Period energy data points

Period data accumulates energy over an explicit interval in the Plant timezone.

| Data point | Unit | What it represents during the requested interval |
|---|---:|---|
| **Solar generation** | kWh | Energy produced by PV |
| **Home consumption** | kWh | Energy consumed at the Plant's Load boundary |
| **Grid import** | kWh | Energy received from the Grid |
| **Grid export** | kWh | Energy sent to the Grid |
| **ESS charge energy** | kWh | Energy entering the declared ESS accounting boundary |
| **ESS discharge energy** | kWh | Energy leaving the same declared ESS accounting boundary |

Grid import and export can both be greater than zero in one period because they
accumulate different moments. ESS charge and discharge are directional
throughput totals, not opening or closing battery inventory; subtracting them
does not by itself give an exact stored-energy change. The six totals measure
different boundaries and need not be equal. They cannot reconstruct the exact
source-to-sink paths at a particular instant.

A total and a time series are two views of a period metric. Hourly, daily, or
monthly resolution changes how the values are grouped, not what the data point
means.

## Platform-calculated metrics

When WATTWEAVE exposes a calculated metric, use its product definition rather than
substituting a familiar industry formula.

| Metric family | The household question it answers |
|---|---|
| **Solar self-consumption** | How much generated solar was retained or used within the household system rather than exported, under the WATTWEAVE attribution rule |
| **Self-sufficiency** | How much household demand was supplied by eligible local energy rather than the Grid, under the WATTWEAVE attribution rule |
| **Grid dependency** | How strongly household demand relied on imported Grid energy under the declared definition |
| **PV utilization** | How actual PV production compared with the platform-defined available or harvestable solar-energy reference |
| **ESS efficiency or equivalent cycles** | How storage throughput relates to the declared conversion boundary or usable capacity under the selected convention |
| **Cost, export revenue, and total economic result** | What the applicable tariff and settlement rules produced for the interval |
| **Savings** | The difference from a declared counterfactual baseline, not merely the difference from an unmatched earlier bill |

These names are not interchangeable. Exact definitions can depend on energy
attribution, ESS opening and closing inventory, tariffs, usable capacity,
complete inputs, and a non-zero denominator. Load [Data interpretation](../runtime/plant-data-contract.md)
when interpreting metric compatibility, and [Bills and energy saving](bills-and-energy-saving.md)
when explaining household cost, revenue, or savings.

## Time scope and fair comparison

Interpret calendar periods in the Plant timezone and preserve the returned
interval:

- realtime values apply at their `asOf` time;
- “today” and “this month” are normally incomplete, accumulating periods;
- yesterday and a previous calendar month are normally completed periods;
- a billing period can differ from a calendar month;
- a comparison is meaningful only when intervals, accounting definitions, and
  completeness are sufficiently aligned.

Do not compare today-so-far with all of yesterday, or month-to-date with a full
previous month, as though the durations were equal. Align the cutoff or state
the limitation.

## Value and availability states

A measured zero means the data point was available and its value was zero.
Missing or null means no usable value was supplied in the result; unsupported
means the Plant does not provide that point; stale means the observation is too
old for the requested conclusion; incomplete means a period is only partly
covered. A Tool error is an execution failure, not any of those measured states.

Name the affected point and limitation. Do not turn missing, stale, incomplete,
unsupported, or failed data into zero or into evidence of a device fault.

## Plant evidence boundary

The meaning of a WATTWEAVE data point is stable domain knowledge. Any claim about
this household's current value, direction, path, period total, ratio, economic
result, or data condition requires the corresponding Plant evidence with its
observation time or interval and quality.
