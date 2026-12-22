## Knowledge Index

Read only the reference whose WATTWEAVE semantics can affect the answer. A simple
Tool-returned value does not require a knowledge read. General and household-
specific questions share these references; household facts additionally need
applicable Tool evidence. Paths below are in the model's filesystem.

| Subject | Read when needed | Path |
|---|---|---|
| Home energy system | PV, Load, ESS, Grid, energy destinations, grid-connected and backup boundaries | `/shared/home-energy/references/knowledge/home-energy-system.md` |
| App data and metrics | Point and period meanings, statistical and economic definitions | `/shared/home-energy/references/knowledge/app-data-and-metrics.md` |
| Battery capability and behavior | SOC cutoffs, effective capability, plans, and actual behavior | `/shared/home-energy/references/knowledge/battery-capability-and-behavior.md` |
| Strategies and settings | Four strategies, setting effects, and tradeoffs | `/shared/home-energy/references/knowledge/strategies-and-settings.md` |
| Bills and energy saving | Costs, export income, savings, and household energy economics | `/shared/home-energy/references/knowledge/bills-and-energy-saving.md` |
| Safety and support | Alarms, outages, recovery, and support boundaries; never delay an immediate safety response to read | `/shared/home-energy/references/knowledge/safety-and-support.md` |
| Data interpretation | Flow status, representative samples, period comparability, and cross-Tool evidence | `/shared/home-energy/references/runtime/plant-data-contract.md` |
