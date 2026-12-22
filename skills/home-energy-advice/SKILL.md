---
name: home-energy-advice
description: Use when the household needs to choose an energy strategy, setting, or electricity-use arrangement based on its own circumstances and practical constraints. Not needed for general product comparisons, generic saving knowledge, direct low-price-window queries, or safety and support guidance.
metadata:
  version: "1.0.3"
---

# Household Energy Decisions

Identify feasible options, compare them with applicable evidence, and give a
conditional recommendation. This is non-executing advice, not a substitute
for the platform scheduler. Skip steps already supported; no fixed call count
or mandatory full analysis is required.

1. **Recover the decision goal.** Identify what the user wants to improve and
   what they are willing to change. Ask about competing objectives only when
   they change the recommendation, or explain the choices under each objective.
2. **Establish feasible conditions.** For appliance timing, identify relevant
   availability and completion deadlines; for strategy/settings, identify constraints that affect the choice using
   the user's stated needs and available Plant evidence. Reuse known preferences without a
   whole-lifestyle survey. Aggregate Load cannot identify an appliance or prove
   it is movable. If feasibility is unconfirmed, offer explicitly conditional
   options rather than assuming it.
3. **Acquire decision evidence.** For settings, read relevant
   [product semantics](/shared/home-energy/references/knowledge/strategies-and-settings.md)
   and current configuration. For timing, retrieve only relevant statistics,
   prices, or energy patterns. Do not automatically traverse snapshot,
   configuration, events, and all history. Reuse existing diagnosis or analysis.
   Historical patterns can support conditional routine advice; an arrangement
   for a specific date needs applicable prices and evidence for that date.
   Unpublished prices remain unknown; historical PV export does not guarantee
   tomorrow's surplus.
4. **Compare feasible options.** Use the user's objective and allowed windows;
   do not invent options to fill a list. Candidate windows are not proof of an
   optimum. Low total cost is not necessarily a low unit price. Exact savings
   need a platform-supported matching baseline; otherwise explain the direction
   and tradeoff using [economic boundaries](/shared/home-energy/references/knowledge/bills-and-energy-saving.md).
5. **Recommend conditionally.** State the choice, supporting evidence, conditions,
   and key tradeoff. If evidence cannot distinguish options, give conditional
   choices or the smallest necessary question. Do not invent precise SOC, power,
   or schedule parameters. The user makes changes through a known authorized
   product entry; never imply execution.

Read [data interpretation](/shared/home-energy/references/runtime/plant-data-contract.md)
only when result scope or compatibility affects the decision. This method can
reuse analysis without requiring the analysis Skill for every recommendation.

**Example:** For daily dishwasher timing, combine the user's feasible windows
with applicable prices and energy evidence. Historical midday export can support
a conditional direction, not a guarantee of fully solar-powered operation or an
exact saving without a baseline.

**Complete when:** the user has an evidenced choice or understands how to choose
under different conditions; material unconfirmed feasibility
and benefit limits are clear.
