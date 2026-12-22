"""Publish approved v1 assertions and score the pinned completed experiment.

Explicit --apply is required; this never invokes Agent or Judge models.
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import NAMESPACE_URL, uuid5

from langsmith import Client

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.evaluation.tool_assertions import tool_argument_check

if "--apply" not in sys.argv:
    raise SystemExit("Pass --apply to publish reviewed references and feedback.")
p = Path("evals/home-energy-plant/langsmith-dataset-draft")
f = p / "runs/20261018T030029Z-curated-baseline-v1"
out = p / "platform/dataset-curation/tool-assertions-v1"
out.mkdir(exist_ok=True)
# Authored from task requirements, not copied from the observed tool trajectory.
expect = {
    **{
        f"S{i:02}": [{"tool": "get_plant_snapshot", "arguments": {}}] for i in [1, 2, 3, 4, 5, 6, 8]
    },
    **{k: [{"tool": "get_plant_configuration", "arguments": {}}] for k in ["C01", "C03"]},
    **{
        k: [{"tool": "diagnose_plant_behavior", "arguments": {"diagnosticType": v}}]
        for k, v in {
            "D01": "ESS_NOT_CHARGING",
            "D02": "ESS_NOT_DISCHARGING",
            "D03": "UNEXPECTED_GRID_IMPORT",
            "D04": "UNEXPECTED_GRID_EXPORT",
        }.items()
    },
}
# Diagnostic enum spelling verified against the normative schema before publication.
contract = json.loads(Path("shared/home-energy/assets/tool-schemas.json").read_text())
text = json.dumps(contract)
for k in ["D01", "D02", "D03", "D04"]:
    assert '"' + expect[k][0]["arguments"]["diagnosticType"] + '"' in text, expect[k]
c = Client(api_key=Settings().langsmith_api_key, auto_batch_tracing=False)
es = list(c.list_examples(dataset_id="88ba5a6d-d704-5412-9f42-a679152848a0"))
rows = json.loads((f / "results.json").read_text())
receipts = []
for e in es:
    case = e.metadata["case_id"]
    assertions = expect.get(case)
    if assertions:
        old = e.outputs or {}
        backup = out / (case + "-reference-before.json")
        if not backup.exists():
            backup.write_text(json.dumps(old, ensure_ascii=False, indent=2) + "\n")
        if old.get("tool_assertions") != assertions:
            c.update_example(e.id, outputs={**old, "tool_assertions": assertions})
        actual = c.read_example(e.id)
        assert actual.outputs == {**old, "tool_assertions": assertions}
        e = actual
    row = next(x for x in rows if x["case_id"] == case)
    result = tool_argument_check(SimpleNamespace(outputs=row["outputs"]), e)
    fid = str(uuid5(NAMESPACE_URL, "wattweave-tool-assertions-v1:" + row["run_id"]))
    oldfb = list(c.list_feedback(run_ids=[row["run_id"]]))
    if not any(str(x.id) == fid for x in oldfb):
        c.create_feedback(
            run_id=row["run_id"],
            session_id="8bc28e3a-0900-546c-ab99-82a1a0142887",
            key=result["key"],
            value=result["value"],
            score=result.get("score"),
            comment=result["comment"],
            feedback_id=fid,
            feedback_source_type="api",
            source_info={
                "evaluator": "tool-assertions-v1",
                "reference_source": "reviewed_task_requirements",
                "agent_rerun": False,
            },
        )
    fb = next(x for x in c.list_feedback(run_ids=[row["run_id"]]) if str(x.id) == fid)
    assert fb.value == result["value"]
    receipts.append(
        {
            "case_id": case,
            "example_id": str(e.id),
            "assertions": assertions,
            "feedback_id": fid,
            "result": result,
            "readback_verified": True,
        }
    )
    (out / "results.json").write_text(json.dumps(receipts, ensure_ascii=False, indent=2) + "\n")
    print(case, result["value"], flush=True)
(out / "assertions.json").write_text(json.dumps(expect, ensure_ascii=False, indent=2) + "\n")

c.close()
