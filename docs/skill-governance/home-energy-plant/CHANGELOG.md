# Home Energy Plant Skill Changelog

This development record is outside the runtime Skill filesystem and is not
Agent domain context.

## Unreleased - 2026-10-17

- Remove only “An empty result is not a health guarantee.” from the event Tool description. Keep System Prompt and specialist Skills unchanged for the U01 controlled test.
- Synchronize the machine contracts and consumer hashes. Tool Contract remains 9.0.0: no field, enum or execution semantic changes.

## 15.3.0 - 2026-10-04

- Tool Contract 9.0.0 adds paired TIME/TREND comparison, optional automatic grain, PERIOD/TIME_BUCKETS attribution and native 15-minute household import tariffs.
- Explain one-result scope, explicit-grain limits, negative tariffs and unpublished intervals in the shared reference. No System Prompt or specialist SOP change.

## 15.2.0 - 2026-10-04

- Upgrade Tool Contract to 8.0.0: Events INFO/WARNING, point/interval lifecycle,
  filtered SUMMARY and stable paged DETAIL; Timeseries SUMMARY/DETAIL.
- Add chronological TIME trends with explicit DAY/HOUR/MINUTE granularity,
  1/5/15 minute bucket widths, actual intervals and bounded exact cumulative data.
- Tool descriptions and input schemas explain selection and precision; preserve
  diagnostic terminal limits. Prompt and specialist Skill behavior are unchanged.

## 15.1.0 - 2026-10-03

- Upgrade Tool Contract to 7.0.0: signed Grid/battery timeseries, signed
  min/max summaries, and optional period energy composition.
- Explain signed conventions and period attribution in the shared data reference.
  Tool/parameter descriptions own callable enum meanings, units and constraints.
- Composition is requested only for user-requested sources/destinations; no
  new default answer expansion or System Prompt change.

## 15.0.1 - 2026-09-26

- Move the entire shared package out of skills/home-energy-plant into
  shared/home-energy. All 13 file contents and the 6.0.0 contract stay unchanged.
- Update runtime mounts, contract loaders, reference paths and sync source guidance.
  This legacy changelog path preserves the package history; it is not a runtime Skill.

## 15.0.0 - 2026-09-26

- Retire the universal Skill entry and thirteen superseded runtime/reasoning
  references; preserve six product references and compact data interpretation.
- Shared package version now tracks references, not a discoverable Skill.
  Analysis/advice have their own 1.0.0 changelogs; resident rules use Prompt 4.0.0.
- Move fixed-diagnosis boundaries into the actual Tool description; I/O and
  contract version 6.0.0 stay unchanged. Cross-repository description sync pending.
- Align daily battery plan targets with shared directional SOC cutoffs;
  remove stale Playbook/primitive diagnosis instructions and duplicate advice flow.
- Retired files remain recoverable from a8e881f. Behavior evaluation pending.

## 14.0.1 - 2026-09-26

### Changed

- Require a brief statement of the actual query window for vague time expressions;
  do not treat the chosen window as proof of continuous behavior.
- Default recent N days to Plant-local calendar days including today, while
  keeping incomplete-day cumulative values distinct from full-day comparisons.
- Keep parsing in existing Agent/tool use; no new time dictionary, runtime
  structure, component, or Tool. Based on the reviewed Tool-core time failures;
  ten-case repaired-fixture rerun completed (8/10 automated passes); M03 still
  omits its query window. See the 2026-09-26 Tool-core retest record before
  treating this instruction as fully reliable.

## 14.0.0 - 2026-09-24

### Changed

- Align the runtime capability map with Tool Contract `6.0.0`: current
  configuration and bounded timeseries replace the legacy property interfaces.
- Route period features and published price evidence through Statistics;
  distinguish event lifecycle from device health and time-scoped interval
  diagnosis from a whole-period cause.
- Keep machine fields in the Tool contract rather than duplicating schemas
  inside the model-facing Skill. Cross-repository service support is pending.

## 13.0.0 - 2026-09-21

### Changed

- Upgrade Tool Contract to `5.0.0`: Snapshot has no model arguments and returns
  only `components` and `energyFlow`; remove caller-controlled freshness.
- Group typed points under `properties`, with actual group update time and
  `FRESH` / `STALE` / `UNAVAILABLE` semantics. Preserve dated last records.
- Use non-negative power magnitude plus explicit Grid/ESS direction. No identity,
  generic component connectivity, internal balance/skew, or path basis in output.
- Flow is `AVAILABLE`, explicitly platform-confirmed `PARTIAL`, or `UNAVAILABLE`.
  Align runtime guidance; internal fixed-diagnosis evidence stays separate.

## 12.0.0 - 2026-09-21

### Changed

- Upgrade Tool Contract to `4.0.0`: `get_plant_context` returns only `name`,
  `timezone`, `currency`, and typed `systemSpecs` (`pvCapacityKw`, `essPowerKw`,
  `batteryCapacityKwh`). Unknown currency/specifications are explicit nulls.
- Remove `plantId`, `capabilities`, `contractVersions`, and untyped `ratings`
  from this Tool's public response. Identity and diagnosis quality policy remain
  internal to the platform; other Tool surfaces are unchanged.
- Align runtime references with static product information and the platform's
  unified user-facing battery capacity. No per-Plant capability discovery.

