#!/bin/sh
set -eu

root_dir=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
skill_dir="$root_dir/shared/home-energy"
for skill_name in home-energy-analysis home-energy-advice; do
  skill_version=$(awk -F'"' '/^  version: "/ { print $2; exit }' "$root_dir/skills/$skill_name/SKILL.md")
  if [ -z "$skill_version" ] || \
    ! rg -q "^## $skill_version -" "$root_dir/docs/skill-governance/$skill_name/CHANGELOG.md" || \
    ! rg -q "$skill_name@$skill_version" "$root_dir/docs/design/home-energy-agent-skill-knowledge-architecture.md"
  then
    echo "FAIL: Skill version, changelog and architecture are not synchronized" >&2
    exit 1
  fi
done

prompt_file="$root_dir/agents/home-energy-agent/system-prompt.md"
prompt_version=$(awk '/^Version: / { print $2; exit }' "$prompt_file")
if [ -z "$prompt_version" ] || \
  ! rg -q "^## $prompt_version -" "$root_dir/agents/home-energy-agent/CHANGELOG.md"
then
  echo "FAIL: System Prompt version and changelog are not synchronized" >&2
  exit 1
fi

if rg -q 'get_plant_properties|get_plant_property_history|ENERGY_COST_PROFILE|INTERVAL_DETAIL' \
  "$root_dir/skills/home-energy-analysis" "$root_dir/skills/home-energy-advice" "$skill_dir/references/runtime"
then
  echo "FAIL: retired v5 Tool interface remains in model-visible runtime guidance" >&2
  exit 1
fi

if ! jq -e '.version == "9.0.0" and
  ([.tools[].name] == [
    "get_plant_context", "get_plant_snapshot", "get_plant_configuration",
    "get_plant_timeseries", "get_plant_events", "get_plant_statistics",
    "diagnose_plant_behavior"
  ])' "$skill_dir/assets/tool-schemas.json" >/dev/null
then
  echo "FAIL: seven-tool v9 contract differs from the reviewed interface" >&2
  exit 1
fi

find "$skill_dir/assets" "$root_dir/tests/home-energy-plant/fixtures" \
  -name '*.json' -print0 | xargs -0 -n1 jq empty

# The S1–S10 replay corpus is a historical v5 artifact; its contents are
# syntax-checked above but are not passed off as v9 Tool responses. Current
# model/internal inputs and outputs are validated by Draft 2020-12 tests.
"$root_dir/.venv/bin/python" -m pytest -q \
  "$root_dir/tests/test_plant_tool_contract.py" \
  "$root_dir/tests/test_plant_mcp_adapter.py" \
  "$root_dir/tests/test_skill_runtime_boundary.py"

echo "PASS: Skill governance and v9 contract boundary"
