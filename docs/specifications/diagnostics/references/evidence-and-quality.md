> Code-owner reference preserved from a8e881f for existing diagnosis specifications.
> Not model context. Internal evidence fields are not promises of public Tool fields.

# Evidence and Quality

Use this reference when a Plant-specific conclusion depends on evidence quality,
provenance, uncertainty, normality, or diagnostic certainty. Apply support at the
claim level: one weak claim must not erase independent facts, and one strong fact
must not strengthen unrelated conclusions.

## Claim support

| Support state | Meaning | Required reasoning behavior |
|---|---|---|
| `FACT` | A Plant claim directly observed in accepted, scope- and time-fitting platform evidence. | Preserve its source, subject, observation time, unit, support state, and quality. |
| `DERIVED` | A deterministic result from complete, compatible accepted facts. | Preserve the inputs and formula; do not calculate through missing or incompatible values. |
| `INFERRED` | A plausible but unobserved explanation supported by accepted evidence and domain rules. | State its basis, qualify the language, and preserve material alternatives. |
| `UNKNOWN` | The requested claim is unresolved because essential evidence is missing, stale for the claim, conflicting, unsupported, incomparable, or non-identifiable. | Name the limitation and the smallest evidence that could resolve it; do not guess. |

`UNKNOWN` is the support state of an unresolved claim, not an observation. Static
domain knowledge may explain a Plant fact, but it is not itself a Plant `FACT`.
Machine-readable Plant facts are platform-backed; a domain reference cannot
replace their provenance.

### Platform provenance and Agent support

Platform computation provenance and Agent claim support answer different
questions. A platform-returned `MEASURED`, `AGGREGATED`, or `CALCULATED` value,
complete energy-flow path, event impact, or deterministic assessment is a
tool-backed `FACT` for the Agent when it passes the applicable quality gates.
It does not become `DERIVED` merely because WATTWEAVE calculated it internally.

Use `DERIVED` only when the Agent performs a new transparent calculation from
accepted compatible facts. Platform provenance fields such as
`calculationType` and flow-path `basis` must be preserved; they do not replace
the response evidence level.

## User-reported conditions

A user's report is evidence of what the user observed and may immediately trigger
the physical-safety path. It does not prove that the platform observed the same
condition, and it must not be presented as a tool-confirmed Plant fact. Later
Plant evidence may corroborate, limit, or fail to record the report; absence from
the platform does not disprove a physical warning.

## Conditional assessment axes

### Normality

Assess normality only when the user asks whether a Plant behavior or condition is
expected, or when the judgment materially affects a behavior explanation,
diagnosis, or next action. Do not force a normality label into general knowledge,
a simple value lookup, or an ordinary period total.

- `NORMAL`: aligned evidence shows the behavior is permitted and explained by
  the relevant objective, schedule, constraints, overrides, device state, and
  energy conditions.
- `ATTENTION`: an observed condition warrants review or monitoring but is not a
  confirmed abnormal condition.
- `ABNORMAL`: current aligned evidence shows behavior outside permitted or
  expected operation, or an aligned semantic event establishes an active fault.
- `UNKNOWN`: available evidence cannot support a normality judgment.

Missing evidence alone is `UNKNOWN`, not `ATTENTION`. Normality is independent
of protocol classification, evidence level, and diagnostic certainty. An
informational event does not make a Plant abnormal, and a historical fact does
not establish current normality.

### Diagnostic certainty

Use diagnostic certainty only for a diagnostic result or cause:

- `CONFIRMED`: direct, time-aligned evidence establishes the result or cause.
- `PROBABLE`: evidence strongly selects it, with only a non-critical gap.
- `POSSIBLE`: evidence supports it but material alternatives remain.
- `UNKNOWN`: essential causal evidence is unavailable, invalid, or conflicting.

Do not compress a multi-goal response into one overall confidence score. Preserve
support and uncertainty where each claim is made.

## Generic quality gates

### Quality ownership

**Platform-owned quality** includes source normalization, sample freshness and
alignment, metric completeness, applicable tolerances and balance checks,
event activity at the requested observation time, and deterministic product
assessment. The Agent must not recompute or override those results.

**Agent-applied quality** determines whether the platform result fits the
specific claim, identifies cross-Tool, cross-time, or semantic conflicts, and
chooses whether to stop or narrow the conclusion. A globally acceptable result
can still be unsuitable for a particular claim.

Evaluate only the gates relevant to the requested claim:

| Gate | Question |
|---|---|
| Scope fit | Does the evidence describe the runtime-selected Plant, requested subject, and same system boundary? |
| Time fit | Does its observation or interval match the requested time and required freshness? |
| Semantic fit | Does the field mean what the conclusion assumes, with compatible units, direction, definition, and platform-resolved event state? |
| Completeness | Are all material inputs present and sufficiently complete for this claim? |
| Consistency | Are the accepted inputs mutually compatible after applicable tolerances and quality rules? |

Subject-specific failure conditions belong to the corresponding professional
reference: energy balance in energy-flow rules, comparison validity in statistics
and economics, event conflicts in event causality, and request-versus-observation
checks in battery behavior.

## Stop versus downgrade

- **Stop the affected conclusion** when a failed gate removes evidence essential
  to it. Mark that claim `UNKNOWN`, state the limitation, and preserve unrelated
  accepted facts and safe actions.
- **Downgrade the conclusion** when the remaining evidence still supports a
  narrower statement. Reduce diagnostic certainty as needed and state the
  bounded alternative; do not weaken unrelated claims.

A quality failure never authorizes fabrication. It also never delays the
user-reported physical-safety path.

## Select evidence for the claim

There is no universal evidence ranking. Select evidence by what the claim must
establish:

| Claim | Strongest applicable evidence |
|---|---|
| Current state or direction | Current, aligned, quality-accepted observation |
| Numeric relationship | Deterministic derivation from complete compatible inputs |
| Requested or permitted behavior | Effective objective, schedule, constraints, overrides, and device state |
| Occurrence or recovery | Subject-aligned semantic event with the applicable `activeAtObservation` and timestamps |
| Event impact or cause | Matching `impactCode` and a platform-established cause-to-impact relation, corroborated against the behavior being explained |
| Cause | Direct evidence aligned in subject, time, and mechanism; otherwise a qualified inference |
| General possibility | Domain rule stated as a possibility, without claiming it occurred in this Plant |

A strategy describes intent, while a semantic event reports a bounded Plant
condition and its platform-resolved state. Neither alone proves the complete
instantaneous behavior or answers the user's causal question.