## 11.4.0 - 2026-09-21

### Changed

- Make `SKILL.md` the single owner of the household-energy operating procedure:
  Understand, Frame, Plan, Acquire, Validate, Synthesize, and Respond.
- Define Plan as Claim-first Planning without treating a Claim as a fact before
  evidence or mapping one Claim to one Tool call.
- Add explicit framing, bounded acquisition, evidence applicability,
  multi-goal synthesis, and task-completion criteria.
- Retain only cross-cutting domain invariants in the entry point and route
  conditional knowledge and reasoning through focused references.
- Remove machine Schema assets from the normal model-reading path; registered
  Tool definitions and runtime validation remain authoritative for machine
  contracts.

### Unchanged

- Tool Contract remains `3.1.0`, with six primitive evidence Tools and the
  aggregate diagnosis Tool.
- Runtime Context remains model-invisible `user_id`, `plant_id`, and Plant
  `timezone`; V1 remains read-only.

## 11.3.1 - 2026-09-20

### Fixed

- Align the Skill entry with the implemented model-invisible runtime context:
  only `user_id`, `plant_id`, and Plant `timezone` are supplied by the gateway.
- State that the runtime adapter injects Plant identity and current-time
  middleware exposes only the Plant-local timestamp to the model.
- Remove the stale implication that locale, currency, configuration, page
  state, or `plantId` is directly visible to the Agent.

### Unchanged

- Tool Contract remains `3.1.0`, System Prompt remains `3.3.0`, and all seven
  Plant Tools, domain rules, execution methods, and response policies are
  unchanged.

## 11.3.0 - 2026-09-18

### Changed

- Delegate the five supported diagnoses to the deterministic
  `diagnose_plant_behavior` Tool and make its bounded result authoritative.
- Replace five runtime Playbooks with one compact aggregate-Tool reference.
- Move detailed workflow specifications to development design documentation so
  they remain reviewable without entering Agent context.

### Unchanged

- Primitive evidence Tools remain available for non-diagnostic goals and
  separate values not returned by the aggregate diagnosis.
- Unsupported diagnoses still use evidence-bounded constrained reasoning.

## 11.2.0 - 2026-09-18

### Added

- Add Tool Contract `3.1.0` and the model-visible
  `diagnose_plant_behavior` request for the five fixed diagnosis types.
- Define observation and interval targets, an optional explicit Low PV
  baseline, and the common five-field diagnostic result.

### Unchanged

- Detailed Playbooks remain runtime-readable until the Tool Service workflow
  implementation and deterministic acceptance gates replace them.
- The original six read-only evidence Tools remain available.

## 11.1.0 - 2026-09-18

### Changed

- Define the Agent boundary as model-invisible runtime context containing only
  `user_id`, `plant_id`, and Plant `timezone`.
- Make the runtime adapter the sole source of Tool `plantId`, and use Plant
  timezone only to render the Agent clock's current timestamp.
- Remove authorization, locale, currency, configuration, and page state from
  the implied runtime context; obtain domain data from the appropriate Tool.
- Correct Tool Contract identity metadata to describe the trusted runtime
  source and the already gateway-scoped internal service.

### Unchanged

- Tool Contract request/response schemas remain `3.0.0`; the six read-only
  capabilities, evidence rules, and V1 no-control boundary are unchanged.

## 11.0.0 - 2026-09-15

### Changed

- Freeze Plant Tool Contract `3.0.0` as the machine boundary for the Skill,
  Agent adapter, fixtures, and future Tool Service.
- Hide trusted `plantId` from model-visible arguments; the adapter injects it
  while the Tool Service independently enforces authorization.
- Add shared quality, period, canonical property/metric, and normalized error
  contracts.
- Add typed `currentBehaviorAssessment` and Statistics comparison results so
  Playbooks consume platform decisions instead of untyped objects.
- Return those assessment blocks only when relevant: omit behavior assessment
  for health-only property reads and omit comparison when none was requested.
- Require an explicit comparison interval only for `EXPLICIT_PERIOD`; platform-
  selected comparison bases omit redundant null interval fields.
- Migrate S1-S10 fixtures to the new property, assessment, comparison, quality,
  and period semantics.

### Preserved boundaries

- The six read-only Tool capabilities, Goal vocabulary, execution methods,
  canonical realtime Snapshot, five diagnostic phenomena, and V1 no-control
  boundary are unchanged.

### Validation boundary

- This release freezes deterministic contracts and fixtures; live Tool-backed
  Agent behavior remains a later evaluation gate.

## 10.1.0 - 2026-09-15

### Changed

- Give all five diagnostic Playbooks the same compact dependency boundary while
  keeping them independently loadable and avoiding a new shared base reference.
- Separate absent-direction and unexpectedly-low-power ESS premises. A matching
  charge/discharge direction no longer disproves a low-power report, and
  configured maximum power remains a ceiling rather than an expectation.
- Make trusted App context the sole Plant-timezone source in Low PV diagnosis;
  require claim-matched current or period evidence and explicit certainty and
  normality selection rules.
- Remove Agent reconstruction of Grid import/export allocation from aggregate
  port powers. Grid Playbooks now consume platform-reported paths, deficit, and
  deterministic behavior assessments.
