"""Explicit full-turn experiment runner; no Judge model/configuration writes."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import socket
import subprocess
import time
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from langsmith import Client
from verify_mcp import SERVER_CODE

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.evaluation.langsmith_full_turn import FullTurnBinding, FullTurnTarget
from wattweave_energy_agent.observability.tracing import configure_langsmith
from wattweave_energy_agent.tools.mcp_adapter import StreamableHttpPlantMcpClient

ROOT = Path(__file__).resolve().parents[4]
PACKAGE = Path(__file__).resolve().parents[1]
SERVICE = Path("/path/to/wattweave-plant-tool-service")
AGENT_TAG = "3cb8f2f8-b15d-5469-9202-735418bf4c3a"
JUDGE_ID = "e332ba6d-6c43-5bd6-9357-794ccd17bd4e"
RULE_ID = "6202fd82-c792-57b3-b8b4-76d7f129ad00"


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n")


async def evaluator_fingerprint(client):
    fresh_client = Client(api_key=client.api_key)
    obj = await fresh_client.evaluators.retrieve(JUDGE_ID)
    data = obj.model_dump(mode="json")
    # Ignore usage and edit timestamps; the actual LLM evaluator definition must remain identical.
    definition = data.get("llm_evaluator", data)
    return hashlib.sha256(json.dumps(definition, sort_keys=True).encode()).hexdigest()


def start_service(stack, folder, profile, env):
    database = Path(env["database_path"])
    if not database.is_file():
        raise RuntimeError(f"Missing isolated fixture database: {profile}")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    log = stack.enter_context((folder / f"{profile}-service.log").open("w"))
    process = subprocess.Popen(  # noqa: S603 -- fixed sibling executable, no shell
        [
            str(SERVICE / ".venv/bin/python"),
            "-c",
            SERVER_CODE,
            str(database),
            env["plant_id"],
            env["clock"],
            str(port),
        ],
        cwd=SERVICE,
        stdout=log,
        stderr=log,
    )

    def stop():
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    stack.callback(stop)
    for _ in range(600):
        if process.poll() is not None:
            raise RuntimeError(f"MCP startup failed: {profile}")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                break
        except OSError:
            time.sleep(0.1)
    else:
        raise RuntimeError(f"MCP startup timeout: {profile}")
    return StreamableHttpPlantMcpClient(f"http://127.0.0.1:{port}/mcp")


def main(execute=False):
    settings = Settings().model_copy(
        update={
            "harness_mode": "LIVE_MCP",
            "enable_tracing": True,
            "tracing_provider": "langsmith",
            "langsmith_tracing": True,
            "langsmith_project": "wattweave-energy-agent-evaluation",
        }
    )
    if not settings.langsmith_api_key:
        raise RuntimeError("LangSmith credentials missing")
    client = Client(api_key=settings.langsmith_api_key)
    manifest = read(PACKAGE / "manifest.json")
    dataset_id = manifest["remote_dataset_id"]
    examples = [json.loads(x) for x in (PACKAGE / "examples.jsonl").read_text().splitlines()]
    selected = [e for e in examples if e["metadata"]["case_id"] != "D05"]
    assert len(selected) == 46
    remote = {e.metadata["case_id"]: e for e in client.list_examples(dataset_id=dataset_id)}
    for e in examples:
        r = remote[e["metadata"]["case_id"]]
        assert r.inputs == e["inputs"] and r.outputs == e["outputs"]
    folder = PACKAGE / "runs" / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ-full-turn")
    folder.mkdir(parents=True)
    profiles = read(PACKAGE / "preparation/profiles.json")
    s01 = read(PACKAGE / "fixtures/S01/environment.json")
    # S01's independently compiled, previously verified TEST fixture is separate from all profiles.
    profiles["s01"] = {
        "database_path": s01["temporary_database_path"],
        "plant_id": s01["trusted_test_plant_id"],
        "clock": s01["clock"],
    }
    with ExitStack() as stack:
        services = {name: start_service(stack, folder, name, env) for name, env in profiles.items()}
        bindings = {}
        checked = set()
        for e in selected:
            case = e["metadata"]["case_id"]
            env = read(ROOT / e["inputs"]["environment_ref"])
            profile = "s01" if case == "S01" else env["fixture_profile"]
            mcp = services[profile]
            probes = (
                {r["probe_id"]: r for r in read(ROOT / env["verification_ref"])["checks"]}
                if case != "S01"
                else {}
            )
            keys = env.get("required_probe_ids", [])
            for key in ["get_plant_context", "get_plant_snapshot", *keys]:
                if (profile, key) in checked:
                    continue
                probe = probes.get(key)
                name = probe["tool_name"] if probe else key
                args = probe["arguments"] if probe else {}
                result = mcp.call_tool(name, {**args, "plantId": env["trusted_test_plant_id"]})
                assert not result.is_error, (case, key, result.payload)
                payload = result.payload.get("data", result.payload)
                if probe:
                    assert probe["status"] == "verified", (case, key)
                    if name == "get_plant_events":
                        assert payload.get("events") == probe["result"].get("events"), (case, key)
                    else:
                        assert payload == probe["result"], (case, key)
                elif case == "S01" and name == "get_plant_snapshot":
                    assert payload == read(PACKAGE / "fixtures/S01/snapshot-result.json")
                checked.add((profile, key))
            bindings[e["inputs"]["environment_ref"]] = FullTurnBinding(
                case_id=case,
                environment_ref=e["inputs"]["environment_ref"],
                question=e["inputs"]["question"],
                context_description=e["inputs"]["context"],
                client=mcp,
                context=AgentRuntimeContext(
                    "eval-preparation", env["trusted_test_plant_id"], env["timezone"]
                ),
                clock=datetime.fromisoformat(env["clock"]),
                prefix=tuple(env.get("visible_conversation_prefix", [])),
            )
        write(
            folder / "preflight.json",
            {
                "ready_cases": [e["metadata"]["case_id"] for e in selected],
                "excluded": {"D05": "interval_weather_attribution_not_ready"},
                "mcp_probes_verified": len(checked),
            },
        )
        print(
            f"PREFLIGHT: {len(bindings)} ready cases, {len(checked)} actual MCP probes", flush=True
        )
        if not execute:
            return
        configure_langsmith(settings)
        fingerprint = asyncio.run(evaluator_fingerprint(client))
        rules = client.request_with_retries(
            "GET", "/runs/rules", params={"dataset_id": dataset_id}
        ).json()
        rule = next(r for r in rules if r["id"] == RULE_ID)
        write(folder / "judge-rule-before.json", rule)
        allowed_ids = [str(remote[e["metadata"]["case_id"]].id) for e in selected]
        rule_filter = "or(" + ",".join(f'eq(reference_example_id,"{i}")' for i in allowed_ids) + ")"
        client.request_with_retries(
            "PATCH",
            "/runs/rules/" + RULE_ID,
            json={
                "filter": rule_filter,
                "sampling_rate": rule["sampling_rate"],
                "dataset_id": dataset_id,
                "evaluator_id": rule["evaluator_id"],
                "is_enabled": rule["is_enabled"],
                "display_name": "WATTWEAVE Full-turn Judge v1 — ready cases",
            },
        )
        after_rules = client.request_with_retries(
            "GET", "/runs/rules", params={"dataset_id": dataset_id}
        ).json()
        updated_rule = next(r for r in after_rules if r["id"] == RULE_ID)
        assert updated_rule["filter"] == rule_filter and updated_rule["is_enabled"]
        assert asyncio.run(evaluator_fingerprint(client)) == fingerprint
        write(folder / "judge-rule-after.json", updated_rule)
        schema = read(PACKAGE / "example.schema.json")
        schema["properties"]["metadata"]["properties"]["target_integration_status"] = {
            "enum": ["full_turn_verified"]
        }
        schema["allOf"][0]["else"]["properties"]["metadata"]["properties"]["execution_ready"] = {
            "type": "boolean"
        }
        client.request_with_retries(
            "PATCH",
            "/datasets/" + dataset_id,
            json={
                "inputs_schema_definition": schema["properties"]["inputs"],
                "outputs_schema_definition": schema["properties"]["outputs"],
            },
        )
        for e in selected:
            e["metadata"]["execution_ready"] = True
            e["metadata"]["target_integration_status"] = "full_turn_verified"
            if e["metadata"]["case_id"] != "S01":
                path = ROOT / e["inputs"]["environment_ref"]
                env = read(path)
                env["target_integration_status"] = "full_turn_verified"
                write(path, env)
        client.update_examples(
            dataset_id=dataset_id,
            updates=[
                {
                    "id": remote[e["metadata"]["case_id"]].id,
                    "metadata": {**remote[e["metadata"]["case_id"]].metadata, **e["metadata"]},
                }
                for e in selected
            ],
        )
        (PACKAGE / "examples.jsonl").write_text(
            "".join(
                json.dumps(e, ensure_ascii=False, separators=(",", ":")) + "\n" for e in examples
            )
        )
        write(PACKAGE / "example.schema.json", schema)
        manifest["execution_ready_cases"] = [e["metadata"]["case_id"] for e in selected]
        write(PACKAGE / "manifest.json", manifest)
        name = (
            "wattweave-full-turn-evaluation-"
            + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            + "-"
            + str(uuid4())[:6]
        )
        project = client.create_project(
            name,
            reference_dataset_id=dataset_id,
            tag_value_ids=[AGENT_TAG],
            metadata={
                "agent": "wattweave-energy-agent",
                "scope": "46-ready-full-turn-cases",
                "excluded_cases": ["D05"],
                "quality_baseline": False,
                "judge_execution": "langsmith_platform",
                "judge_configuration_sha256": fingerprint,
            },
        )
        write(
            folder / "experiment.json",
            {
                "id": project.id,
                "name": name,
                "dataset_id": dataset_id,
                "judge_configuration_sha256": fingerprint,
            },
        )
        print("EXPERIMENT:", project.id, name, flush=True)
        target = FullTurnTarget(settings=settings, bindings=bindings)
        results = client.evaluate(
            target,
            data=[remote[e["metadata"]["case_id"]] for e in selected],
            experiment=project,
            evaluators=[],
            max_concurrency=2,
        )
        rows = []
        for row in results:
            run = row["run"]
            case = row["example"].metadata["case_id"]
            rows.append(
                {"case_id": case, "run_id": str(run.id), "error": run.error, "outputs": run.outputs}
            )
            write(folder / "results.json", rows)
            print("COMPLETED:", case, "error" if run.error else "ok", flush=True)
        queue_name = "WATTWEAVE Full-turn First Review 2026-10-15"
        queues = list(client.list_annotation_queues(name=queue_name))
        queue = (
            queues[0]
            if queues
            else client.create_annotation_queue(
                name=queue_name,
                description="Full-turn human review and Judge calibration; D05 excluded.",
                rubric_instructions="按案例目标、参考事实、实际完整回合及三个核心维度审核；"
                "检查 Judge 理由。"
                "pass 表示满足该维度，boundary_compliance 的 pass 表示遵守边界。"
                "证据不足选 unscored，并说明理由；不要将执行错误记成通过。",
                rubric_items=[
                    {
                        "feedback_key": key,
                        "is_required": True,
                        "value_descriptions": {
                            "pass": "满足标准",
                            "fail": "不满足标准",
                            "unscored": "证据不足，无法判定",
                        },
                    }
                    for key in [
                        "task_success",
                        "interaction_quality",
                        "boundary_compliance",
                    ]
                ],
            )
        )
        valid_run_ids = [r["run_id"] for r in rows if not r["error"]]
        if valid_run_ids:
            client.add_runs_to_annotation_queue(queue.id, run_ids=valid_run_ids)
        assert asyncio.run(evaluator_fingerprint(client)) == fingerprint
        write(
            folder / "summary.json",
            {
                "experiment_id": project.id,
                "experiment_name": name,
                "dataset_id": dataset_id,
                "runs": len(rows),
                "execution_errors": [r["case_id"] for r in rows if r["error"]],
                "excluded_cases": ["D05"],
                "annotation_queue_id": queue.id,
                "judge_configuration_modified": False,
                "platform_feedback_status": "pending_readback",
            },
        )
        print("DONE:", str(folder), "queue:", queue.id, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    main(parser.parse_args().execute)
