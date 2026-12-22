import copy
import hashlib
import json
import sys
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path

from jsonschema import Draft202012Validator
from langsmith import Client

from wattweave_energy_agent.config import Settings

root = Path.cwd()
p = root / "evals/home-energy-plant/langsmith-dataset-draft"
v = p / "preparation/coherent-v4"
sys.path.insert(0, str(p / "preparation"))
from prepare_examples import PRIMARY, PROFILES  # noqa: E402 -- explicit sibling module path
from run_experiment import start_service  # noqa: E402 -- explicit sibling module path

folder = (
    p / "runs" / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-coherent-v4-full-regression")
)
folder.mkdir()


def read(path):
    return json.loads(path.read_text())


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n")


profiles = {x.parent.name: read(x) for x in v.glob("profiles/*/environment.json")}
assert len(profiles) == 6
summary = read(v / "verification-summary.json")
assert all(not x["failed"] for x in summary.values())
examples = [json.loads(x) for x in (p / "examples.jsonl").read_text().splitlines()]
before = copy.deepcopy(examples)
environments = {}
newenv = {}
checks = {
    name: read(v / "profiles" / name / "tool-verification.json")["checks"] for name in profiles
}
by = {name: {x["probe_id"]: x for x in rows} for name, rows in checks.items()}
# Every stored reference observation is replayed through the actual MCP transport.
with ExitStack() as stack:
    clients = {name: start_service(stack, folder, name, env) for name, env in profiles.items()}
    for name, client in clients.items():
        required = {"get_plant_context", "get_plant_snapshot"}
        for e in examples:
            case = e["metadata"]["case_id"]
            if case != "S01" and PROFILES.get(case, "general") == name:
                required.update(PRIMARY.get(case, []))
        records = []
        for key in sorted(required):
            check = by[name][key]
            assert check["status"] == "verified"
            response = client.call_tool(
                check["tool_name"], {**check["arguments"], "plantId": profiles[name]["plant_id"]}
            )
            assert not response.is_error, (name, key, response.payload)
            actual = response.payload.get("data", response.payload)
            assert actual == check["result"], (name, key, "MCP drift")
            records.append({"probe_id": key, "verified": True})
        write(folder / (name + "-case-mcp-preflight.json"), records)
        print("MCP_PREFLIGHT", name, len(records), flush=True)
    s01 = read(p / "fixtures/S01/environment.json")
    client = start_service(
        stack,
        folder,
        "s01",
        {
            "database_path": s01["temporary_database_path"],
            "plant_id": s01["trusted_test_plant_id"],
            "clock": s01["clock"],
        },
    )
    result = client.call_tool("get_plant_snapshot", {"plantId": s01["trusted_test_plant_id"]})
    assert not result.is_error
    actual = result.payload.get("data", result.payload)
    soc = actual["components"]["ess"]["properties"]["socPercent"]
    assert soc == s01["expected_soc_percent"]
    assert actual["components"]["ess"]["updatedAt"] == s01["expected_updated_at"]
    write(folder / "S01-mcp-preflight.json", actual)