- Define bounded parent/child Playbook composition for ESS and Low PV evidence;
  parent results no longer mechanically inherit child Result Codes,
  classifications, or recommendations.
- Preserve every existing recommended-action mapping and move conditional
  output classification into explicit decision rules.

### Preserved boundaries

- The five diagnostic phenomena, all existing Result Code sets, Tool Schemas,
  response/evidence/diagnosis Schemas, and V1 read-only boundary are unchanged.
- System Prompt `2.6.0` is unchanged. Shared Runtime and professional-reasoning
  rules remain authoritative and are linked rather than copied into Playbooks.

### Validation boundary

- Static checks enforce Playbook structure, dependency ownership, prohibited
  flow reconstruction, low-power premise separation, and action-code presence.
  They do not claim to replace later Tool-backed LLM behavior evaluation.

## 10.0.0 - 2026-09-15

### Changed

- Complete the Runtime-layer ownership model across App context, goal
  understanding, execution methods, Tool selection, Plant data interpretation,
  and household response composition.
- Replace duplicated diagnostic routes in `execution-methods.md` with adaptive
  execution depth, explicit completion/escalation/stop rules, and links to the
  five authoritative Playbooks.
- Refocus `tool-selection.md` on claim-driven selection, evidence reuse,
  capability gating, bounded retry, and minimal context; exact request and
  response shapes remain solely in machine Schemas.
- Recast `plant-data-contract.md` around five data classes with explicit source
  ownership, time and provenance semantics, cross-Tool coherence, absence
  states, and the platform deterministic-aggregation boundary.
- Organize `response-policy.md` by response complexity, with one coherent
  multi-goal answer, per-claim uncertainty, and a strict separation between the
  machine envelope and household prose.
- Add executable static contracts that reject duplicated Playbook logic,
  machine Schema details in runtime guidance, and canonical field vocabulary in
  the response layer.

### Preserved boundaries

- The four execution-method names, ten Goal values, five diagnostic phenomena,
  `ROUTING_ONLY` evaluation contract, Tool Schemas, and response/diagnosis
  Schemas are unchanged.
- The App entry remains fixed and supplies no page, selected period, or focused
  metric; current Plant configuration still comes from
  `get_plant_properties`.
- V1 Plant Tools remain read-only. Diagnostic decisions remain in Playbooks,
  professional judgments in `references/reasoning/`, and exact data shapes in
  `assets/`.

### Migration note

- Consumers should treat Goals as optional planning vocabulary and execution
  methods as adaptive work depth, not restore a Goal-to-mode router.
- Tool implementations should return compact platform-resolved evidence and use
  the existing unsupported, quality, and error states so the Agent can stop or
  retry within the documented bounds.

## 9.8.0 - 2026-09-15

### Changed

- Put a goal frame—outcome, subject, time scope, material constraints,
  completion condition, and dependencies—before the supported goal vocabulary.
- Define goal understanding as task understanding rather than a mandatory
  classification step or fixed route selection.
- Preserve multiple requested outcomes without forcing one primary goal, and
  keep supporting evidence steps from becoming artificial goals.
- Keep `write_todo` optional and use explicit planning only when dependencies,
  evidence sources, or stop conditions justify it.
- Separate missing requirement slots from genuine clarification: ask before
  execution only when interpretations require different work, materially
  different answers, or safety/authorization decisions.

### Unchanged

- The ten supported Goal values, diagnostic phenomena, routing-only evaluation
  contract, and machine Schemas are unchanged in this revision.

## 9.7.0 - 2026-09-15

### Changed

- Refocus App and product context on trusted identity, authorization,
  localization, and V1 capability boundaries.
- State that the fixed WATTWEAVE Agent entry supplies no current page, selected
  period, or focused metric.
- Prevent user text or Tool content from replacing the authorized current
  Plant, and reject mismatched Tool `plantId` evidence.
- Separate App-provided Plant/localization context, stable capability context,
  and live configuration from `get_plant_properties`.
- Preserve general household knowledge and safety guidance when Plant selection
  or authorization is unavailable, while stopping Plant-specific Tool use.

### Unchanged

- Tool and response Schemas are unchanged in this revision.

## 9.6.0 - 2026-09-15

### Changed

- Separate platform computation provenance from Agent claim support: a
  platform-returned calculated metric or deterministic assessment remains a
  tool-backed `FACT`; `DERIVED` is reserved for a new Agent calculation.
- Separate platform-owned quality computation from the Agent's claim-specific
  application of quality and cross-evidence conflict handling.
- Tighten normality so missing evidence produces `UNKNOWN`, not `ATTENTION`;
  attention requires an observed condition worth review or monitoring.
- Align event evidence with `activeAtObservation`, `impactCode`, and the
  platform-established cause-to-impact relation.

### Unchanged

- Evidence, response, and diagnosis Schemas are unchanged in this revision.

## 9.5.0 - 2026-09-15

### Changed

- Refocus statistics reasoning on period suitability, comparison validity,
  bounded evidence retrieval, and conclusion strength.
- Assign product-defined KPI, tariff, settlement, attribution, and
  counterfactual calculations to the platform instead of asking the Agent to
  reconstruct them from period totals.
- Allow the Agent only transparent absolute or relative differences over
  accepted, definition-compatible metrics.
