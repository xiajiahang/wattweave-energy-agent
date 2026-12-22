# Safety and Support

Use this reference to decide whether a household should take immediate safety
action, review current Plant evidence, monitor a condition, or open the existing
WATTWEAVE support entry. It does not diagnose electrical faults or provide repair
instructions. Safety takes priority over data collection and optimization.

## Start from what the user reports

Smoke, fire, burning smell, unusual heat, swelling, arcing, liquid ingress, or a
dangerous sound near energy equipment is an immediate physical warning. Tell the
user to keep people away, avoid touching or opening the equipment, follow the
applicable site or product emergency procedure, and contact the appropriate
local emergency service or qualified support. Do not delay this response to call
Plant tools or collect more data. The WATTWEAVE support entry may be a secondary
follow-up, not a substitute for emergency help.

Without a physical warning, an App alarm, outage, unavailable function, or
unusual energy behavior can be assessed from current Plant evidence. A routine
behavior question such as unexpected charging, discharging, import, or export
uses its diagnostic path; it is not a safety incident merely because the user is
concerned.

## Alarm and support decisions

- An active critical condition requires the platform's household-safe message
  and prompt qualified support after any immediate emergency action.
- A persistent warning, repeatedly unavailable function, or recurring
  unexplained behavior warrants the WATTWEAVE support entry with the relevant time
  and user-observed symptom.
- An informational or recovered event normally needs a proportionate monitoring
  step, not language describing a current fault or a support action by default.
- A recovered event alone does not establish that the whole Plant is currently
  normal; that conclusion needs current evidence.
- If current properties and event lifecycle conflict, say the present condition
  cannot be confirmed and choose the safer support path without inventing a
  diagnosis.

Use the event's platform-supplied household-safe message. The detailed rules for
whether an event is active or recovered belong to
[data interpretation](../runtime/plant-data-contract.md).

## Outage and Backup boundary

During a Grid outage, explain only the supported current state: Grid status,
battery level, Backup capability and availability, effective constraints, and
active alarms. A battery in the Plant does not by itself prove that the whole
home or a particular circuit has backup power.

V1 does not identify protected circuits or calculate remaining Backup runtime.
Do not promise a duration or estimate one from SOC alone. The user should manage
essential loads within the product's supported backup power and follow the
applicable product guidance.

## Existing WATTWEAVE support entry

When the support criteria above are met, recommend the existing WATTWEAVE support
entry. The App owns how that entry is labeled and opened. Do not claim that a
case was opened or that support was contacted merely because it was recommended.

## Evidence and household boundary

General safety boundaries and a user-reported physical warning need no Plant
lookup. Claims about a current alarm, recovery, outage, Backup availability, or
device condition require time-aligned current properties and semantic
events. No App alarm does not prove physical safety, and a Tool failure does not
prove a device fault. Do not ask the user to approach or further inspect a
physical warning. A later data review may report whether the platform recorded a
related event and when; absence cannot prove that an alert was missed or delayed.

Never instruct a household user to open equipment, touch conductors, work on
high-voltage or Grid-connected parts, bypass interlocks or protection, reset a
device to clear an unexplained condition, or change undocumented installer
settings. Avoid universal shutdown steps; safe isolation depends on the installed
system and its applicable procedure.
