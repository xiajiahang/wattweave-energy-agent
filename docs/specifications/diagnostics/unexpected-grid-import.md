# Unexpected Grid Import

## Ownership and invocation

The Tool Service executes this code-owned workflow when
`diagnose_plant_behavior` receives `UNEXPECTED_GRID_IMPORT`. Its internal
request contains the Adapter-bound `plantId` and an explicit observation or
interval time. The Agent does not execute this decision tree. Import itself is
not an abnormal condition.

## Shared contracts

This specification owns only the phenomenon-specific deterministic path. Shared
data meaning follows the [Plant data contract](../../../shared/home-energy/references/runtime/plant-data-contract.md),
[evidence and quality](references/evidence-and-quality.md),
and the normative [Tool schemas](../../../shared/home-energy/assets/tool-schemas.json).

## Required evidence

- `get_plant_snapshot` supplies aligned current Grid/ESS directions, relevant
  power and SOC, platform-reported flow paths and deficit evidence, observation
  time, and claim-relevant quality.
- `get_plant_properties` supplies the platform-resolved objective/action,
  schedule or override, Grid-charging permission, applicable reserve or other
  discharge limit, ESS availability/restriction, and assessment completeness.
- Retrieve current health, semantic events, or bounded history only for an
  unresolved material restriction. A Low PV contribution additionally requires
  the valid comparison owned by `low-pv-generation.md`.

## Decision order

1. Establish the premise from accepted current evidence. Grid must be
   `IMPORTING`; another accepted direction uses `PREMISE_NOT_OBSERVED`, while an
   unknown direction cannot establish or disprove import.
2. Apply time, quality, and consistency gates. Use the platform's flow status
   and balance acceptance rather than recomputing them. A usable Grid-direction
   fact may survive unavailable paths, but causal source allocation remains
   `UNKNOWN`.
3. Use platform-returned deficit and flow evidence to distinguish household
   demand, ESS charging demand, and eligible local supply only to the extent the
   platform establishes them. Aggregate powers alone do not identify how Grid
   energy is allocated.
4. Check intentional Grid charging first. `GRID_CHARGING_BY_PLAN` requires an
   effective permitted charging action, observed ESS charging, and a
   platform-reported Grid-to-ESS path. A schedule or charging direction without
   the path cannot establish that attribution.
5. If the platform establishes a household deficit and expects ESS discharge to
   cover it, use `ess-not-discharging.md` and apply the child-consumption rules
   below. Do not infer discharge permission from available SOC or a strategy
   label.
6. If reduced PV is proposed, use `low-pv-generation.md`. Select `PV_LOW` only
   when its valid-baseline shortfall and the parent flow/deficit assessment both
   establish contribution to the observed import.
7. Select `LOAD_EXCEEDS_LOCAL_SUPPLY` only when the platform establishes a
   household deficit after all eligible local supply and no unresolved ESS
   discharge expectation remains. A balance identity or strategy name alone
   cannot establish this cause.
8. Inspect health or semantic events only for unresolved restrictions. A direct
   subject- and time-aligned impact may refine an ESS branch; a recovered event
   stays historical. Select one supported parent branch and preserve other
   contributors as evidence. If none can be selected, return
   `DATA_INSUFFICIENT`.

## Child workflow composition

Child workflows supply bounded evidence about their own phenomenon. Do not copy
either child Result Code, certainty, normality, or recommendation directly into
the Grid Import result.

- **ESS child:** a binding reserve maps to `RESERVE_SOC_REACHED`; a supported
  binding power/permission/availability/protection/fault restriction maps to
  `ESS_UNAVAILABLE`. The parent classification depends on the restriction class
  below. Child `PREMISE_NOT_OBSERVED` only establishes that ESS discharge is
  occurring; it does not prove the remaining deficit is unavoidable.
- **Low PV child:** map to `PV_LOW` only when the child establishes a valid
  shortfall and parent evidence establishes contribution to import. Parent
  certainty cannot exceed the weaker of the shortfall-cause evidence and the
  contribution evidence; import normality is not inferred from the child alone.
- A child data-gap result blocks only its dependent parent branch. Another
  independent parent branch may still complete; otherwise the parent returns
  `DATA_INSUFFICIENT`.

## Output classification

- `LOAD_EXCEEDS_LOCAL_SUPPLY`, `RESERVE_SOC_REACHED`, and
  `GRID_CHARGING_BY_PLAN` are `CONFIRMED` and `NORMAL` only when their required
  platform evidence is complete.
- `ESS_UNAVAILABLE` is `CONFIRMED`; use `NORMAL` for an expected configured
  limitation, `ATTENTION` for protection/offline restriction without an active
  fault, and `ABNORMAL` for an aligned active fault.
- `PV_LOW` certainty cannot exceed its weakest required child/parent evidence.
  Use `NORMAL` only when the supported PV cause is an expected environmental or
  operating response; use `ATTENTION` or `ABNORMAL` only when the mapped PV
  evidence establishes that condition. Import alone never supplies abnormality.
- `DATA_INCONSISTENT` and `DATA_INSUFFICIENT` use `UNKNOWN` certainty and
  normality. `PREMISE_NOT_OBSERVED` follows the shared non-diagnostic response
  contract and emits no diagnostic Result Code.

## Stop conditions

Platform-reported inconsistent balance or flow returns `DATA_INCONSISTENT`.
Missing/stale decisive evidence, unavailable paths required for attribution,
unknown critical settings, or unresolved aligned conflict returns
`DATA_INSUFFICIENT`. Preserve independent current facts and request only the
smallest resolvable gap. Unsupported history is not retried. No valid PV
baseline blocks only `PV_LOW`; it does not erase a separately established
ordinary household deficit.

## Result codes

| Result code | Required finding | Classification | recommendedActionCode |
|---|---|---|---|
| `LOAD_EXCEEDS_LOCAL_SUPPLY` | Platform establishes household demand above all eligible local supply with no unresolved ESS expectation | `CONFIRMED`, `NORMAL` | `MONITOR_OPERATION` |
| `PV_LOW` | Valid PV shortfall plus parent evidence establishes contribution to import | Apply PV mapping rule above | `REVIEW_PV_EVIDENCE` |
| `RESERVE_SOC_REACHED` | Binding reserve prevents expected ESS coverage of household demand | `CONFIRMED`, `NORMAL` | `REVIEW_RESERVE_SETTING` |
| `ESS_UNAVAILABLE` | Supported binding ESS restriction contributes to the deficit | Apply ESS restriction rule above | `REVIEW_ESS_LIMITATION` |
| `GRID_CHARGING_BY_PLAN` | Effective permitted action and platform path establish Grid-to-ESS charging | `CONFIRMED`, `NORMAL` | `REVIEW_SCHEDULE` |
| `DATA_INCONSISTENT` | Platform reports invalid balance or inconsistent flow evidence | `UNKNOWN`, `UNKNOWN` | `REFRESH_SNAPSHOT` |
| `DATA_INSUFFICIENT` | Required evidence is unavailable/conflicting or no parent cause can be selected | `UNKNOWN`, `UNKNOWN` | `REQUEST_MISSING_EVIDENCE` |

## Result contract

Return the bounded parent outcome, decisive findings, missing evidence, and one
recommendation code through the normative aggregate Tool output schema. The
Agent owns household wording and must not replay this workflow.
