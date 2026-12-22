# Unexpected Grid Export

## Ownership and invocation

The Tool Service executes this code-owned workflow when
`diagnose_plant_behavior` receives `UNEXPECTED_GRID_EXPORT`. Its internal
request contains the Adapter-bound `plantId` and an explicit observation or
interval time. The Agent does not execute this decision tree. Export itself is
not evidence of a fault or lost value.

## Shared contracts

This specification owns only the phenomenon-specific deterministic path. Shared
data meaning follows the [Plant data contract](../../../shared/home-energy/references/runtime/plant-data-contract.md),
[evidence and quality](references/evidence-and-quality.md),
and the normative [Tool schemas](../../../shared/home-energy/assets/tool-schemas.json).

## Required evidence

- `get_plant_snapshot` supplies the aligned current Grid/ESS directions, power,
  SOC, component state, platform-reported current paths, observation time, and
  claim-relevant quality.
- `get_plant_properties` supplies the platform-resolved objective/action,
  schedule or override, applicable SOC boundary, charging permission and
  restrictions, export permission/limit, and assessment completeness.
- Retrieve current health, semantic events, or bounded property history only
  when the platform assessment leaves a material branch unresolved.

## Decision order

1. Establish the premise from accepted current evidence. Grid must be
   `EXPORTING`; another accepted direction uses `PREMISE_NOT_OBSERVED`, while
   unknown direction cannot establish or disprove export.
2. Apply time, quality, and consistency gates. Use platform flow status and
   balance acceptance; do not recompute either to manufacture an explanation.
3. Check effective export permission and limit. A platform-confirmed violation
   is an independent `ABNORMAL` fact: stop normal-cause selection and return
   `DATA_INSUFFICIENT` for an unresolved cause. An uncertain breach remains
   unknown and requires only the missing aligned limit evidence.
4. Check intentional export. `EXPORT_REQUESTED_BY_STRATEGY` requires an effective
   permitted export action matching the observation. A strategy name, tariff,
   or schedule definition without the platform-resolved current action is not
   enough and does not attribute the source.
5. Check platform-established PV surplus and eligible ESS charging. If the
   operating assessment expects additional charging but the battery does not
   perform it, use `ess-not-charging.md` and apply the child-consumption rules
   below.
6. Select `PV_SURPLUS_AFTER_LOCAL_USE` only when the platform-reported current
   paths and assessment establish PV export after eligible local use and
   charging. Never reconstruct or redistribute export from aggregate port
   powers. If paths do not identify the exporting source, preserve the supported
   Grid direction and source attribution remains `UNKNOWN`.
7. If still unresolved, inspect only subject- and time-aligned health or semantic
   events. A direct platform-established impact may refine an ESS limitation;
   recovered or unrelated events do not prove a current cause.
8. Select one parent Result Code from the supported branches. Preserve other
   established contributors as evidence. Conflicting explanations or missing
   decisive paths/settings return `DATA_INSUFFICIENT`.

## Child workflow composition

Use ESS Not Charging only to determine whether an expected eligible charging
action was absent/reduced and whether a supported limitation contributed to
export. Consume the child premise outcome, decisive evidence, and supported
cause. Do not copy the child Result Code, certainty, normality, or recommendation
into the parent result.

- A binding upper SOC maps to `SOC_UPPER_LIMIT_REACHED`.
- A supported binding charge-power, availability, permission, protection, or
  fault restriction maps to `ESS_CHARGE_LIMITED`, with parent classification
  determined below.
- Child `DATA_INSUFFICIENT` makes the parent cause insufficient only when ESS
  charging eligibility is decisive and no independent parent branch resolves
  export.
- Child `PREMISE_NOT_OBSERVED` establishes that charging is occurring; it does
  not by itself explain the remaining export or prove that more charging was
  expected.

## Output classification

- `PV_SURPLUS_AFTER_LOCAL_USE`, `SOC_UPPER_LIMIT_REACHED`, and
  `EXPORT_REQUESTED_BY_STRATEGY` are `CONFIRMED` and `NORMAL` only when their
  required platform evidence is complete.
- `ESS_CHARGE_LIMITED` is `CONFIRMED`; use `NORMAL` for an expected configured
  limit, `ATTENTION` for active protection/offline restriction without an
  established fault, and `ABNORMAL` for an aligned active fault.
- `DATA_INCONSISTENT` uses `UNKNOWN` certainty and normality.
- `DATA_INSUFFICIENT` uses `UNKNOWN` certainty and normality, except normality is
  `ABNORMAL` when an export-limit violation is independently confirmed. That
  independent violation does not increase certainty about its unresolved cause.
- `PREMISE_NOT_OBSERVED` follows the shared non-diagnostic response contract and
  emits no diagnostic Result Code.

## Stop conditions

Platform-reported inconsistent balance or flow returns `DATA_INCONSISTENT`.
Missing/stale decisive values, unavailable paths, unknown critical settings, or
conflicting aligned evidence returns `DATA_INSUFFICIENT`. Preserve usable Grid
direction and any complete paths, but do not infer a missing source allocation.
Unsupported history is not retried. Missing tariff evidence prohibits a value or
profitability claim but does not erase an otherwise supported physical cause.

## Result codes

| Result code | Required finding | Classification | recommendedActionCode |
|---|---|---|---|
| `PV_SURPLUS_AFTER_LOCAL_USE` | Platform paths/assessment establish PV export after eligible local use and charging | `CONFIRMED`, `NORMAL` | `MONITOR_OPERATION` |
| `SOC_UPPER_LIMIT_REACHED` | Binding upper SOC prevents additional eligible charging and contributes to export | `CONFIRMED`, `NORMAL` | `MONITOR_OPERATION` |
| `ESS_CHARGE_LIMITED` | Supported binding ESS charging restriction contributes to export | Apply ESS limitation rule above | `REVIEW_CHARGE_LIMIT` |
| `EXPORT_REQUESTED_BY_STRATEGY` | Effective permitted export action matches observed export | `CONFIRMED`, `NORMAL` | `REVIEW_STRATEGY` |
| `DATA_INCONSISTENT` | Platform reports invalid balance or inconsistent flow evidence | `UNKNOWN`, `UNKNOWN` | `REFRESH_SNAPSHOT` |
| `DATA_INSUFFICIENT` | Required evidence is unavailable/conflicting or no parent cause can be selected | Apply insufficient-evidence rule above | `REQUEST_MISSING_EVIDENCE` |

## Result contract

Return the bounded parent outcome, decisive findings, missing evidence, and one
recommendation code through the normative aggregate Tool output schema. The
Agent owns household wording and must not replay this workflow.
