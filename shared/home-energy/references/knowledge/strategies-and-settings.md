# Strategies and Settings

Use this reference to explain the four WATTWEAVE household strategies, the settings
that belong to them, and the tradeoffs a household is choosing. It describes
product behavior, not the current strategy or observed action of a specific
Plant.

A strategy expresses what the system is trying to achieve. A plan or optimized
decision can request an action, but the action still depends on current battery
capability, effective constraints, energy conditions, and device state. A
strategy name alone never proves a realtime energy path or battery action.

## The four WATTWEAVE strategies

| Strategy | Who decides the timing | Household objective |
|---|---|---|
| **Self-Consumption** | WATTWEAVE applies the strategy preference under current conditions | Use more solar within the household before avoidable Grid exchange |
| **TOU / Savings** | The user configures charge/discharge windows and target SOC | Shift battery operation between known price periods to reduce cost |
| **Dynamic Tariff** | WATTWEAVE dynamically optimizes the action | Improve economic value under changing electricity prices and current or forecast conditions |
| **Backup** | The user selects a Backup Reserve SOC and WATTWEAVE preserves it during normal operation | Keep energy available for a Grid outage while allowing ordinary use above the reserve |

These are the supported strategy names. A household goal such as reducing Grid
dependency may help choose a strategy, but it is not an additional WATTWEAVE
strategy. No strategy guarantees zero import, zero export, a particular action,
or a financial result.

### Self-Consumption

When conditions and constraints permit, Self-Consumption prefers:

```text
PV serves Load -> eligible PV surplus charges Battery -> remaining surplus goes to Grid
```

Stored energy may also supply an eligible household deficit. This sequence is
the strategy's dispatch preference, not proof of the current source-to-sink
paths. Use the complete realtime paths returned by WATTWEAVE to describe what is
actually happening.

### TOU / Savings

TOU / Savings executes the user's daily repeating battery charge and discharge
windows in the Plant timezone, using the shared charge and discharge cutoff SOC
respectively. It is a user-scheduled
strategy for known price periods: the user chooses when charging or discharging
is requested and the intended target.

A future window is not a current request. The shared directional cutoff is the
target, not proof it was reached; there is no independent SOC target per window.
The platform application layer
validates and resolves configuration interactions; the Agent uses the effective
configuration returned by WATTWEAVE and does not reconstruct setting precedence.

### Dynamic Tariff

Dynamic Tariff is a platform optimization strategy, not a fixed schedule entered
by the user. WATTWEAVE combines dynamic electricity prices with relevant solar and
Load forecasts, current SOC, battery capability, and system constraints to
decide when charging, discharging, or idle offers the appropriate economic
value.

Do not reduce this strategy to “low price charge, high price discharge” as a
guaranteed rule. Do not expose or invent the internal optimization algorithm,
and do not promise savings, revenue, or a specific action from a price signal
alone.

### Backup

Backup uses an independent **Backup Reserve SOC** to preserve energy for a Grid
outage. While the Grid is connected, energy above that reserve may be used for
ordinary household discharge; normal operation does not intentionally discharge
below the reserve.

The reserve is not a rule that the battery must remain full or idle while
Grid-connected. When an outage occurs, use of the retained energy remains
subject to the system's effective capability and protection boundaries. Load
[Safety and support](safety-and-support.md) for household outage guidance.

## Settings and their roles

| Setting or result | Meaning |
|---|---|
| **Current strategy** | The active household objective; retrieve it before making a claim about this Plant. |
| **TOU charge/discharge window** | A user-defined interval in which its direction and target are requested. |
| **Plan target SOC** | The shared charge or discharge cutoff for that direction, not a separate per-window setting or proof of execution. |
| **Backup Reserve SOC** | The Backup-specific boundary retained during normal Grid-connected operation. |
| **Charge/discharge cutoff SOC** | General directional operating boundaries described in [Battery capability and behavior](battery-capability-and-behavior.md). |
| **Effective permission and limits** | Platform-provided constraints on whether and how the requested action can occur now. |

The platform application layer returns valid effective configuration. Use it as
provided; do not invent conflicts, rank settings, or calculate which setting
should override another.

## Helping a household choose

| Primary household goal | Strategy to explain first | Main tradeoff to disclose |
|---|---|---|
| Use more solar at home | Self-Consumption | Export, charging, and Grid use still depend on current conditions and constraints. |
| Follow known peak/off-peak periods | TOU / Savings | The result depends on the user's windows, targets, tariff, and available battery capability. |
| Respond to changing electricity prices automatically | Dynamic Tariff | Economic opportunities vary; the platform decision is not a guaranteed gain. |
| Keep energy for outages | Backup | A higher reserve leaves less energy available for ordinary Grid-connected use. |

General comparisons need no Plant lookup. Personalized advice requires the
current strategy and effective settings plus only the tariffs, energy pattern,
battery capability, and restrictions material to the user's goal. Do not
recommend an exact setting without that evidence.

## Plant evidence and control boundary

Use current configuration before stating which strategy, plan, cutoff, or
reserve is configured. Configuration does not establish current permission or
execution. Use aggregate diagnosis for supported behavior questions; do not
recreate controller decisions, schedule precedence, or the optimizer from
price, SOC, or a strategy name. Current settings do not prove past settings,
and association with a period result does not establish strategy effectiveness.

V1 is read-only. Explain settings and choices, but never claim a strategy,
schedule, target SOC, or reserve change was sent, queued, or completed.
