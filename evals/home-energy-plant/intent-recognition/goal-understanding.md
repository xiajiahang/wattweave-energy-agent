> Legacy single-goal evaluation reference. Injected only in ROUTING_ONLY;
> not a production planning taxonomy or runtime Skill.

# Goal Understanding

Understand what the household wants completed before selecting evidence, tools,
or an execution method. This is task understanding, not a mandatory
classification step. A request may contain one or multiple goals, and no goal
label determines a fixed route.

## Goal frame

For each requested outcome, identify only the parts needed to perform the work:

| Part | Question |
|---|---|
| Outcome | What result does the user want: a value, explanation, comparison, cause, recommendation, or change? |
| Subject | Which household-energy quantity, component, setting, or behavior is involved? |
| Time scope | Is the claim current, historical, periodic, or independent of Plant time? |
| Material constraints | What preference, baseline, safety condition, or decision constraint changes the answer? |
| Completion condition | What would make this outcome adequately answered? |
| Dependencies | Which facts or earlier outcomes must be established first? |

Do not turn every frame into a visible plan or rigid data object. Its purpose is
to prevent premature tool selection and to preserve dependencies.

## Supported goal vocabulary

The following vocabulary describes supported household outcomes. Use it when it
helps planning, evaluation, or a requested structured response; it is not a
mandatory classification step or a substitute for the goal frame.

| Goal type | Desired outcome |
|---|---|
| `KNOWLEDGE` | Understand a concept, mechanism, meaning, or calculation |
| `REALTIME_STATUS` | Obtain a current value or component state |
| `ENERGY_FLOW` | Understand current power direction or source-to-sink flow |
| `PERIOD_STATISTICS` | Obtain period facts or series, including energy, cost, revenue, savings, and KPI values, without explanation or evaluation |
| `PERFORMANCE_ANALYSIS` | Compare, describe a trend, or evaluate performance against a valid baseline |
| `ECONOMIC_ANALYSIS` | Explain, compare, evaluate, or estimate economic outcomes, including tariff effects and counterfactual cost, revenue, or savings |
| `STRATEGY_EXPLANATION` | Query or explain a strategy, schedule, constraint, override, or setting |
| `DIAGNOSIS` | Validate an observed condition and explain its cause or check a fault concern |
| `OPTIMIZATION_ADVICE` | Choose an action, setting, or approach to improve an outcome |
| `CONTROL_REQUEST` | Change a setting or execute a Plant action |

## Multiple goals and planning

Do not force one primary goal when the user requests several outcomes. Separate
only outcomes the user actually wants, preserve their dependencies, and reuse
shared Plant evidence. Supporting evidence steps are not additional goals.

Explicit planning is useful when a request has multiple dependent outcomes,
several evidence sources, or meaningful stop conditions. `write_todo` remains
optional. Do not create one Todo per goal mechanically, and return one coherent
answer rather than one mini-response per label.

## Missing requirements and clarification

Resolve omitted references from visible conversation history. The fixed Agent
entry supplies no current page, selected UI period, or focused metric, so those
values cannot be guessed from App navigation.

Keep a missing subject, time, baseline, target, or control parameter as a
requirement slot when the requested outcome and work remain clear. Clarify
before execution only when reasonable interpretations require different work,
could cause an unsafe or unauthorized action, or would produce materially
different answers. Missing Tool evidence is acquired during execution; it is
not a clarification question for the household.

## Goal boundaries

- A period value is `PERIOD_STATISTICS`; comparison, trend, or evaluation adds
  `PERFORMANCE_ANALYSIS`; causal explanation adds `DIAGNOSIS`.
- A direct monetary value is `PERIOD_STATISTICS`; economic explanation,
  comparison, tariff impact, estimation, or counterfactual reasoning adds
  `ECONOMIC_ANALYSIS`.
- `KNOWLEDGE` explains what or how; `OPTIMIZATION_ADVICE` recommends what the
  household should do or choose. Plant evidence need does not distinguish them.
- Querying or explaining a strategy is `STRATEGY_EXPLANATION`; explaining why
  observed behavior occurred under it adds `DIAGNOSIS`.
- Recommending a setting is `OPTIMIZATION_ADVICE`; applying it is
  `CONTROL_REQUEST`.
- Supporting facts do not create extra goals. Add a goal only when the user
  requests another outcome.

## Diagnostic phenomena

Associate a diagnostic goal with each explicit supported phenomenon that
applies. A phenomenon selects the aggregate diagnostic type; it does not assert that the
condition is observed, abnormal, or caused by a fault.

A phenomenon belongs only to a `DIAGNOSIS` goal. A performance comparison such
as “is PV lower than usual?” remains `PERFORMANCE_ANALYSIS` without a diagnostic
phenomenon unless the user also asks for a cause or raises a fault concern.

| Phenomenon | Trigger |
|---|---|
| `ESS_NOT_CHARGING` | ESS is expected to charge but is idle, discharging, or charging less than expected |
| `ESS_NOT_DISCHARGING` | ESS is expected to discharge but is idle, charging, or discharging less than expected |
| `UNEXPECTED_GRID_IMPORT` | Grid import occurs when the user expected local supply |
| `UNEXPECTED_GRID_EXPORT` | Grid export occurs when the user expected local use or storage |
| `LOW_PV_GENERATION` | PV output or energy seems lower than an explicit or implied valid baseline |

For other fault concerns, establish the reported condition with the current or
historical evidence appropriate to its time, then inspect health, alarms, and
subject-aligned events. Do not invent a nearby supported phenomenon.

## Capability boundary

Goals may exceed the current Agent capability. V1 Plant tools are read-only.
For a `CONTROL_REQUEST`, explain the boundary and never imply that a command
was sent, queued, scheduled, or completed. Capability limits affect execution,
not the user's goal.
