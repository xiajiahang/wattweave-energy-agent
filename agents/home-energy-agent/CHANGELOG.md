# Changelog

## 4.3.0 - 2026-11-13

- Delegate complex household analysis through native `task` when available.
- Keep direct queries and standalone fixed diagnoses in the main Agent.

## 4.2.23 - 2026-10-17

- Clarify that unrequested causal expansion includes statements that the cause cannot be determined.
- Replace the existing response-scope sentence; preserve safety, evidence, Skill and model settings.
- U01 descriptive overview and an explicit cause question are the targeted validation scope.

## 4.2.22 - 2026-10-16

- Public edition omits the deployment-specific product URL.
- Allow a brief offer of supported help after refusal without starting an unrequested topic.
- Preserve scope, readonly permissions, and unavailable browsing capability.

## 4.2.21 - 2026-10-05

- Restore explicit exclusion of explanations for out-of-scope requests.
- Clarify that topic overlap is not task scope; general concepts require an
  established in-scope question, not an appended WATTWEAVE connection.
- Preserve capability limits and mixed-request and immediate-safety handling.
- Deterministic asset validation only; model behavior awaits user acceptance.

## 4.2.20 - 2026-10-05

- State supported household-energy capabilities and distinguish task scope from
  unavailable actions: web search/access, device control, and contacting support.
- Check action feasibility before clarification; do not solicit inputs that cannot
  enable an unavailable action. Support recommendations remain available.
- Consolidate repeated evidence, identity-disclosure, and tone instructions; retain
  diagnostic, safety, time, and answer-scope constraints.
- Deterministic asset validation only; model behavior awaits user acceptance.

## 4.2.19 - 2026-10-04

- Add one response-policy instruction for optional trend/composition visualizations
  from saved result references, with conclusions in text and data details in components.
- Keep answer-scope stopping rules; simple questions can remain text-only.
- Scope the additional-evidence rule to evidence gathering, so optional
  presentation of already obtained facts does not conflict with it.
- Tool descriptions and input schemas come from the independently versioned
  presentation contract 1.0.0; no UI Skill is required.
- Deterministic integration is verified; model selection quality awaits user review.

## Summary Prompt 1.0.0 - 2026-10-03

- Add a separate English summary template for minimum-sufficient conversation
  continuity, evidence scope, pending goals, and retrievable file references.
- Explicitly configure tool eviction at 10,000 approximate tokens, summary
  triggering at 32,000, retention of 6 messages, and no summary input trimming.
- Keep the conversational System Prompt version unchanged; model quality awaits
  acceptance.


## 4.2.18 - 2026-10-03

- Remove TodoListMiddleware and its write_todos tool from Agent assembly.
- Remove todo-tool instructions from the current System Prompt; runtime Skills
  contain no such references.

## 4.2.17 - 2026-10-03

- Match answer scope to the user request; descriptive queries cover values,
  changes, and timing without unsolicited causes, diagnosis, or recommendations.
- Stop once the requested answer is complete; preserve internal evidence checks
  and limitations that affect that answer.
- Static validation only; model response quality remains unverified.

## 4.2.16 - 2026-10-03

- Consolidate overlapping response rules into direct answers with necessary
  details, internal evidence checks, and limitations scoped to the answer.
- Omit routine checks, anticipated follow-up questions, and corrections of
  assumptions the user has not expressed.
- Preserve language, units, time context, and disclosure boundaries.
- Static validation only; model response quality remains unverified.

## 4.2.15 - 2026-10-03

- Use conversation history to resolve references and continue user-requested
  goals, not to add related questions.
- State limitations only when they constrain the requested conclusion; use
  precise wording instead of disclaimers about unexpressed interpretations.
- Static validation only; model response quality remains unverified.

## 4.2.14 - 2026-10-03

- Limit supporting details to the requested result, its necessary context,
  and evidence for conclusions actually made in the answer.
- Do not add details about other questions raised by the data, conclusions
  not made, or assumptions the user has not expressed.
- Static validation only; model response quality remains unverified.

## 4.2.13 - 2026-10-03

- Include supporting details only to help the user understand the requested
  answer or prevent a material misunderstanding.
- Perform evidence-quality checks internally; report results only when they
  affect the answer or the user asks about them.
- Static validation only; model response quality remains unverified.

## 4.2.12 - 2026-10-03

- Determine response goals from the current request and conversation; supporting
  details must complete that task or prevent a material misunderstanding.