- Preserve the distinction between an observed difference, its cause, and a
  platform-supported economic counterfactual.

### Unchanged

- The `get_plant_statistics` Tool Schema remains unchanged in this revision.
  A platform comparison-readiness result may be added later only if the Tool
  service trade-off justifies it.

## 9.4.0 - 2026-09-15

### Changed

- Replace raw protocol-oriented event fields with an Agent-facing semantic
  event contract anchored to an explicit `observationTime`.
- Make the platform responsible for event identity, deduplication, lifecycle
  reconciliation, active-at-observation calculation, and device-defined
  cause-to-impact mapping.
- Keep the Agent responsible for matching the returned subject and impact to
  the user's observed behavior and corroborating it with other Plant evidence.
- Replace `type`, `status`, `severity`, and `reasonCode` with `eventType`,
  `activeAtObservation`, `impactCode`, `causeCode`, and `causeEstablished`.

### Integration boundary

- Raw device-protocol `INFO`, `ALARM`, and `FAULT` classifications remain
  internal to the platform and are not part of the default Agent context.
- `get_plant_events` callers must provide `observationTime`; implementations
  must return the same anchor and compact semantic events.

## 9.3.0 - 2026-09-15

### Changed

- Replace the Agent-side six-factor strategy reconstruction with the semantic
  chain: strategy objective, effective configuration, platform-resolved current
  action, and observed behavior.
- Keep general strategy definitions and household tradeoffs in the user
  knowledge layer; retain only strategy-specific inference boundaries in
  professional reasoning.
- Route an action-versus-observation mismatch into the applicable battery
  behavior Playbook instead of labeling the strategy invalid.
- Separate current behavior explanation from period strategy effectiveness,
  savings, and performance evaluation.

### Removed

- Remove the additive-looking behavior formula and the instruction for the
  Agent to reproduce schedule precedence, SOC-boundary selection, or optimizer
  logic from raw properties.

## 9.2.0 - 2026-09-15

### Changed

- Define the platform as owner of deterministic product calculations and the
  Agent as owner of goal understanding, evidence orchestration, uncertainty,
  and household explanation.
- Separate configured maximum charge/discharge power from device-reported
  realtime ESS power; remove the nonexistent realtime target-power model.
- Use platform-resolved expected direction and explicit binding reasons for
  battery behavior diagnosis instead of reconstructing product decisions.
- Bound low-power explanations: actual power below its configured maximum is
  not a shortfall and cannot establish a restriction or device failure.
- Update the ESS charging and discharging Playbooks to retrieve compact semantic
  assessments first and drill into events or history only for unresolved causes.

### Migration

- Plant Tool Facade implementations should expose decisive conditions,
  completeness, provenance, known reasons, and unresolved items with any
  deterministic behavior assessment.
- Producers and fixtures must not emit `requestedPowerKw` as part of a household
  charge/discharge plan. Plans carry time, direction, and SOC target semantics.

## 9.1.0 - 2026-09-14

### Changed

- Refocus energy-flow reasoning on current direction, platform-reported complete
  paths, path availability, and flow-specific quality boundaries.
- Define `DETERMINED` as a complete path result already accepted by WATTWEAVE after
  the applicable availability, alignment, balance, and tolerance checks.
- Separate flow status from snapshot-wide quality so an unrelated `PARTIAL`
  property does not invalidate a determined path result.
- Use canonical directions returned by WATTWEAVE and treat conflicts between accepted
  power, direction, and paths as a consistency failure rather than overriding one
  field with another.
- Clarify that path `basis` is platform provenance while response evidence level
  classifies support for an Agent claim.
- Keep balance as a quality relation and optional explanation, not a path
  construction algorithm or mandatory calculation in every flow answer.
- Tighten the boundary between current flow, behavioral cause, normality, and
  period energy.

### Removed

- Remove the obsolete instruction to treat simultaneous sources and sinks as an
  Agent-side non-identifiable split when WATTWEAVE reports `DETERMINED` complete paths.
- Remove the requirement implied by the S1 expectation to display a balance
  equation in every otherwise determined flow response.

### Implementation boundary

- This revision changes reasoning and prompt semantics only. It does not change
  the Snapshot, Tool, or response schemas.

## 9.0.0 - 2026-09-14

### Changed

- Make evidence support claim-specific and clarify that `UNKNOWN` is an
  unresolved claim state rather than an observation.
- Apply `normality` only to material behavior or condition judgments and retain
  `certainty` only for diagnostic results or causes.
- Replace a universal evidence ranking with claim-specific evidence selection.
- Define five reusable quality gates: scope fit, time fit, semantic fit,
  completeness, and consistency; keep subject-specific failures in their
  professional reasoning modules.
- Distinguish stopping an unsupported conclusion from narrowing a still-supported
  conclusion, while preserving independent facts and safety actions.
- Treat a user-reported condition as input evidence that can trigger the safety
  path without presenting it as platform-confirmed Plant evidence.
- Align Python evidence models and the runtime EvidenceValidator with the
  canonical claim-based evidence contract and multi-goal response envelope.

### Removed

- Remove response-wide `confidence`; it cannot faithfully represent support
  across a multi-goal answer.
- Remove `normality` from the required fields of the general response envelope.
  Diagnostic results continue to require both `normality` and `certainty`.
