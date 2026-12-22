import hashlib
import json
import sys
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path

from langsmith import Client

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.evaluation.langsmith_full_turn import FullTurnBinding, FullTurnTarget
from wattweave_energy_agent.observability.tracing import configure_langsmith

root = Path.cwd()
p = root / "evals/home-energy-plant/langsmith-dataset-draft"
sys.path.insert(0, str(p / "preparation"))
from run_experiment import start_service  # noqa: E402 -- explicit sibling module path


def read(path):
    return json.loads(path.read_text())


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n")


prep = read(p / "platform/coherent-v4-preparation-latest.json")
folder = Path(prep["folder"])
assert prep["status"] == "ready_for_full_experiment"
assert not (folder / "experiment.json").exists()
s = Settings().model_copy(
    update={
        "harness_mode": "LIVE_MCP",
        "enable_tracing": True,
        "langsmith_tracing": True,
        "tracing_provider": "langsmith",
        "langsmith_project": "wattweave-energy-agent-evaluation",
    }
)
configure_langsmith(s)
c = Client(api_key=s.langsmith_api_key)
prompt = c.pull_prompt_commit(
    "wattweave-full-turn-judge-v1:latest", include_model=True, skip_cache=True
)
model = prompt.manifest["kwargs"]["last"]
fingerprint = hashlib.sha256(json.dumps(model, sort_keys=True).encode()).hexdigest()
assert prompt.commit_hash == "d9edffe05cffa920e01754a15a211dcb53230999e8d82c89cd06b679c4e04179", (
    "Judge prompt changed since approved validation"
)
rule = next(
    r
    for r in c.request_with_retries(
        "GET", "/runs/rules", params={"dataset_id": prep["dataset_id"]}
    ).json()
    if r["id"] == "6202fd82-c792-57b3-b8b4-76d7f129ad00"
)
assert rule["is_enabled"]
selected = [
    e
    for e in c.list_examples(dataset_id=prep["dataset_id"])
    if e.metadata["case_id"] in prep["selected_cases"]
]
assert len(selected) == 46 and all(str(e.id) in rule["filter"] for e in selected)
profiles = read(p / "preparation/profiles.json")
used = {read(root / e.inputs["environment_ref"]).get("fixture_profile", "s01") for e in selected}
with ExitStack() as stack:
    clients = {
        name: start_service(stack, folder, "full-" + name, profiles[name])
        for name in used
        if name != "s01"
    }
    s01 = read(p / "fixtures/S01/environment.json")
    clients["s01"] = start_service(
        stack,
        folder,
        "full-s01",
        {
            "database_path": s01["temporary_database_path"],
            "plant_id": s01["trusted_test_plant_id"],
            "clock": s01["clock"],
        },
    )
    bindings = {}
    for e in selected:
        env = read(root / e.inputs["environment_ref"])
        name = env.get("fixture_profile", "s01")
        b = FullTurnBinding(
            case_id=e.metadata["case_id"],
            environment_ref=e.inputs["environment_ref"],
            question=e.inputs["question"],
            context_description=e.inputs["context"],
            client=clients[name],
            context=AgentRuntimeContext(
                env.get("trusted_test_user_id", "eval-preparation"),
                env["trusted_test_plant_id"],
                env["timezone"],
            ),
            clock=datetime.fromisoformat(env["clock"]),
            prefix=tuple(env.get("visible_conversation_prefix", [])),
        )
        bindings[b.environment_ref] = b
    project = c.create_project(
        "wattweave-full-turn-coherent-v4-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"),
        reference_dataset_id=prep["dataset_id"],
        tag_value_ids=["3cb8f2f8-b15d-5469-9202-735418bf4c3a"],
        metadata={
            "agent": "wattweave-energy-agent",
            "scope": "46-case-full-turn-regression",
            "skill_version": "1.0.6",
            "fixture_recipe_version": 4,
            "judge_prompt_commit": prompt.commit_hash,
            "judge_model_configuration_sha256": fingerprint,
            "excluded_cases": ["D05"],
            "full_version_acceptance": False,
        },
    )
    write(
        folder / "experiment.json",
        {
            "id": str(project.id),
            "name": project.name,
            "dataset_id": prep["dataset_id"],
            "cases": prep["selected_cases"],
            "judge_prompt_commit": prompt.commit_hash,
            "judge_model_configuration_sha256": fingerprint,
        },
    )
    print("EXPERIMENT", project.id, project.name, flush=True)
    results = c.evaluate(
        FullTurnTarget(s, bindings),
        data=selected,
        experiment=project,
        evaluators=[],
        max_concurrency=2,
    )
    rows = []
    for row in results:
        r = row["run"]
        entry = {
            "case_id": row["example"].metadata["case_id"],
            "example_id": str(row["example"].id),
            "run_id": str(r.id),
            "error": r.error,
            "outputs": r.outputs,
        }
        rows.append(entry)
        write(folder / "results.json", rows)
        print("COMPLETED", entry["case_id"], "error" if r.error else "ok", flush=True)
    c.flush()
    after = c.pull_prompt_commit(
        "wattweave-full-turn-judge-v1:latest", include_model=True, skip_cache=True
    )
    assert after.manifest["kwargs"]["last"] == model
    write(
        folder / "execution-summary.json",
        {
            "experiment_id": str(project.id),
            "business_runs": len(rows),
            "errors": [r["case_id"] for r in rows if r["error"]],
            "judge_configuration_unchanged": True,
            "judge_feedback_status": "pending_readback",
            "human_acceptance": "not_automatically_accepted",
        },
    )
    print("BUSINESS_DONE", folder, flush=True)