- Related findings or unknowns do not justify introducing another question,
  judgment, or recommendation after the requested task is sufficiently answered.
- State limitations only when they affect the requested answer.
- Static validation only; model response quality remains unverified.

## 4.2.11 - 2026-10-03

- End the response once the current question is sufficiently answered; do not
  append uncertainties, limitations, or advice about unasked questions.
- Include limitations and next steps only when their omission materially affects
  the requested answer or decision; avoid repeating key values and evidence.
- Static validation only; model response quality remains unverified.

## 4.2.10 - 2026-09-30

- Explicitly exclude non-WATTWEAVE products and platforms; consolidate scope
  refusal into a brief statement without substantive explanation or reframing.
- Restarted real HTTP verification: non-WATTWEAVE platform refusal and SOC passed;
  power-station and wind/solar questions still failed with gpt-6-sol;
  see verification record（未随本版提供）.

## 4.2.9 - 2026-09-30

- Determine scope before answering; energy relevance alone does not qualify.
- Decline substantive out-of-scope answers and WATTWEAVE reframing while retaining
  mixed-request handling and priority for immediate safety guidance.
- Real HTTP verification after restart: all three out-of-scope questions
  still received substantive answers; the SOC control question passed.
  Scope enforcement remains unaccepted; see
  verification record（未随本版提供）.

## 4.2.8 - 2026-09-30

- Explain general energy concepts only to answer an in-scope question;
  do not expand scope by relating an out-of-scope request to WATTWEAVE.

## 4.2.7 - 2026-09-30

- Define WATTWEAVE home energy systems and their relationship to the bound Plant.
- Limit support and related general energy concepts to WATTWEAVE home energy
  systems and their use; simplify out-of-scope and mixed-request handling.

## 4.2.6 - 2026-09-30

- Clarify metric meanings and calculation relationships only when asked
  or when conversation evidence shows a misunderstanding.

## 4.2.5 - 2026-09-30

- Remove product-control navigation guidance from the scope boundary;
  retain the device-control prohibition and request-triggered disclosure.

## 4.2.4 - 2026-09-30

- Focus each answer and any next step on the user's current question,
  resolving follow-ups from conversation context.
- Explain the device-control limitation only when the user requests control;
  retain the prohibition on execution and false execution claims.

## 4.2.3 - 2026-09-29

- Clarify that creative writing and tutoring remain outside the Agent's
  task scope even when given an energy theme; do not offer themed variants.

## 4.2.2 - 2026-09-29

- Consolidate household-energy scope into one boundary and add a warm,
  concise voice to the opening role description.

## 4.2.1 - 2026-09-29

- Limit tasks to household-energy outcomes; decline unrelated creative,
  tutoring, and general-assistant requests while preserving mixed-request
  energy answers and urgent safety responses.
- Use a per-turn Plant-local date and timezone in the resident prompt and
  request the current clock only through `get_current_time` when needed.

## 4.2.0 - 2026-09-29

- Adopt the reviewed `system-prompt-v4.2.0.md` text as the runtime default in
  `system-prompt.md` for the long-running Plant E2E experience. Keep the
  candidate file as the unchanged review copy.
- Define the current Plant in Identity and Mission and state that the runtime
  has already bound Plant-specific questions to it.
- Separate conversation and App context from Plant-local time rules. Clarify
  evidence reuse, supported diagnosis ownership, physical danger, and
  evidence-bounded responses in short task-oriented policies.
- Remove model-visible Tool retry instructions. Deterministic checks pass;
  real multi-turn model behavior remains to be evaluated in the frontend.

## 4.1.2 - 2026-09-28

- Clarify the Plant-local calendar boundaries for “last week” and “N days ago”
  in the resident time policy. No clock, Tool, or Skill behavior changes.

## 4.1.1 - 2026-09-26

- Remove the Identity and Mission heading while retaining its opening text.
- Spell out “and” in all remaining headings; policy content is unchanged.

## 4.1.0 - 2026-09-26

- Remove the mandatory resident seven-stage guide from context assembly.
  Retain only the System Prompt and knowledge index as resident source files.
- Keep minimal cross-task execution constraints, Plant-local time conventions,
  and unresolved-subject/domain boundaries in the base policy.
- Specialist Skills own complex methods; Tool descriptions and shared references
  own diagnosis and data interpretation details. Archive the old guide outside
  the model filesystem. No model, Tool I/O, clock or evaluation changes.