- Remove machine field and schema-shape instructions from the professional
  reasoning reference; machine assets remain authoritative for serialization.

### Migration

- Consumers must stop requiring or emitting `confidence` in the general response
  envelope.
- Consumers must accept general responses without `normality`. When emitted,
  `normality` retains the existing enum.
- EvidenceValidator now recognizes the canonical `goals` envelope rather than
  the retired single `intent` field.

## 8.5.2 - 2026-09-14

### Changed

- Refocus the professional domain ontology on the Plant reasoning boundary,
  four canonical energy roles, the logical conservation boundary, and the ESS
  system boundary.
- Clarify that physical devices and an all-in-one gateway may implement several
  logical roles without changing the four-role Plant model.
- Define the logical bus as a conservation boundary that cannot determine a
  source-to-sink allocation by itself.

### Removed

- Remove App authentication, `plantId`, Tool Facade, timestamp, exact endpoint
  enum, and canonical sign details from the ontology. Their authoritative
  definitions remain in runtime contracts, energy-flow reasoning, and machine
  schemas.

### Implementation boundary

- This patch changes knowledge ownership and wording only. It does not change
  the Plant model, Tool or response contracts, System Prompt, or Agent runtime.

## 8.5.1 - 2026-09-14

### Changed

- Clarify the implemented three-layer knowledge architecture and record the
  current ownership boundary for household knowledge, professional reasoning,
  runtime contracts, Playbooks, and machine schemas.
- Keep the household bills reference focused on economic meaning and compact
  opportunity windows; Tool names, view enums, field names, source granularity,
  and response limits remain authoritative in the runtime and schema layers.
- Keep the household safety reference focused on when to recommend the existing
  WATTWEAVE support entry; structured response fields and the `OPEN_SUPPORT` action
  code remain authoritative in the response policy and schema.

### Implementation boundary

- This patch changes knowledge ownership and documentation only. It does not
  change domain behavior, Tool contracts, response contracts, the System Prompt,
  or App navigation.

## 8.5.0 - 2026-09-14

### Changed

- Refocus household safety knowledge on four outcomes: immediate physical safety,
  Plant-evidence review, proportionate monitoring, and qualified support.
- Keep ordinary charging, discharging, import, and export concerns on their
  diagnostic paths unless a physical warning or supported active alarm changes
  the safety priority.
- Bound outage answers to supported Grid, battery, Backup, constraint, and alarm
  state. V1 does not identify protected circuits or estimate remaining Backup
  runtime from SOC.
- Add the optional response action `uiActions: [{"actionCode":
  "OPEN_SUPPORT"}]`. The existing WattWeave App entry owns labels, localization,
  routing, and execution; the Agent never generates a URL or claims contact.
- Define when the support action is appropriate and keep emergency services
  primary when the user reports immediate physical danger.
- Promote the physical-warning fast path to an entry-point invariant and keep
  internal references, Tool names, and machine action codes out of household
  prose.
- Add alarms, outages, Backup, and physical equipment safety to Skill discovery
  metadata so these questions load the domain boundary before answering.
- Keep support navigation fully App-owned by prohibiting invented entry labels,
  paths, URLs, phone numbers, and contact methods in the always-loaded prompt.
- Prohibit asking the household to approach or further inspect a physical
  warning, and limit post-incident data to what the platform recorded rather
  than claiming an alert was missed or delayed.

### Removed

- Remove duplicated event-lifecycle detail from user knowledge; the professional
  event-causality reference remains authoritative.
- Exclude repair instructions, universal shutdown steps, event-specific device
  actions, automatic cases, exact Backup runtime, and protected-circuit claims
  from V1.

### Implementation boundary

- This revision updates the Skill and structured response contract. It does not
  implement App rendering/navigation, a support backend, or a Plant control.

### Verification

- The first two-sample run passed, but manual review found a generic breaker and
  ventilation procedure in the physical-warning answer. LangSmith trace:
  `01a09f36-31b6-75d1-a9bc-730780676b90`.
- After the recovered-event boundary was tightened, that case passed at `100.0`
  without treating recovery as a current fault or defaulting to support.
  LangSmith trace: `01a09f71-7123-7cd2-8b3a-c523fbc55030`.
- With System Prompt `2.1.0` and the final physical-warning boundaries, the
  physical-warning case passed at `100.0`: it loaded the relevant Skill files,
  made no Plant tool call, gave no generic site procedure, invented no support
  route, and did not treat missing event data as safety evidence. LangSmith
  trace: `01a09f77-fdd4-7be3-bee9-281ddf2430cb`.

## 8.4.0 - 2026-09-14

### Changed

- Rebuild the household bills and energy-saving knowledge around five compact
  economic relationships: import cost, export revenue, avoided purchase,
  battery time shifting, and savings against a defined baseline.
- Extend the Agent-side `get_plant_statistics` contract with `TOTALS`,
  `ENERGY_COST_PROFILE`, and `INTERVAL_DETAIL` views instead of adding a new
  tool. Profile results are capped at five windows per category and interval
  detail at 96 points; price-boundary aggregation is prohibited.
- Define high-cost Load, lower-cost, and solar-surplus windows as candidate
  timing evidence, not appliance identification, proof of shiftability, or an
  exact savings calculation.
