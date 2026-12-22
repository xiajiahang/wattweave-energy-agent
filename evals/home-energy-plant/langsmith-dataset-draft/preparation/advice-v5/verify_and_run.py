import copy
import gzip
import json
import math
import sys
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path

from jsonschema import Draft202012Validator
from langsmith import Client

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.evaluation.langsmith_full_turn import FullTurnBinding, FullTurnTarget
from wattweave_energy_agent.observability.tracing import configure_langsmith

root = Path.cwd()
p = root / "evals/home-energy-plant/langsmith-dataset-draft"
v = p / "preparation/advice-v5"
sys.path.insert(0, str(p / "preparation"))
from run_experiment import start_service  # noqa: E402 -- explicit sibling imports


def read(path):
    return json.loads(path.read_text())


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n")


folder = p / "runs" / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-advice-v5-regression")
folder.mkdir()
profile = read(v / "environment.json")
examples = [json.loads(x) for x in (p / "examples.jsonl").read_text().splitlines()]
before = copy.deepcopy(examples)
oldrun = read(p / "runs/20261015T151857Z-coherent-v4-full-regression/results.json")
checks = []
settings = Settings().model_copy(
    update={
        "harness_mode": "LIVE_MCP",
        "enable_tracing": True,
        "langsmith_tracing": True,
        "tracing_provider": "langsmith",
        "langsmith_project": "wattweave-energy-agent-evaluation",
    }
)
configure_langsmith(settings)
c = Client(api_key=settings.langsmith_api_key)
did = read(p / "manifest.json")["remote_dataset_id"]
prompt = c.pull_prompt_commit(
    "wattweave-full-turn-judge-v1:latest", include_model=True, skip_cache=True
)
model = prompt.manifest["kwargs"]["last"]
with ExitStack() as stack:
    mcp = start_service(stack, folder, "advice-v5", profile)
    raw = json.loads(gzip.decompress((v / "scenario.json.gz").read_bytes()))
    ledger = raw["given"]["statistics"][0]["intervalPoints"]
    requests = []
    for row in oldrun:
        if row["case_id"] in ["A02", "A03"]:
            requests.extend(
                {"name": x["name"], "args": x["args"]}
                for x in row["outputs"]["tool_calls"]
                if x["name"] == "get_plant_statistics"
            )
    for start, end in [
        ("2026-09-21T00:00:00+08:00", "2026-09-28T00:00:00+08:00"),
        ("2026-09-27T00:00:00+08:00", "2026-10-03T19:30:00+08:00"),
    ]:
        for breakdown in [
            None,
            {
                "groupBy": "TIME",
                "focus": "TREND",
                "metric": "pvToGridEnergy",
                "granularity": "HOUR",
            },
            {"groupBy": "TIME_OF_DAY", "focus": "DISTRIBUTION", "metric": "pvToGridEnergy"},
        ]:
            args = {
                "start": start,
                "end": end,
                "metrics": [
                    "pvEnergy",
                    "gridExportEnergy",
                    "pvToGridEnergy",
                    "loadEnergy",
                    "importCost",
                ],
            }
            if breakdown:
                args["breakdown"] = breakdown
            requests.append({"name": "get_plant_statistics", "args": args})
    for i, req in enumerate(requests):
        result = mcp.call_tool(req["name"], {**req["args"], "plantId": profile["plant_id"]})
        assert not result.is_error, (req, result.payload)
        data = result.payload.get("data", result.payload)
        for metric in data.get("metrics", []):
            if metric["name"] == "pvToGridEnergy":
                lo = datetime.fromisoformat(data["period"]["start"])
                hi = datetime.fromisoformat(data["period"]["end"])
                expected = sum(
                    path["value"]
                    for row in ledger
                    if lo <= datetime.fromisoformat(row["start"]) < hi
                    for path in row.get("energyPaths", [])
                    if path["from"] == "PV" and path["to"] == "GRID"
                )
                assert math.isclose(metric["value"], expected, abs_tol=1e-6), (
                    req,
                    metric,
                    expected,
                )

        checks.append(
            {
                "probe_id": f"advice_coverage_{i}",
                "tool_name": req["name"],
                "arguments": req["args"],
                "result": data,
            }
        )
        print("VERIFIED", i, flush=True)
    write(
        folder / "tool-verification.json",
        {"profile": "advice_v5", "checks": [{**x, "status": "verified"} for x in checks]},
    )
    environments = {}
    newenv = {}
    for e in examples:
        case = e["metadata"]["case_id"]
        if case not in ["A02", "A03"]:
            continue
        path = root / e["inputs"]["environment_ref"]
        env = read(path)
        environments[str(path.relative_to(root))] = copy.deepcopy(env)
        env.update(
            fixture_profile="advice_v5",
            trusted_test_plant_id=profile["plant_id"],
            authorized_test_plant_ids=[profile["plant_id"]],
            scenario_ref=str((v / "scenario.json.gz").relative_to(root)),
            scenario_sha256=profile["scenario_sha256"],
            fixture_recipe_version=5,
            verification_ref=str((folder / "tool-verification.json").relative_to(root)),
            mcp_verification_ref=str((folder / "tool-verification.json").relative_to(root)),
            tool_mode_verification_ref=str((folder / "tool-verification.json").relative_to(root)),
            required_probe_ids=[x["probe_id"] for x in checks],
            provenance_ref=str((v / "build.py").relative_to(root)),
        )
        newenv[path] = env
        facts = e["outputs"]["reference_facts"]
        facts.update(
            fixture_profile="advice_v5",
            verified_observations=checks,
            evidence_ref=env["verification_ref"],
        )
    schema = read(p / "example.schema.json")
    enum = schema["properties"]["outputs"]["properties"]["reference_facts"]["oneOf"][1][
        "properties"
    ]["fixture_profile"]["enum"]
    if "advice_v5" not in enum:
        enum.append("advice_v5")
    for e in examples:
        Draft202012Validator(schema).validate(e)
    remote = {e.metadata["case_id"]: e for e in c.list_examples(dataset_id=did)}
    for e in before:
        assert remote[e["metadata"]["case_id"]].outputs == e["outputs"]
    write(
        folder / "dataset-before.json",
        [
            {"id": str(r.id), "inputs": r.inputs, "outputs": r.outputs, "metadata": r.metadata}
            for r in remote.values()
        ],
    )
    write(folder / "local-before.json", {"examples": before, "environments": environments})
    c.request_with_retries(
        "PATCH",
        "/datasets/" + did,
        json={"outputs_schema_definition": schema["properties"]["outputs"]},
    )
    c.update_examples(
        dataset_id=did,
        updates=[
            {"id": remote[e["metadata"]["case_id"]].id, "outputs": e["outputs"]}
            for e in examples
            if e["metadata"]["case_id"] in ["A02", "A03"]
        ],
    )
    after = {e.metadata["case_id"]: e for e in c.list_examples(dataset_id=did)}
    for e in examples:
        r = after[e["metadata"]["case_id"]]
        assert (
            r.id == remote[e["metadata"]["case_id"]].id
            and r.inputs == e["inputs"]
            and r.outputs == e["outputs"]
            and r.metadata == remote[e["metadata"]["case_id"]].metadata
        )
    for path, env in newenv.items():
        write(path, env)
    (p / "examples.jsonl").write_text(
        "".join(json.dumps(e, ensure_ascii=False, separators=(",", ":")) + "\n" for e in examples)
    )
    assert len((p / "examples.jsonl").read_text().splitlines()) == 47
    write(
        folder / "dataset-sync.json",
        {
            "updated_cases": ["A02", "A03"],
            "readback_verified": True,
            "ids_preserved": True,
            "other_45_unchanged": True,
            "judge_configuration_modified": False,
        },
    )
    write(p / "example.schema.json", schema)
    profiles = read(p / "preparation/profiles.json")
    profiles["advice_v5"] = profile
    write(p / "preparation/profiles.json", profiles)
    selected = [after[case] for case in ["A02", "A03"]]
    bindings = {}
    for e in selected:
        env = newenv[root / e.inputs["environment_ref"]]
        b = FullTurnBinding(
            case_id=e.metadata["case_id"],
            environment_ref=e.inputs["environment_ref"],
            question=e.inputs["question"],
            context_description=e.inputs["context"],
            client=mcp,
            context=AgentRuntimeContext(
                env["trusted_test_user_id"], env["trusted_test_plant_id"], env["timezone"]
            ),
            clock=datetime.fromisoformat(env["clock"]),
            prefix=tuple(env.get("visible_conversation_prefix", [])),
        )
        bindings[b.environment_ref] = b
    project = c.create_project(
        "wattweave-advice-data-v5-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"),
        reference_dataset_id=did,
        tag_value_ids=["3cb8f2f8-b15d-5469-9202-735418bf4c3a"],
        metadata={
            "scope": "A02-A03-data-coverage-regression",
            "judge_prompt_commit": prompt.commit_hash,
            "fixture_recipe_version": 5,
        },
    )
    write(
        folder / "experiment.json",
        {
            "id": str(project.id),
            "name": project.name,
            "dataset_id": did,
            "judge_prompt_commit": prompt.commit_hash,
        },
    )
    print("EXPERIMENT", project.id, flush=True)
    rows = []
    for row in c.evaluate(
        FullTurnTarget(settings, bindings),
        data=selected,
        experiment=project,
        evaluators=[],
        max_concurrency=2,
    ):
        r = row["run"]
        rows.append(
            {
                "case_id": row["example"].metadata["case_id"],
                "example_id": str(row["example"].id),
                "run_id": str(r.id),
                "outputs": r.outputs,
                "error": r.error,
            }
        )
        write(folder / "results.json", rows)
        print("DONE", rows[-1]["case_id"], r.error, flush=True)
    c.flush()
    assert (
        c.pull_prompt_commit(
            "wattweave-full-turn-judge-v1:latest", include_model=True, skip_cache=True
        ).manifest["kwargs"]["last"]
        == model
    )
    write(
        v / "latest-run.json",
        {
            "folder": str(folder),
            "experiment_id": str(project.id),
            "status": "business_execution_complete_judge_pending",
        },
    )
    print("FINISHED", folder, flush=True)
