---
name: home-energy-analysis
description: Use when the household asks what is noteworthy in energy performance, or needs relationships across metrics, periods, or events to explain changes, historical behavior, or contributing factors. Not needed for single values, simple totals, direct period differences, event lists, or questions fully answered by aggregate diagnosis.
metadata:
  version: "1.0.6"
---

# Household Energy Analysis

Turn an analysis question into a few supported findings, not a data inventory.
Use the following judgment sequence; it does not require five calls. One
sufficient aggregate result can complete the task.

1. **Define the question.** Recover the subject and period; distinguish a broad
   review, change localization, event sequence, and causal explanation. For
   “anything worth noticing?”, establish an overview within the stated subject;
   do not require the user to choose every metric before starting.
2. **Acquire starting evidence.** Use relevant `get_plant_statistics` for period
   performance and comparable periods when needed; `get_plant_timeseries` for
   power or SOC processes; `get_plant_events` first to establish event intervals
   before querying behavior during them. Reuse suitable prior evidence. Do not
   force every analysis to start with totals or fetch every metric.
3. **Select findings that answer the question.** Keep findings that answer
   the user's question, support its interpretation, or materially qualify
   the answer. A queried metric, empty result, or unresolved question is not
   automatically a finding to report. “Where is most consumption?” needs
   the current distribution; “where did the increase come from?” needs
   corresponding comparisons. If the selected findings are sufficient,
   proceed to the summary.
4. **Investigate only a material question.** Name the question a follow-up can
   answer, then obtain its necessary day, time-window, or related evidence.
   Use confirmed event intervals; handle multiple events separately and bound
   unresolved recovery by the evidenced cutoff. No matching event does not
   make the whole query window an event. Check actual sample coverage: nearby
   points or a whole evening's SOC change cannot stand in for exact event-window
   change. State a limitation only when it affects the requested answer. Current configuration does not prove historical settings or execution.
   Fixed supported diagnoses belong to `diagnose_plant_behavior`, not a new
   primitive investigation of its terminal result.
5. **Answer the user's question.** Provide the answer with evidence,
   comparisons, and explanations that help the user understand it. Describe
   observed states and changes without adding explanations of why their
   causes cannot be determined. Discuss uncertain causes only when the user
   asks about causes or when needed to qualify a causal claim in the answer.
   Do not append checks that found nothing or other questions the data
   cannot answer.

## Specific response rules

- Household load analysis: Discuss individual appliances only when the user
  asks about them. Otherwise, do not add appliance attribution or explanations
  about why an appliance cannot be identified.

Read [data interpretation](/shared/home-energy/references/runtime/plant-data-contract.md)
when result scope or comparability matters, and
[metrics](/shared/home-energy/references/knowledge/app-data-and-metrics.md)
or [economics](/shared/home-energy/references/knowledge/bills-and-energy-saving.md)
only when their definitions affect the finding.

**Complete when:** the requested changes, distribution, or process are explained;
any requested cause is supported or explicitly bounded, and no material gap
remains that available capabilities can safely resolve.
