# ESS Not Discharging

## Ownership and invocation

The Tool Service executes this code-owned workflow when
`diagnose_plant_behavior` receives `ESS_NOT_DISCHARGING`. Its internal request
contains the Adapter-bound `plantId` and an explicit observation or interval
time. The Agent selects the type and time but does not execute this decision tree.

## Shared contracts

This specification owns only the phenomenon-specific deterministic path. Shared
data meaning follows the [Plant data contract](../../../shared/home-energy/references/runtime/plant-data-contract.md),
[evidence and quality](references/evidence-and-quality.md),
and the normative [Tool schemas](../../../shared/home-energy/assets/tool-schemas.json).

## Required evidence

- `get_plant_snapshot`: aligned ESS direction, actual power, SOC, component
  state, energy flow, `asOf`, and quality.
- `get_plant_properties`: the minimum relevant members of
  `STRATEGY_AND_PLAN`, `LIMITS_AND_CONSTRAINTS`, and `ESS_OPERATION`, including
  the platform-returned deterministic assessment of expected direction,
  schedule activity, applicable SOC/Backup Reserve boundary, permission,
  configured maximum discharge power, known restrictions, and assessment
  completeness, and any platform-supported power expectation or
  behavior-consistency result.
- If the platform assessment leaves the cause unresolved, use
  `HEALTH_AND_ALARMS`, then `get_plant_events` or property history only for the
  remaining time-aligned candidates.

## Decision order

1. Classify and validate the user's premise:
   - **Absent-direction premise:** accepted `IDLE` or `CHARGING` establishes
     absent discharging. Accepted `DISCHARGING` disproves only this premise and
     uses `PREMISE_NOT_OBSERVED`; `UNKNOWN` establishes neither state.
   - **Low-power premise:** accepted `DISCHARGING` establishes actual
     discharging, but a same-direction observation does not disprove a low-power report.
     Establish the shortfall only from a platform-supported power expectation,
     behavior-consistency assessment, or explicit binding restriction applicable
     to this observation. Configured maximum power alone is insufficient. If the
     platform confirms power is not below its applicable expectation, use
     `PREMISE_NOT_OBSERVED`; if no expectation is available, keep the premise
     unresolved.
2. Apply freshness, scope, consistency, and claim-relevant flow-quality gates. A bounded refresh
   may replace stale current evidence; a Tool failure is not an ESS fault.
3. Consume the platform-returned deterministic assessment. Do not independently
   reconstruct schedule activation, configuration precedence, SOC-boundary
   selection, permission, or controller decisions.
4. For absent direction, compare expected and observed directions only when the
   platform establishes `DISCHARGE` for the observation time. The expected sink
   may be household Load or permitted Grid export, so no household deficit alone
   does not disprove an active discharge/export action. For low power, use only
   the platform-supported expectation or binding reason established in step 1.
   An unknown expectation cannot support a mismatch.
5. Use a returned binding SOC/Reserve boundary, inactive schedule, no-sink/no-
   action result, permission restriction, protection, or fault only within its
   stated time and applicability. Available SOC or a strategy label alone is not
   a cause.
6. Treat configured maximum discharge power as a ceiling, not an expected-power
   baseline. It may confirm that an explicit limit is configured, but cannot by
   itself establish either the low-power premise or its cause.
7. If discharging is expected but no supported cause is returned, inspect aligned
   state and time-aligned semantic events. Select a confirmed direct cause first;
   otherwise return `DATA_INSUFFICIENT` rather than inventing a device failure.

## Output classification

- No eligible sink/action, a binding reserve boundary, an inactive schedule, or
  a platform-established no-discharge action is `CONFIRMED` and `NORMAL`.
- `DISCHARGE_POWER_LIMITED` is `CONFIRMED`. It is `NORMAL` for an intended
  configured limit and `ATTENTION` only when the platform marks a supported
  non-fault restriction as requiring review. Protection and fault use their
  dedicated Result Codes instead of this general limitation code.
- Active protection is `CONFIRMED`, `ATTENTION`; an aligned active fault is
  `CONFIRMED`, `ABNORMAL`.
- `DATA_INSUFFICIENT` uses `UNKNOWN` certainty and normality.
  `PREMISE_NOT_OBSERVED` is the shared non-diagnostic outcome and emits no
  diagnostic Result Code.

## Stop conditions

Missing or stale decisive observations, an incomplete direction/power
assessment, incompatible timestamps, conflicting properties/events, or
unavailable causal evidence stops the unsupported conclusion. A missing
low-power expectation leaves that premise and cause unknown; it does not prove
normal power. Preserve valid current facts. Do not reconstruct energy paths,
infer an internal controller decision, or repeatedly query an unsupported
property.

## Result codes

| Result code | Required finding | Certainty | Normality | recommendedActionCode |
|---|---|---|---|---|
| `NO_LOAD_DEFICIT` | Platform assessment confirms there is no eligible household or export discharge action | `CONFIRMED` | `NORMAL` | `MONITOR_OPERATION` |
| `DISCHARGE_CUTOFF_REACHED` | Discharge cutoff SOC is confirmed as blocking discharge | `CONFIRMED` | `NORMAL` | `REVIEW_DISCHARGE_CUTOFF` |
| `RESERVE_SOC_REACHED` | Backup Reserve SOC is confirmed as blocking discharge | `CONFIRMED` | `NORMAL` | `REVIEW_RESERVE_SETTING` |
| `SCHEDULE_NOT_ACTIVE` | Platform assessment confirms the required discharge/export window is inactive without a superseding action | `CONFIRMED` | `NORMAL` | `REVIEW_SCHEDULE` |
| `STRATEGY_DOES_NOT_REQUEST_DISCHARGE` | Platform assessment confirms no current discharge action | `CONFIRMED` | `NORMAL` | `REVIEW_STRATEGY` |
| `DISCHARGE_POWER_LIMITED` | An explicit current restriction or controller assessment confirms the reason for absent or reduced discharging | `CONFIRMED` | Apply limitation rule above | `REVIEW_DISCHARGE_LIMIT` |
| `DEVICE_PROTECTION_ACTIVE` | Current aligned protection blocks or reduces discharging | `CONFIRMED` | `ATTENTION` | `FOLLOW_PROTECTION_GUIDANCE` |
| `DEVICE_FAULT` | Current aligned device fault explains the observed behavior | `CONFIRMED` | `ABNORMAL` | `CONTACT_SUPPORT` |
| `DATA_INSUFFICIENT` | Expected behavior or cause is unavailable, incomplete, or conflicting | `UNKNOWN` | `UNKNOWN` | `REQUEST_MISSING_EVIDENCE` |

## Result contract

Return the bounded outcome, decisive findings, missing evidence, and one
recommendation code through the normative aggregate Tool output schema. The
Agent owns household wording and must not replay this workflow.
