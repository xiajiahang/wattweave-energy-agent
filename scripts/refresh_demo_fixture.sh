#!/bin/bash
# Keep the LIVE_MCP demo fixture fresh: rebuild the SQLite fixture DB with
# clock.anchor = now on a loop so `get_plant_snapshot` (60 s default freshness
# window) always returns data, without restarting any service.
#
# How it stays restart-free:
# - The anchor participates in the generator's plantId digest, so the fresh
#   bundle's anchor-derived plantId is remapped back to the stable demo id
#   before storage. Tool service env and the server's plant registry never
#   change.
# - The bundle is applied in place at the same DB path (new fixture run,
#   atomic activation, previous run cleaned), so the tool service's pooled
#   connections keep reading the same file and serve the new run immediately.
#
# Statistics: `get_plant_statistics` matches the requested period EXACTLY, so
# the script injects fixed-boundary periods the model can reproduce precisely
# (yesterday, day before, last week, last month, and this morning once it is
# over). Open-ended periods such as "today so far" are unmatched by design —
# the exact-match contract answers DATA_UNAVAILABLE for them.
#
# Usage:
#   scripts/refresh_demo_fixture.sh once   # single refresh (also a build check)
#   scripts/refresh_demo_fixture.sh loop   # refresh, then every INTERVAL
#
# Environment overrides (defaults match the documented demo stack in README):
#   WATTWEAVE_DEMO_GENERATOR_ROOT  data-generator checkout (default: discovered sibling)
#   WATTWEAVE_DEMO_DB              fixture DB path       (default: /tmp/wattweave-live/plant.db)
#   WATTWEAVE_DEMO_PLANT_ID        stable plant id       (default: see below)
#   WATTWEAVE_DEMO_SCENARIO        base scenario YAML in the generator repo
#   WATTWEAVE_DEMO_INTERVAL        loop seconds          (default: 20)
#
# Stop the loop with: pkill -f refresh_demo_fixture.sh
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# Find the sibling generator checkout near this repo (walks up so a worktree
# under <repo>/.worktrees/ still resolves to the main checkout's sibling).
DEFAULT_GEN=""
dir="$REPO_ROOT"
for _ in 1 2 3 4; do
  dir="$(dirname "$dir")"
  if [[ -x "$dir/wattweave-plant-data-generator/.venv/bin/python" ]]; then
    DEFAULT_GEN="$dir/wattweave-plant-data-generator"
    break
  fi
done
GEN="${WATTWEAVE_DEMO_GENERATOR_ROOT:-$DEFAULT_GEN}"
DB="${WATTWEAVE_DEMO_DB:-/tmp/wattweave-live/plant.db}"
PLANT_ID="${WATTWEAVE_DEMO_PLANT_ID:-plant-c1adcb316f981e6092f04049}"
SCENARIO="${WATTWEAVE_DEMO_SCENARIO:-scenarios/diagnostics/ess-not-charging--soc-upper-limit-reached.yaml}"
INTERVAL="${WATTWEAVE_DEMO_INTERVAL:-20}"
LOG="${WATTWEAVE_DEMO_LOG:-/tmp/wattweave-live/refresh.log}"

[[ -x "$GEN/.venv/bin/python" ]] || { echo "generator venv not found at $GEN/.venv" >&2; exit 1; }
mkdir -p "$(dirname "$DB")" "$(dirname "$LOG")"