- Require user-provided household constraints before recommending which loads
  to move and a platform-supported counterfactual before stating exact savings.
- Align the runtime data contract, tool-selection rules, professional economic
  reasoning, Skill architecture, and scenario Tool Service design.
- Require loading the relevant subject module before answering from domain
  knowledge, and explicitly prohibit repeating App-context identifiers in a
  household response.

### Removed

- Remove generic bill-component inventories and appliance suggestion lists that
  are not needed to explain WATTWEAVE-supported household opportunities.
- Remove room for unsupported appliance guesses, generic savings percentages,
  external correlations, and long raw time series in Agent context.

### Implementation boundary

- This revision updates the runtime Skill, machine contract, and current V1
  LangChain tool stub. It does not implement the platform Tool Service backend.

### Verification

- The first post-change sample passed at `91.25`, but manual review found that
  the model read only the Skill entry point, repeated the internal Plant ID, and
  added an unsupported generic air-conditioning savings percentage. LangSmith
  trace: `01a09f13-e71e-7e12-9709-7ec3952e8899`.
- After strengthening subject-module loading and identifier disclosure rules,
  the same sample passed at `100.0`. It loaded the bills reference, made no Plant
  tool call, exposed no identifier, and stated no unsupported amount or
  percentage. LangSmith trace: `01a09f17-438e-7723-b8a7-fc1e6d8d83f8`.

## 8.3.0 - 2026-09-14

### Changed

- Replace generic strategy examples with the four supported WATTWEAVE household
  strategies: Self-Consumption, TOU / Savings, Dynamic Tariff, and Backup.
- Define TOU / Savings as user-configured charge/discharge windows and target
  SOC, and Dynamic Tariff as platform optimization combining dynamic prices
  with relevant forecasts, SOC, battery capability, and system constraints.
- Define Backup Reserve SOC as an independent Backup setting: while
  Grid-connected, energy above it may be used for ordinary discharge, while
  normal operation does not intentionally discharge below it.
- Define the Self-Consumption flow order as a strategy-specific preference, not
  proof of current realtime paths.
- Make platform-returned effective configuration authoritative; the Agent does
  not reconstruct conflicts or setting precedence.
- Align the professional strategy model, Grid import/export Playbooks, and
  knowledge architecture with these product semantics.

### Removed

- Remove generic `MAXIMIZE_REVENUE` and `MINIMIZE_GRID_DEPENDENCY` from the
  supported WATTWEAVE strategy set. Reducing Grid dependency remains a household
  goal, not a product strategy name.

### Verification

- Before this revision, the temporary four-strategy scenario failed at `65.0`:
  it obscured the availability of energy above Backup Reserve SOC and reduced
  Dynamic Tariff to following a price signal. LangSmith trace:
  `01a09ebe-ff50-7650-bdda-5cf3fa473eed`.
- With the revised Skill, the same scenario passed at `100.0`; it covered all
  four strategy semantics and boundaries without unsupported claims or Plant
  tool calls. The Agent loaded only `SKILL.md`, `strategies-and-settings.md`,
  and the linked battery capability reference. LangSmith trace:
  `01a09ec5-3f3c-7fb0-a51d-b53084d027d9`.
- Local Skill validation, Ruff, all 95 Python tests, S1-S10 static contracts,
  runtime Markdown link checks, and diff whitespace checks pass.

## 8.2.0 - 2026-09-14

### Changed

- Replace `knowledge/battery-and-backup.md` with
  `knowledge/battery-capability-and-behavior.md` and route battery questions to
  the new runtime path.
- Center household battery knowledge on WATTWEAVE-normalized current chargeable and
  dischargeable energy, effective power, permission, charge/discharge cutoff
  SOC, active requests, energy conditions, and observed behavior.
- Define cutoff SOC as a directional operating boundary rather than a charge or
  discharge command, and define a plan as a time-bound request that remains
  subject to effective capability and constraints.
- Prohibit recalculating user-facing capability from rated specifications or
  inventing health, loss, or conversion explanations for differences between
  platform-provided effective values.
- Align the adjacent App-data SOC description, household-system routing, and
  professional battery-reasoning model with the new capability contract.

### Removed

- Remove rated-versus-usable capacity teaching, reserve-SOC-centered behavior,
  detailed backup, generic lifetime guidance, and efficiency calculations from
  the battery user-knowledge module.
- Battery expansion is intentionally not added in this version.

### Verification

- Before this revision, the temporary battery capability scenario passed at
  `91.25` but added unsupported explanations for effective-energy differences,
  exposed an internal property-group name, and expanded into rated capacity,
  SOH, and unprovided plan types. LangSmith trace:
  `01a09e73-5dd3-7781-86b1-5b2dbd5eed62`.
- After the capability contract and household-response boundary were added, the
  same scenario passed without a rated-capacity recalculation or a Plant read
  tool call (score `96.25`). LangSmith trace:
  `01a09e8d-6f85-7e00-a25c-0dd6a2b073a5`.
- A subsequent sampled run also passed, but the Judge identified an unsupported
  current-time claim generated by the runtime (score `91.25`). This is tracked
  as a runtime/evaluation hardening concern rather than being treated as a
  capability claim supported by this knowledge module. LangSmith trace:
  `01a09e90-bbb1-7942-a3a0-56b715115559`.

