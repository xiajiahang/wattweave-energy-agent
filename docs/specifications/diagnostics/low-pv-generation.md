# Low PV Generation

## Ownership and invocation

The Tool Service executes this code-owned workflow when
`diagnose_plant_behavior` receives `LOW_PV_GENERATION`. Its internal request
contains the Adapter-bound `plantId` and an explicit observation or interval
time; an interval may include a supported baseline. The Agent does not execute
this decision tree. The user's impression alone does not establish a shortfall.

## Shared contracts

This specification owns only the phenomenon-specific deterministic path. Shared
data meaning follows the [Plant data contract](../../../shared/home-energy/references/runtime/plant-data-contract.md),
[evidence and quality](references/evidence-and-quality.md),
and the normative [Tool schemas](../../../shared/home-energy/assets/tool-schemas.json).

## Required evidence

- **Current claim:** use `get_plant_snapshot` for current PV power, observation
  time, PV state, and claim-relevant quality. A current snapshot cannot establish
  period energy.
- **Period claim:** use `get_plant_statistics` for the explicit Plant-timezone
  interval, PV energy, completeness, and calculation provenance. A period total
  cannot establish instantaneous behavior.
- Use `get_plant_context` only when installed rating or declared capability is
  material. It does not supply the Plant timezone or an expected-output value.
- A valid baseline must be platform expected output, condition-comparable
  history, comparable recent periods, or a platform/installer-supported range
  with the operating-condition evidence it requires. Request only supported
  canonical evidence; never invent a weather or irradiance Tool/property.
- For cause analysis, retrieve only relevant current limits, curtailment,
  overrides, PV availability, health, semantic events, or history that can
  distinguish the remaining candidates.

## Decision order

1. Establish current versus period scope, metric, unit, observation/interval,
   and the Plant timezone resolved by the service. Apply freshness or completeness and
   cross-evidence compatibility before comparing.
2. Select the first usable baseline in this order: platform expected output for
   the Plant and time; condition-comparable history; comparable recent periods;
   or a supported range using installed rating plus required operating
   conditions. Installed rating alone is never instantaneous expected power or
   a daily-energy baseline.
3. Require like-for-like metric definition, unit, duration, interval boundaries,
   completeness, relevant configuration, season/time-of-day, and weather or
   irradiance conditions when the baseline depends on them. Recency alone does
   not create comparability. With no valid baseline, return
   `NO_VALID_BASELINE` without calling generation low or abnormal.
4. Use the baseline's explicit expectation/range and tolerance. No universal
   percentage threshold is valid. If quality-accepted comparison evidence shows
   output is not below expectation, use `PREMISE_NOT_OBSERVED`. Derive a
   difference only from complete compatible inputs.
5. After establishing a shortfall, evaluate aligned measured weather,
   irradiance, and time-dependent expectation. A clock hour does not prove solar
   conditions, and a generic weather guess does not explain this Plant.
6. Evaluate platform-returned active curtailment/derating, plan or override,
   input availability, PV state, and health. A configured limit is causal only
   when the platform establishes that it binds the assessed output. Partial
   input requires direct per-input or normalized platform evidence.
7. Evaluate semantic events for the assessed interval. Use only a matching
   subject and platform-established impact; current causality requires activity
   at the observation time. A recovered event may explain its aligned historical
   interval but not a current fault.
8. Prefer a direct aligned fault, derating, or input-impact result over a generic
   environmental explanation. If evidence supports a candidate without fully
   establishing it, apply the classification rules below. If no candidate can be
   selected or material evidence conflicts, return `DATA_INSUFFICIENT`.

## Output classification

- **Platform-established causal effect:** use `CONFIRMED` only when the platform
  assessment or semantic event directly establishes the cause-to-shortfall
  relation for the assessed time.
- Use `PROBABLE` when a valid baseline and aligned measured evidence strongly
  select a cause with only a non-critical gap. Use `POSSIBLE` when that cause is
  supported but a material alternative remains; if the evidence cannot select a
  cause at all, use `DATA_INSUFFICIENT` with `UNKNOWN`.
- `EXPECTED_TIME_OF_DAY` is `CONFIRMED` and `NORMAL` only when a valid
  time-dependent expectation directly explains the observed lower value.
- `LOW_IRRADIANCE_OR_WEATHER` is `NORMAL` only when the accepted expectation
  establishes the output as an expected response; otherwise normality is
  `UNKNOWN` even when the cause is probable or possible.
- A scheduled operating limit is `NORMAL`; an active protection derating is
  `ATTENTION`; an aligned active device fault uses `DEVICE_FAULT` and
  `ABNORMAL`.
- `PV_INPUT_PARTIAL` is `ATTENTION` without an established active fault. A fault
  uses `DEVICE_FAULT`; do not encode both conclusions in one Result Code.
- `NO_VALID_BASELINE` and `DATA_INSUFFICIENT` use `UNKNOWN` certainty and
  normality. `PREMISE_NOT_OBSERVED` follows the shared non-diagnostic response
  contract instead of emitting a diagnostic Result Code.

## Stop conditions

No valid baseline returns `NO_VALID_BASELINE`. Missing or stale decisive
measurements, incompatible intervals, insufficient period coverage, conflicting
evidence, or an established shortfall with no selectable cause returns
`DATA_INSUFFICIENT`. Preserve independent facts and any separately confirmed
health condition without turning it into proof of a quantified shortfall.
Unsupported optional history is not retried; use a supported comparable source
or stop at the bounded result.

## Result codes

| Result code | Required finding | Classification | recommendedActionCode |
|---|---|---|---|
| `LOW_IRRADIANCE_OR_WEATHER` | Valid comparison plus aligned measured environmental evidence supports the effect | Apply environmental certainty and normality rules above | `MONITOR_OPERATION` |
| `EXPECTED_TIME_OF_DAY` | Valid time-dependent expectation directly explains the lower value | `CONFIRMED`, `NORMAL` | `MONITOR_OPERATION` |
| `POWER_DERATING_ACTIVE` | Effective binding curtailment/derating explains reduced output | `CONFIRMED`; `NORMAL` if scheduled, `ATTENTION` if protection-based | `REVIEW_PV_LIMIT` |
| `PV_INPUT_PARTIAL` | Direct input-availability evidence explains reduced generation without an established active fault | `CONFIRMED`, `ATTENTION` | `REVIEW_PV_INPUTS` |
| `DEVICE_FAULT` | Aligned active device fault establishes impact on the assessed shortfall | `CONFIRMED`, `ABNORMAL` for the affected interval | `CONTACT_SUPPORT` |
| `NO_VALID_BASELINE` | No comparable expectation is available | `UNKNOWN`, `UNKNOWN` | `REQUEST_VALID_BASELINE` |
| `DATA_INSUFFICIENT` | Comparison or cause cannot be selected from accepted evidence | `UNKNOWN`, `UNKNOWN` | `REQUEST_MISSING_EVIDENCE` |

## Result contract

Return the bounded outcome, decisive findings, missing evidence, and one
recommendation code through the normative aggregate Tool output schema. The
Agent owns household wording and must not replay this workflow.
