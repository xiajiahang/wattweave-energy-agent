# Battery Capability and Behavior

Use this reference to explain how WATTWEAVE battery state, user SOC boundaries,
configured power ceilings, active actions, and energy conditions combine to
produce charging, discharging, limited-power, stopped, or idle behavior. It is
a household relationship model, not evidence about the current Plant and not a
diagnostic procedure.

WATTWEAVE provides user-facing effective energy, power, permission, and restriction
data. Use those platform results as authoritative for the household answer. Do
not replace them with calculations from rated specifications or raw device
properties. Do not use SOC and current effective energy to derive, demonstrate,
or reverse-calculate a capacity—even as an illustration. Do not claim which
internal factors produced an effective value unless the platform supplies that
explanation.

## Read the battery as related facts

| Dimension | What it answers |
|---|---|
| **Current state** | What are the current SOC, charge/discharge direction, actual power, and operating state? |
| **SOC boundaries** | Do the user's charge cutoff and discharge cutoff permit continued operation in that direction? |
| **Effective energy capability** | How much energy can currently still be charged into or discharged from the battery, as reported by WATTWEAVE? |
| **Configured power ceiling** | What maximum charging or discharging power is currently configured? |
| **Permission and restriction** | Is the direction currently permitted, limited, protected, or unavailable? |
| **Request** | Does an active strategy, plan, or authorized override currently request charging, discharging, or idle? |
| **Energy conditions** | Is there a permitted source and destination for the requested energy flow under the current PV, Load, and Grid conditions? |
| **Observation** | Does aligned realtime evidence show that the requested action actually occurred? |

One dimension does not prove another. Energy or headroom does not create a
request; permission does not prove execution; a plan does not prove capability;
and an observed action does not reveal its cause by itself.

## Charge and discharge cutoff SOC

The user's charge cutoff SOC is the normal upper boundary for continuing to
charge, and the discharge cutoff SOC is the normal lower boundary for continuing
to discharge. Together they describe the user's selected operating window:

```text
discharge cutoff SOC <= normal operating SOC <= charge cutoff SOC
```

Reaching the applicable cutoff can explain why charging or discharging stops.
A charge cutoff below 100% or a discharge cutoff above 0% can therefore produce
normal stop behavior before the display reaches those endpoints.

Being inside the operating window only means that SOC does not itself block the
direction. It does not command charging or discharging. Use WATTWEAVE effective
permission at the observation time rather than inventing equality tolerances or
substituting another SOC boundary.

## Effective energy and power

Use the platform-provided currently chargeable and dischargeable energy to
answer how much energy remains available in each direction. These two values are
independent effective results. If they differ, report the returned values. If
the user asks why, use a platform explanation or supporting Plant evidence;
otherwise leave the cause unknown rather than attributing it to ratings, health,
losses, or another internal factor.

Use configured maximum charge and discharge power to describe the upper boundary
selected for each direction. It is not the power the battery should currently
reach. Realtime ESS power reports the actual behavior, and can be lower than the
configured maximum without indicating a restriction or execution failure.
Available energy answers “how much”; realtime power describes “how quickly” at
the observation time.

## Plans and current requests

A daily repeating battery plan expresses an action for its declared time and
direction under the Plant timezone. Charging uses the shared charge cutoff SOC;
discharging uses the shared discharge cutoff SOC, not a separate per-window
target. It becomes a current request only when its
activation conditions are satisfied. Do not infer that a future plan starts
early unless the returned plan explicitly defines preparatory behavior.

Even an active plan remains subject to charge/discharge cutoffs, available
energy, configured maximum power, permission, protection, and valid energy
paths. A plan establishes its returned time and direction—not a
realtime target power. Use only the plan semantics the platform returns; do not
invent plan types, priority, power targets, or preparatory behavior.

Load [Strategies and settings](strategies-and-settings.md) when the user asks
what a plan or objective means. Use this reference when the question is how that
request relates to battery capability or observed behavior.

## Interpreting common battery phenomena

| Observed phenomenon | Bounded interpretation |
|---|---|
| Charging or discharging stops at a cutoff SOC | It can be expected when the applicable boundary is effective and time-aligned. |
| Battery is idle while SOC is inside the operating window | SOC permits possible operation but does not prove an active request, suitable energy condition, or execution. Idle alone is not a fault. |
| Available energy or permission exists but no action occurs | “Can operate” is different from “is currently requested” and “is observed operating.” |
| Actual power is below the configured maximum | The maximum is a ceiling, not an expected-power baseline; this comparison alone cannot establish a shortfall or its cause. |
| Battery charges from Grid or exports to Grid | This can be intentional only when the effective objective or plan, capability, and Grid rules support it; do not infer it from a generic mode description. |
| Chargeable and dischargeable energy differ | Preserve both platform values; explain the difference only with supporting Plant evidence, otherwise leave its cause unknown. |
| A plan appears active but the expected action is absent | Use the platform-resolved expected direction, applicable boundaries, permission, energy conditions, observation, and quality before assessing a mismatch. |

## Diagnosis boundary

Use the aggregate diagnosis for this household's not-charging, not-discharging,
or unexpectedly low charging/discharging behavior. The platform establishes the
premise, applicable conditions, mismatch, and cause; this relationship model is
not an instruction to reproduce that assessment with primitive calls.

Actual power below a configured ceiling alone is not an execution gap. A
confirmed low-power cause needs the platform's aligned restriction or causal
finding, not a comparison with the maximum.

If any material element is missing, stale, conflicting, or unsupported, preserve
the known facts and leave the unsupported conclusion unknown. Do not diagnose a
fault from SOC, idle state, available energy, a plan name, or a Tool failure
alone.

## Plant evidence boundary

Use this reference alone for general battery explanations. Claims about this
household require time-aligned Plant evidence for the relevant SOC, cutoffs,
available charge/discharge energy, configured maximum power, permission or
restriction, expected action, current energy conditions, observed behavior, and data quality. Retrieve
only the subset needed for the user's conclusion. Apply this internal model
silently: answer only the dimensions relevant to the question, and do not quote
or cite this reference as a user-facing standard.