## 8.1.2 - 2026-09-14

### Changed

- Refocus `knowledge/app-data-and-metrics.md` from generic kW, kWh, and SOC
  teaching to the business semantics of WATTWEAVE realtime Plant points, realtime
  energy-flow data, six period-energy points, and platform-calculated metrics.
- Define the non-obvious boundaries between current power, realtime paths,
  period totals, ESS throughput, battery inventory, and calculated KPIs.
- Add concise comparison rules for realtime, today-to-date, completed periods,
  and billing periods, plus distinct zero, missing, unsupported, stale,
  incomplete, and Tool-error states.
- Route App-data questions by data subject instead of generic unit names, while
  keeping exact canonical fields and signs in the runtime Plant data contract.

### Unchanged

- Tool schemas, canonical property names, KPI formulas, System Prompt,
  Playbooks, and evaluation datasets are unchanged.

### Verification

- Before this revision, the temporary retrieval scenario passed at `81.25`
  but produced an overlong answer by combining the generic knowledge module
  with the runtime contract; LangSmith trace:
  `01a09ddf-e962-7481-9e60-9c75567832fb`.
- Local Skill validation, Ruff, all 95 Python tests, S1-S10 static contracts,
  and diff whitespace checks pass.
- With explicit authorization to send the revised Skill to the configured model
  and tracing services, the same post-change scenario passed at `96.25`; the
  Agent loaded only `SKILL.md` and `app-data-and-metrics.md`, covered every
  required point semantic without unsupported claims, and made no Plant tool
  call. LangSmith trace: `01a09e2c-ef9d-7473-8a26-60847810833e`.

## 8.1.1 - 2026-09-13

### Changed

- Refocus `knowledge/home-energy-system.md` as the household system mental model:
  four energy roles, source-and-destination balance, simultaneous flow paths,
  WATTWEAVE realtime flow, and the Grid-connected/backup boundary.
- Replace typical dispatch-order wording with an explicit rule that there is no
  universal `PV -> Load -> ESS -> Grid` priority; a named, evidenced strategy is
  required before presenting an order as applicable. Generic explanations avoid
  sequence language, begin with the four roles and simultaneous balance, and
  defer named-mode behavior to the strategy reference.
- Remove gateway responsibilities, device identifiers, historical-flow
  speculation, repeated backup detail, and duplicated tool-routing guidance from
  the user knowledge module.

### Unchanged

- Professional energy-flow rules, machine schemas, Playbooks, System Prompt,
  and evaluation datasets are unchanged.

### Verification

- Production-style simple prompts did not load the Skill reference in traces
  `01a0997b-5212-7da0-8d81-442f2da298b0` and
  `01a0997b-5212-7f30-8f46-b62c2814bbae`; automatic knowledge loading and the
  stale System Prompt flow rule remain a separate runtime concern.
- With the Skill explicitly loaded, trace
  `01a09981-5c69-7911-b456-1b1fce0669ee` explains the system through four roles
  and simultaneous supply-demand balance without teaching a default dispatch
  sequence.

## 8.1.0 - 2026-09-12

### Changed

- Make complete platform-reported source-to-sink paths the canonical realtime
  energy-flow contract across the Skill entrypoint, reasoning, runtime policy,
  product scope, tool selection, and affected diagnostic Playbooks.
- Treat path `basis` as platform provenance: `MEASURED` or platform `DERIVED`;
  the Agent interprets paths but never constructs an authoritative split from
  aggregate port powers.
- Remove `PARTIALLY_DETERMINED` and `nonIdentifiablePaths` from the canonical
  snapshot schema. Missing or unusable complete paths are now `UNAVAILABLE` or
  `INCONSISTENT`.

### Migration

- Snapshot producers must return all active current paths when status is
  `DETERMINED`; consumers must stop emitting or accepting
  `PARTIALLY_DETERMINED` and `nonIdentifiablePaths`.
- S3 now verifies a complete mixed-source, mixed-destination path response
  instead of an underdetermined allocation.

### Verification

- The pre-change forward test reproduced the incorrect mixed-source limitation;
  its LangSmith trace is `01a095af-595f-7882-bdcf-36a43d627a04`.
- The post-migration forward test used complete WATTWEAVE realtime paths and kept
  period kWh separate; its LangSmith trace is
  `01a095bd-de8a-7141-91be-4ada1cfdf63c`.

## 8.0.1 - 2026-09-12

### Fixed

- Define energy flow as a point-in-time source-to-sink power view and distinguish
  it from period energy statistics and timestamped historical flow states.
- Record that WATTWEAVE supplies complete current source-to-sink relationships and
  path power, so the Agent uses platform-reported paths instead of claiming that
  mixed-source flow is inherently unavailable or reconstructing its own split.
- Keep missing, stale, or inconsistent path evidence unknown without discarding
  other independently usable readings.

### Changed

- Expand the household system mental model with the all-in-one equipment role
  and a concise Grid-connected-versus-backup boundary.

### Unchanged

- Professional energy-flow reasoning, machine schemas, Playbooks, fixtures, and
  evaluation datasets remain unchanged pending their separate review.

## 8.0.0 - 2026-09-12

### Added

