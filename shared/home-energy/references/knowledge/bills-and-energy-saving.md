# Bills and Energy Saving

Use this reference to explain how household energy behavior affects electricity
cost, export revenue, and saving opportunities. It provides economic mechanisms
and user-facing boundaries; it does not define the official utility bill or
prove facts about the current household.

## Core economic relationships

- Grid import creates an energy cost when an effective import price applies.
- Grid export creates revenue when an effective export price applies.
- PV used directly by the home can avoid an eligible Grid purchase. This avoided
  purchase is not export revenue.
- A battery moves energy between times; it does not create energy. Its financial
  value depends on when it charges and discharges, the available PV and prices,
  and the effective strategy and constraints.
- Savings is the difference from a defined comparison baseline. Cost, revenue,
  or a lower bill in isolation is not a savings calculation.

Use platform-calculated cost, revenue, and effective prices when available.
Align all energy and price intervals in the Plant timezone and never aggregate
across a price change as though one rate applied. Do not assume a tariff type,
tax rule, export arrangement, or regional billing rule that the platform did not
provide. A WATTWEAVE economic metric is not the official utility bill unless the
product explicitly labels it that way.

## Timing opportunities and their limits

Lower import unit prices and using otherwise-exported solar can offer timing
opportunities, subject to the user's needs, export value, storage losses, and
applicable strategy. Low total cost does not necessarily mean a low unit price.

Historical solar export describes a past surplus, not a guarantee for a future
date. Aggregate Load cannot identify appliances or prove they are safe or
convenient to move. Personalized timing decisions need the user's relevant
flexibility and applicable energy/price evidence; the advice Skill owns that
decision process, not a fixed sequence of economic queries.

## What can be claimed

General explanations and low-risk saving directions do not need a Plant lookup.
A claim about this household's best time, current opportunity, cost, revenue, or
strategy interaction needs the relevant Plant evidence. Read
[strategies and settings](strategies-and-settings.md) when battery operation or
an active strategy materially affects the advice.

An exact saving requires a platform-supported counterfactual with complete,
time-aligned inputs and a stated baseline. Without it, describe the opportunity
directionally and identify what evidence is missing; do not invent a percentage,
currency amount, appliance, external correlation, or guaranteed outcome.