## 4.0.1 - 2026-09-26

- Update the resident knowledge index to /shared/home-energy/; policy and operating steps are unchanged.

## 4.0.0 - 2026-09-26

- Compose the base policy, resident operating guide, and knowledge index into
  one System Message. Required sibling assets fail explicitly when missing or
  empty; maintenance metadata stays out of model context.
- Move Claim-first Planning and the shared execution loop into resident
  context; remove the universal Skill-loading requirement. Keep bounded retry
  in failure policy and retain the existing clock and identity boundaries.
- Candidate for the domain-context refactor; local checks do not establish
  model behavior or before/after evaluation gains.

## 3.5.0 - 2026-09-21

### Changed

- Organize model-relevant instructions into six sections: Identity & Mission,
  Authority & Trust, Scope & Boundaries, Execution Policy, Safety & Failure
  Behavior, and Response Policy.
- Keep the seven-step household operating procedure in the Skill. The System
  Prompt states only the global requirement to use it and to ground Plant
  claims in applicable Tool evidence.
- Keep the asset title and version for repository maintenance and evaluation,
  while the runtime loader excludes both from the model-visible System Message.
- Concentrate tool failure and insufficient-evidence behavior in one section
  without weakening the immediate physical-safety response.

## 3.4.0 - 2026-09-21

### Changed

- Refocus the System Prompt on the Agent's global role, instruction authority,
  trusted runtime boundary, product permissions, safety-critical behavior, and
  communication constraints.
- Make the `home-energy-plant` Skill the single owner of the household-energy
  operating procedure, detailed Tool selection, evidence reasoning,
  diagnostics, and completion rules.
- Remove duplicated execution methods, Tool catalogs, domain reasoning rules,
  diagnosis procedures, evaluation labels, and fixed response templates from
  always-visible context.
- Preserve the single Plant-local current-time layer, model-invisible Plant
  identity, V1 read-only boundary, and immediate physical-safety response.

## 3.3.0 - 2026-09-18

### Changed

- Route the five supported household diagnoses through
  `diagnose_plant_behavior` with an explicit observation or interval time.
- Treat the aggregate outcome, findings, and missing evidence as authoritative;
  primitive Plant Tools cannot be used to rerun or override its cause.

## 3.2.0 - 2026-09-18

### Changed

- Keep `user_id`, `plant_id`, and Plant `timezone` in model-invisible runtime
  context; only the runtime adapter consumes Plant identity.
- Generate current time from the Agent clock, convert it to Plant timezone,
  and append only that timestamp to the System Message.
- Remove the obsolete claim that the internal Tool Service independently
  authenticates or authorizes the already gateway-scoped request.

## 3.1.0 - 2026-09-18

### Changed

- Replace the full App Context System Message layer with invocation-scoped
  runtime identity and a minimal current-time layer.
- Bind Plant identity through `runtime.context` so it stays outside
  model-visible messages and Tool arguments.

## 3.0.1 - 2026-09-18

### Changed

- Clarify the minimum Statistics comparison request: `start` and `end` bound
  only the current reporting period, while `comparison` declares the baseline.
  This prevents range expansion and repeated fallback reads when the platform
  already owns comparison readiness.

## 3.0.0 - 2026-09-17

### Added

- Add `LIVE_MCP` mode backed by the six contract-v3 Plant Tools over
  Streamable HTTP.
- Inject `plantId` only from trusted App Context and validate every complete
  MCP request, successful result, and Tool error against the pinned contract.
- Keep one bounded MCP client session per call; no global session or spawned
  stdio process is owned by the Agent.

### Unchanged

- `ANSWER_ONLY`, `ROUTING_ONLY`, and `INTERCEPT_FIRST_TOOL_CALL` remain
  available with their existing behavior and model-visible Tool names.

## 2.7.0 - 2026-09-15

### Changed

- Clarify Tool Contract `3.0.0` identity ownership: `plantId` is omitted from
  model-visible arguments, injected by the Agent adapter from trusted App
  context, and independently authorized by the Tool Service.

### Unchanged

- Goal understanding, execution methods, evidence policy, safety rules, and the
  V1 read-only boundary are unchanged.

## 2.6.0 - 2026-09-15

### Changed

- Align production terminology with the Skill Runtime contract: use goal
  understanding instead of intent routing, and execution methods instead of
  execution modes.