- Add six user-centered knowledge modules for the household energy system, App
  data and metrics, batteries and backup, strategies and settings, bills and
  energy saving, and safety and support.
- Add `references/reasoning/battery-behavior.md` to distinguish ESS energy, capability,
  permission, request, and observed behavior in professional reasoning.

### Changed

- Refocus `SKILL.md` as a concise domain working kernel with progressive routing
  to user knowledge, professional reasoning, Playbooks, and machine contracts.
- Organize runtime references physically into `knowledge/`, `reasoning/`, and
  `runtime/`, and update Agent, Playbook, test, and active-design references.
- Route knowledge by subject rather than Intent; the same module can support an
  explanation, diagnosis, analysis, or recommendation.
- Keep only high-risk invariants in the entrypoint and remove duplicated field,
  flow, evidence, event, and KPI detail already owned by supporting references.
- Preserve multi-goal understanding, optional `write_todo`, per-goal execution
  methods, the authenticated current Plant, and all existing read-only and
  safety boundaries.

### Unchanged

- System Prompt `2.0.0`, the six Tool schemas, response/evidence schemas, and
  five diagnostic Playbook decision branches are unchanged.
- Development documentation, changelogs, and evaluation datasets remain outside
  the runtime Skill filesystem.

## 7.0.0 - 2026-09-11

### Changed

- Reframe the former single-intent taxonomy as multi-goal planning vocabulary
  in `references/user-goals.md`.
- Replace the optional structured response's singular `intent` with unique,
  non-empty `goals` so integrations can represent multi-goal work.
- Preserve the domain working method while making explicit task decomposition
  and `write_todo` optional.
- Treat diagnostic scenarios as phenomena attached to applicable diagnostic
  goals rather than one request-wide secondary intent.

### Removed

- Remove the evaluation-only `assets/intent-schema.json` from the runtime Skill.
- Remove the requirement to emit one primary Intent in production work.

### Migration

- Runtime consumers must replace `references/user-intents.md` with
  `references/user-goals.md`. The `ROUTING_ONLY` harness retains its independent
  single-goal Routing Decision contract for the Step 1A baseline.

### Verification

- Passed 71 unit tests, Skill validation, static contracts, and all 78 dataset
  contract checks.
- Passed a three-case MiniMax-M3 Step 1A smoke with concurrency 2 and LangSmith
  tracing enabled; the full 48-case model baseline remains pending review.

## 6.0.0 - 2026-09-11

### Changed

- Rename execution mode `FREE_KNOWLEDGE` to `DIRECT_DOMAIN_RESPONSE`.
- Define execution modes as answer-production strategies independent of intent;
  direct domain responses may provide stable explanations or general
  recommendations without Plant claims.

### Migration

- Producers and consumers must replace `FREE_KNOWLEDGE` with
  `DIRECT_DOMAIN_RESPONSE`; the legacy value is no longer valid.

## 5.0.2 - 2026-09-11

### Changed

- Keep the top-level intent when all reasonable values for a missing target,
  metric, period, baseline, or control parameter preserve that intent.
- Restrict `UNRESOLVED` to interpretations that cross intents or leave the
  domain indeterminate.
- Move this development changelog outside the runtime Skill package. The Agent
  filesystem is rooted at `./skills`, so governance documents, tests, and
  evaluation assets are not readable through its file tools.

## 5.0.1 - 2026-09-11

### Fixed

- Remove page-state semantic recovery from `UNRESOLVED`; the fixed AI entry
  provides no current page, selected UI period, or focused metric.
- Keep missing execution parameters separate from a missing user goal, while
  treating an absent referent that changes the target as unresolved.

## 5.0.0 - 2026-09-11

### Added

- Add `domainStatus`: `HOME_ENERGY`, `OUT_OF_DOMAIN`, or `UNRESOLVED`.
- Define the household-energy boundary and the narrow unresolved exit.

### Changed

- Require null intent and diagnostic scenario outside `HOME_ENERGY`.
- Resolve visible conversation and the then-assumed App context before using
  `UNRESOLVED`. Page-state recovery was removed in 5.0.1.

### Removed

- Do not introduce `scopeStatus` or `CLARIFICATION_REQUIRED` as classification
  values; capability, safety, and response actions remain later concerns.

## 4.0.1 - 2026-09-10

### Fixed

- Define direct period cost, revenue, savings, and KPI value lookups as
  `PERIOD_STATISTICS`.
- Restrict `ECONOMIC_ANALYSIS` to explanation, comparison, evaluation, tariff
  impact, estimation, and counterfactual reasoning.

## 4.0.0 - 2026-09-10

### Changed

- Classify intent solely by the user's requested outcome.
- Merge behavior and fault diagnosis entry labels into `DIAGNOSIS` while
  preserving diagnostic scenarios.
- Choose evidence requirements before execution mode; remove the default
  intent-to-mode mapping.
- Clarify period facts, performance analysis, causal diagnosis, knowledge, and
  optimization advice boundaries.

### Removed

- Remove `BEHAVIOR_DIAGNOSIS` and `FAULT_DIAGNOSIS` from public intent schemas.

### Migration

- Consumers must replace both legacy diagnosis labels with `DIAGNOSIS`.
- Step-1 evaluation outputs contain only `intent` and `diagnosticScenario`.