refresh() {
  local anchor
  anchor=$(TZ=Asia/Shanghai date -v-30S +"%Y-%m-%dT%H:%M:%S+08:00")
  # Bump the advertised snapshot freshness policy from 60 s to 1 h so the model
  # may pass a matching maxAgeSeconds between refreshes.
  sed -e "s|anchor: \".*\"|anchor: \"$anchor\"|" \
      -e "s|maxAgeSeconds: 60|maxAgeSeconds: 3600|" \
      "$GEN/$SCENARIO" > "$(dirname "$DB")/scenario-fresh.yaml"

  (cd "$GEN" && .venv/bin/python - "$DB" "$PLANT_ID" <<'PYEOF'
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from sqlalchemy import create_engine

from wattweave_plant_data.bundle import FixtureBundle
from wattweave_plant_data.compiler import compile_scenario
from wattweave_plant_data.contracts import ContractCatalog
from wattweave_plant_data.loader import load_scenario
from wattweave_plant_data.storage import Base, SqlAlchemyFixtureRepository

db_path, stable_id = Path(sys.argv[1]), sys.argv[2]
gen = Path(".")
merged_path = db_path.parent / "scenario-merged.yaml"

# ---------------------------------------------------------------------------
# Inject demo statistics into the base scenario: fixed-boundary periods the
# model can reproduce exactly (exact-period matching in the Tool Service).
# ---------------------------------------------------------------------------
raw = yaml.safe_load((db_path.parent / "scenario-fresh.yaml").read_text(encoding="utf-8"))
tz = ZoneInfo(raw["plant"]["timezone"])
anchor = datetime.fromisoformat(raw["clock"]["anchor"])
today0 = anchor.astimezone(tz).replace(hour=0, minute=0, second=0, microsecond=0)
yday0 = today0 - timedelta(days=1)
day3_0 = today0 - timedelta(days=2)
this_mon = today0 - timedelta(days=today0.weekday())
last_mon = this_mon - timedelta(days=7)
month0 = today0.replace(day=1)
last_month0 = (month0 - timedelta(days=1)).replace(day=1)


def metrics(entries):
    return [
        {
            "name": name, "value": value, "unit": unit,
            "completeness": 1, "calculationType": kind,
        }
        for name, value, unit, kind in entries
    ]


def quality():
    return {
        "status": "GOOD", "completeness": 1,
        "missingItems": [], "staleItems": [], "inconsistentItems": [],
    }


KWH, PCT, CNY = "kWh", "%", "CNY"
AGG, CALC = "AGGREGATED", "CALCULATED"


def day_doc(start, end, pv, load, imp, exp, chg, dis, extra=()):
    # Energy balance holds by construction: pv + discharge + import
    #   = load + export + charge.
    return {
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "metrics": metrics([
            ("pvEnergy", pv, KWH, AGG),
            ("loadEnergy", load, KWH, AGG),
            ("gridImportEnergy", imp, KWH, AGG),
            ("gridExportEnergy", exp, KWH, AGG),
            ("essChargeEnergy", chg, KWH, AGG),
            ("essDischargeEnergy", dis, KWH, AGG),
            *extra,
            ("selfConsumptionRate", round((pv - exp) / pv * 100, 1), PCT, CALC),
            ("selfSufficiencyRate", round((load - imp) / load * 100, 1), PCT, CALC),
        ]),
        "quality": quality(),
    }


statistics = [
    day_doc(yday0, today0, 18.4, 14.2, 5.0, 8.6, 6.5, 5.9,
            extra=[("importCost", 3.25, CNY, CALC), ("exportRevenue", 3.44, CNY, CALC),
                   ("netCost", -0.19, CNY, CALC), ("savings", 7.36, CNY, CALC)]),
    day_doc(day3_0, yday0, 15.2, 13.8, 5.2, 6.1, 5.2, 4.7),
    day_doc(last_mon, this_mon, 121.5, 96.8, 31.1, 52.4, 33.5, 30.1),
    day_doc(last_month0, month0, 512.3, 421.6, 118.7, 196.6, 138.2, 125.4,
            extra=[("importCost", 77.16, CNY, CALC), ("exportRevenue", 78.64, CNY, CALC),
                   ("netCost", -1.48, CNY, CALC), ("savings", 96.90, CNY, CALC)]),
]
# This morning is a stored period only once it has actually elapsed.
noon = today0.replace(hour=12)
if anchor.astimezone(tz) >= noon + timedelta(minutes=30):
    statistics.insert(0, day_doc(today0, noon, 9.6, 7.4, 2.6, 2.4, 2.8, 0.4))
raw["given"]["statistics"] = statistics
merged_path.write_text(
    yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")

# ---------------------------------------------------------------------------
# Compile, remap the anchor-derived plant id to the stable one, apply in place.
# ---------------------------------------------------------------------------
scenario = load_scenario(merged_path)
catalog = ContractCatalog.load(gen / "contracts" / "home-energy-plant")
bundle = compile_scenario(
    scenario,
    catalog=catalog,
    templates_directory=gen / "scenarios" / "templates",
)

digest = bundle.manifest.fixture_run_id.removeprefix("fixture-")
new_id = f"plant-{digest}"

# bundle.documents stores frozen mappings/sequences — rebuild as plain JSON
# containers, swapping the anchor-derived plant id for the stable one.


def remap(value):
    if isinstance(value, Mapping):
        return {k: remap(v) for k, v in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, str):
        return [remap(v) for v in value]
    if isinstance(value, str):
        return value.replace(new_id, stable_id)
    return value


bundle = FixtureBundle(manifest=bundle.manifest, documents=remap(bundle.documents))

engine = create_engine(f"sqlite:///{db_path}")
Base.metadata.create_all(engine)  # idempotent
repo = SqlAlchemyFixtureRepository(engine)
repo.register_plant(stable_id, "TEST")  # idempotent
previous = repo.inspect(stable_id).fixture_run_id
run_id = repo.apply(bundle, scenario, catalog)
if previous and previous != run_id:
    repo.clean(previous)  # now inactive, safe without force
engine.dispose()
print(f"anchor={bundle.manifest.clock_anchor.isoformat()} plant={stable_id} "
      f"run={run_id} stats={len(statistics)}")
PYEOF
  )
}

case "${1:-once}" in
once)
  refresh
  ;;
loop)
  # Refresh output still lands in the log; failures are the signal to watch.
  while true; do
    if ! refresh >>"$LOG" 2>&1; then
      echo "[$(date '+%F %T')] refresh FAILED" >>"$LOG"
    fi
    sleep "$INTERVAL"
  done
  ;;
*)
  echo "usage: $0 {once|loop}" >&2
  exit 2
  ;;
esac