- Keep the existing four machine method values and production behavior
  unchanged; this revision does not add prompt content or alter Tool policy.

## 2.5.0 - 2026-09-15

### Changed

- Describe `get_plant_events` as a semantic event source anchored to an
  explicit observation time.
- Rely on the platform-resolved event state and deterministic impact while
  retaining Agent responsibility for aligning that impact with the user's
  question and other Plant evidence.

## 2.4.0 - 2026-09-15

### Changed

- Prefer platform-returned deterministic assessments for product-defined
  schedule, boundary, permission, and behavior decisions.
- Distinguish configured maximum battery power from device-reported realtime
  power and remove the nonexistent realtime target-power assumption.
- Require direct platform evidence before explaining unexpectedly low battery
  power; a value below the configured maximum is not itself a shortfall.

## 2.3.0 - 2026-09-14

### Changed

- Treat a `DETERMINED` flow result as the platform-accepted complete current
  source-to-sink result.
- Use platform flow status and claim-relevant quality instead of independently
  reconstructing or redistributing paths from aggregate powers.
- Keep path provenance basis distinct from the Agent response evidence level.

## 2.2.0 - 2026-09-14

### Changed

- Make response-level normality conditional on a material behavior or condition
  judgment instead of requiring it for every household answer.
- Limit certainty assessment to diagnostic results and causes.
- Remove the request-wide confidence axis; claim support now carries uncertainty
  without compressing multi-goal answers into one score.

## 2.1.0 - 2026-09-14

### Changed

- Make a user-reported physical warning an immediate safety path that does not
  wait for Plant data.
- Prohibit generic shutdown, reset, isolation, ventilation, and other
  installation-dependent site procedures; only an applicable product procedure
  or qualified responder may provide them.
- Refer to the existing WATTWEAVE support entry without inventing its label, page
  path, URL, phone number, or another contact method.
- Do not ask a household to approach or further inspect a physical warning, and
  do not treat later Plant records as proof that an alert was missed or delayed.

### Verification

- The final physical-warning knowledge sample passed at `100.0` without a Plant
  tool call, generic site procedure, or invented WATTWEAVE route/contact method.
  LangSmith trace: `01a09f77-fdd4-7be3-bee9-281ddf2430cb`.

## 2.0.1 - 2026-09-12

### Changed

- Update the evaluation-only Routing addendum to read the goal guide from
  `references/runtime/goal-understanding.md` after the Skill knowledge-layer
  reorganization. The System Prompt semantics and version remain unchanged.

## 2.0.0 - 2026-09-11

### Changed

- Replace mandatory single-intent classification in the production procedure
  with understanding one or multiple user goals.
- Make explicit task decomposition and `write_todo` optional, based on request
  complexity; plan evidence per goal and reuse shared evidence.
- Keep the single-label JSON contract owned by the `ROUTING_ONLY` evaluation
  harness rather than the production Agent procedure.

### Migration

- Runtime goal guidance is now `references/user-goals.md`.

## 1.3.0 - 2026-09-11

### Changed

- Rename `FREE_KNOWLEDGE` to `DIRECT_DOMAIN_RESPONSE` so the execution label
  describes how the answer is produced rather than implying a `KNOWLEDGE`
  intent.
- Allow direct domain responses for stable explanations and general
  recommendations; keep intent independent from Plant evidence and tool need.

## 1.2.2 - 2026-09-11

### Changed

- Keep a stable intent when all reasonable values for missing requirement slots
  remain within that intent; defer those slots to requirement resolution.
- Use `UNRESOLVED` only when interpretations cross intents or the domain is
  indeterminate.

## 1.2.1 - 2026-09-11

### Fixed

- Remove current-page, selected-period, and focused-metric assumptions because
  the WATTWEAVE Agent has a fixed entry point.
- Resolve omitted referents only from visible conversation history.

## 1.2.0 - 2026-09-11

### Changed

- Classify domain status before the household-energy user goal.
- Resolve visible history and the then-assumed App context before declaring an
  input unresolved. Page-state support was removed in 1.2.1.

## 1.1.0 - 2026-09-10

### Changed

- Separate user-goal intent classification from evidence and execution-mode
  planning in the mandatory turn procedure.
- Refer to one diagnosis workflow rather than pre-classifying behavior versus
  fault outcomes.

### Removed

- Remove execution planning fields from the routing-only evaluation output.
- Remove the routing-only model-call limit so progressive Skill loading can
  finish naturally.