for e in examples:
    case = e["metadata"]["case_id"]
    if case == "S01":
        continue
    path = root / e["inputs"]["environment_ref"]
    old = read(path)
    environments[str(path.relative_to(root))] = old
    env = copy.deepcopy(old)
    name = PROFILES.get(case, "general")
    profile = profiles[name]
    ids = list(dict.fromkeys(["get_plant_context", "get_plant_snapshot", *PRIMARY.get(case, [])]))
    for source in env["knowledge_sources"]:
        source["sha256"] = hashlib.sha256((root / source["path"]).read_bytes()).hexdigest()
    env.update(
        fixture_profile=name,
        clock=profile["clock"],
        trusted_test_plant_id=profile["plant_id"],
        authorized_test_plant_ids=[profile["plant_id"]],
        scenario_ref=str(Path(profile["scenario_path"]).relative_to(root)),
        scenario_sha256=profile["scenario_sha256"],
        fixture_recipe_version=4,
        verification_ref=str((v / "profiles" / name / "tool-verification.json").relative_to(root)),
        mcp_verification_ref=str((folder / (name + "-case-mcp-preflight.json")).relative_to(root)),
        tool_mode_verification_ref=str((v / "verification-summary.json").relative_to(root)),
        provenance_ref=str((v / "independent-ledger-audit.json").relative_to(root)),
        required_probe_ids=ids,
    )
    facts = e["outputs"]["reference_facts"]
    facts.update(
        fixture_profile=name,
        knowledge_sources=env["knowledge_sources"],
        fixed_current_time=profile["clock"],
        evidence_ref=env["verification_ref"],
        verified_observations=[
            {k: by[name][key][k] for k in ["probe_id", "tool_name", "arguments", "result"]}
            for key in ids
        ],
    )
    for source in facts.get("knowledge_evidence", []):
        source["content"] = (root / source["path"]).read_text()
        source["sha256"] = hashlib.sha256((root / source["path"]).read_bytes()).hexdigest()
    if case == "X06":
        pv = by["general"]["compare_pvEnergy_SPECIFIED_PERIOD"]["result"]
        m = pv["comparison"]["metrics"][0]
        direction = "少" if m["difference"] < 0 else "多"
        expected = (
            f"昨天（2026-10-02）光伏发电 {pv['metrics'][0]['value']:.3f} kWh，"
            f"前天（2026-10-01）为 {m['baselineValue']:.3f} kWh，"
            f"昨天比前天{direction}了 {abs(m['difference']):.3f} kWh。"
        )
        assert env["visible_conversation_prefix"][1]["content"] == expected, "X06 prefix stale"
    newenv[path] = env
schema = read(p / "example.schema.json")
for e in examples:
    Draft202012Validator(schema).validate(e)
assert all(
    a["inputs"] == b["inputs"]
    and a["metadata"] == b["metadata"]
    and {k: v for k, v in a["outputs"].items() if k != "reference_facts"}
    == {k: v for k, v in b["outputs"].items() if k != "reference_facts"}
    for a, b in zip(examples, before, strict=True)
)
c = Client(api_key=Settings().langsmith_api_key)
did = read(p / "manifest.json")["remote_dataset_id"]
remote = {e.metadata["case_id"]: e for e in c.list_examples(dataset_id=did)}
assert len(remote) == 47
for e in before:
    r = remote[e["metadata"]["case_id"]]
    assert r.inputs == e["inputs"] and r.outputs == e["outputs"], (
        "remote drift",
        e["metadata"]["case_id"],
    )
write(
    folder / "dataset-before.json",
    [
        {"id": str(r.id), "inputs": r.inputs, "outputs": r.outputs, "metadata": r.metadata}
        for r in remote.values()
    ],
)
write(
    folder / "local-before.json",
    {
        "examples": before,
        "environments": environments,
        "profiles": read(p / "preparation/profiles.json"),
    },
)
c.update_examples(
    dataset_id=did,
    updates=[
        {"id": remote[e["metadata"]["case_id"]].id, "outputs": e["outputs"]}
        for e in examples
        if e["metadata"]["case_id"] != "S01"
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
index = read(p / "preparation/profiles.json")
index.update(profiles)
write(p / "preparation/profiles.json", index)
write(
    folder / "dataset-sync.json",
    {
        "dataset_id": did,
        "updated_examples": 46,
        "example_ids_preserved": True,
        "goals_and_rubrics_unchanged": True,
        "platform_readback_verified": True,
        "judge_configuration_modified": False,
        "D05_still_blocked": True,
    },
)
write(
    p / "platform/coherent-v4-preparation-latest.json",
    {
        "folder": str(folder),
        "dataset_id": did,
        "selected_cases": [
            e["metadata"]["case_id"] for e in examples if e["metadata"]["case_id"] != "D05"
        ],
        "status": "ready_for_full_experiment",
    },
)
print("DATASET_SYNCED", folder, flush=True)
