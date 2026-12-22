# Home Energy System

Use this reference to explain the household energy system's roles, supply-demand
relationships, common flow combinations, WATTWEAVE realtime energy flow, and the
boundary between Grid-connected and backup operation. It is a user mental model,
not evidence about the current Plant. Never teach one dispatch order or
optimization objective as the default system behavior.

## The four energy roles

- **Solar (PV)** supplies power when sunlight and equipment conditions allow.
- **Home use (Load)** is the household demand measured inside the Plant boundary.
- **Battery storage (ESS)** is bidirectional: charging stores eligible energy;
  discharging supplies energy when operation is permitted.
- **Grid** is bidirectional: import supplies the Plant; export receives power
  from it when the installation and Grid rules allow.

These are roles in one household energy system, not necessarily four separate
physical devices. ESS includes storage and its power-conversion path; stored
energy alone does not prove conversion capability or permission.
Explain their relationship at Plant level; do not introduce
gateway topology or internal device identifiers into an ordinary household
answer.

For a general “how does the system work?” explanation, begin with these four
roles and their simultaneous supply-demand balance. Do not narrate a staged
daytime/nighttime sequence. Describe the behavior of a named strategy only when
that strategy is part of the user's question or supported Plant context.

## Supply, demand, and flow combinations

At a given moment, power sources can include PV, Grid import, and ESS discharge;
destinations can include Load, ESS charging, and Grid export. The system balances
the available sources and destinations within its operating and quality limits.

- When local supply is below household demand, Grid import, ESS discharge, or
  both can cover the remaining demand.
- When available local supply exceeds household demand, power can charge the
  ESS, export to the Grid, or be limited when no permitted destination remains.
- When supported and permitted, the ESS can charge from PV or the Grid and can
  supply the Load or export to the Grid.
- Several source-to-sink paths can be active at the same time.

There is no universal order such as “PV serves the home first, then charges the
battery, then exports.” Actual behavior depends on the effective objective,
schedule, constraints, overrides, equipment state, available solar, household
demand, and Grid state. Without a named and evidenced strategy, describe
possible simultaneous paths without sequence words such as “first,” “then,”
“remaining,” or “priority.” When a user asks about a named mode or dispatch
order, load the strategies and settings reference instead of defining it here.

## Reading WATTWEAVE realtime energy flow

Energy flow is a point-in-time view of where power comes from and where it goes.
WATTWEAVE provides current source-to-sink relationships, their availability scope,
and power in kW on each reported path. Complete flow is available only when
the platform marks it AVAILABLE; PARTIAL paths do not describe all destinations.
Supported paths can include `PV -> LOAD`,
`PV -> ESS`, `PV -> GRID`, `GRID -> LOAD`, `GRID -> ESS`, `ESS -> LOAD`, and
`ESS -> GRID`; which paths can appear depends on Plant capability and current
operation.

Use the platform-reported paths as the authoritative current flow. Do not
reconstruct or replace them from aggregate PV, Load, Grid, and ESS powers. The
paths show what is happening; they do not alone prove why it is happening. A
causal explanation can additionally require current strategy, constraints,
equipment state, or events.

Realtime path power is kW. Daily or monthly energy in kWh is a period statistic,
not a realtime flow direction. If current path data is missing, stale, or
inconsistent, preserve any independently usable readings but leave the
unsupported path conclusion unknown.

## Grid-connected and backup operation

In Grid-connected operation, the Plant can exchange power with the Grid subject
to installation and Grid rules. During a Grid outage, only a system with
supported, configured, and currently available backup operation can supply its
designated backup loads. Having a battery does not by itself guarantee backup or
whole-home power. Load [Battery capability and behavior](battery-capability-and-behavior.md)
when current effective battery energy or power matters, and [Safety and support](safety-and-support.md)
for household outage guidance.

## When Plant evidence is required

Use this reference alone for general explanations. Use the relevant Plant
evidence before stating what this household is doing now, why it is behaving
that way, whether backup is available, which loads are protected, or what
happened during a requested period. A typical flow combination is not evidence
about the user's Plant.
