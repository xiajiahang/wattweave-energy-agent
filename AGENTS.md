# Repository Working Agreement

This repository owns the conversational Agent for the WATTWEAVE in-app household
energy experience. The production boundary is a read-only conversational Agent with a specialist
analysis subagent. Deterministic platform logic stays behind the Tool boundary.

Keep this file operational. Product requirements, architecture, Agent design,
runtime instructions, and machine contracts each have their own authority
below.

## Read first

Read only the context needed for the change:

1. `docs/design/project-context-index.md` — current repositories, assets,
   versions, compatibility, and validation entry points.
2. `docs/architecture/system-architecture.md` — system components, trust
   boundaries, ownership, and data flow.
3. `docs/design/agent-design.md` — Agent context, planning, Skill, Prompt,
   tool-use, evidence, and response design.
4. `docs/requirements/home-energy-agent-prd.md` — product goals, supported
   user outcomes, scope, and acceptance requirements.
5. `agents/home-energy-agent/system-prompt.md` — versioned base System Prompt
   used at runtime.
6. `agents/home-energy-agent/knowledge-index.md` — resident reference index;
   `skills/home-energy-analysis/SKILL.md` and
   `skills/home-energy-advice/SKILL.md` — on-demand task methods.
7. `shared/home-energy/assets/tool-schemas.json` — normative
   Agent-facing Plant Tool contract.


Implementation plans and archived documents are evidence of past work, not
authorities for current behavior.

## Repository boundaries

Three independent repositories form the deterministic development stack:

- `wattweave-energy-agent` owns the conversation runtime, System Prompt, runtime
  Skill, normative Agent-facing Tool contract, MCP Adapter, and Agent/evaluation
  integration.
- `wattweave-plant-tool-service` owns read-only MCP execution, contract-valid
  data selection, and deterministic aggregate diagnosis.
- `wattweave-plant-data-generator` owns deterministic test scenarios, Tool-ready
  fixture data, validators, and independent diagnosis expectations.

Do not move or copy the sibling repositories into this repository. The local
untracked `projects/` directory is not an integration source and must not be
used as a fallback. Cross-repository tests require explicit sibling paths.

The Agent repository owns the normative Tool contract. Consumer copies must be
updated through `scripts/sync_plant_contracts.py` and their drift tests; never
edit a vendored consumer contract independently.

## Runtime context versus development context

Each specialist Skill owns its SOP and private references/assets in its own
directory. Common runtime references and machine contracts belong to
`shared/home-energy/`; do not restore a retired Skill as a dependency container.
The model filesystem mounts only `skills/` and `shared/`, never the repository root.

Model-visible runtime context is intentionally limited to:

- the versioned System Prompt with execution constraints and the knowledge index;
- the Plant-local current timestamp appended by runtime middleware;
- the user conversation;
- Skill files loaded progressively by the Skills middleware;
- registered Tool names, descriptions, model-input schemas, and Tool results.

`AgentRuntimeContext` contains trusted `user_id`, `plant_id`, and Plant
`timezone`. These values are supplied by the authenticated gateway and remain
model-invisible. Runtime code uses the timezone to derive the visible current
timestamp and injects Plant identity into internal Tool requests.

`AGENTS.md`, `README.md`, `docs/`, `evals/`, `tests/`, changelogs, and
implementation plans are development assets. Do not copy development
documentation into model context to solve discoverability.

## Working rules

- Treat code, machine contracts, current runtime assets, and passing
  deterministic tests as evidence for implemented behavior. If a current
  document conflicts with them, stop and resolve the ownership conflict rather
  than preserving both claims.
- Follow the minimum-sufficient-context principle. Link a focused authority
  instead of repeating its detailed schemas, workflows, or instructions.
- Keep one owner for each current fact. Overview documents summarize boundaries;
  focused specifications own detailed semantics.
- The Agent understands user goals and may plan multi-goal work. Do not turn the
  goal vocabulary into a traditional one-intent-one-route architecture.
- Five fixed household diagnoses execute deterministically behind
  `diagnose_plant_behavior`. The Agent selects diagnostic type and time and
  explains the bounded result; it must not reproduce those decision trees from
  primitive Tool calls.
- Keep the production Plant surface read-only. A control request may be
  explained or rejected according to product policy, but no device-write Tool
  may be added without a separately reviewed architecture and safety decision.
- Preserve unrelated user changes and untracked files. Stage only the files
  belonging to the current logical change.
- Make documentation and behavior changes in narrow, traceable commits. Do not
  combine cleanup with a runtime semantic change.

## Validation

Use the smallest relevant check while iterating, then run the gates appropriate
to the changed boundary.

Documentation and repository integrity:

```bash
.venv/bin/pytest -q tests/test_project_context_docs.py
git diff --check
```

Runtime Skill:

```bash
bash tests/home-energy-plant/validate.sh
.venv/bin/pytest -q tests/test_skill_runtime_boundary.py tests/test_plant_tool_contract.py
```

Agent static and deterministic suite:

```bash
.venv/bin/ruff check src tests
.venv/bin/mypy src
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q
```

Use the cross-repository commands and pinned compatibility information in
`docs/design/project-context-index.md` when a change touches Tool execution,
fixtures, contract synchronization, or real MCP acceptance. Do not run an LLM
evaluation unless the task explicitly requires it.

## Documentation synchronization

Update documentation by ownership, not by proximity:

| Change | Required update |
|---|---|
| Product goal, supported user outcome, scope, or acceptance requirement | `docs/requirements/home-energy-agent-prd.md` |
| Component ownership, trust boundary, or system data flow | `docs/architecture/system-architecture.md` |
| Agent context, planning, Prompt/Skill/tool interaction, evidence, or response behavior | `docs/design/agent-design.md` |
| Repository, authoritative asset, compatibility version, or entry point | `docs/design/project-context-index.md` |
| Runtime System Prompt | Prompt file and `agents/home-energy-agent/CHANGELOG.md` |
| Runtime Skill/shared knowledge | Skill file/reference and its changelog under `docs/skill-governance/` |
| Tool schema or semantics | Normative contract, focused Tool design, consumer synchronization, and drift tests |
| Durable architecture decision with meaningful alternatives | An ADR linked from the owning architecture or design document |

A change is not complete when its current authoritative document contradicts
the implementation. Historical records are not rewritten to look current; move
them to the archive and link their replacement.

## Preserved local state

Unless a task explicitly places them in scope, do not modify, stage, delete, or
use these local paths as project inputs:

- `projects/` in this worktree;
- `AGENTS.md` in the Data Generator repository;
- `plant-data.sqlite3` in the Data Generator repository;
- untracked `__pycache__/` directories in any repository.
