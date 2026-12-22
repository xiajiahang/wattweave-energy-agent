"""Explicit common-version baseline on the curated Dataset; no Judge configuration writes."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import shutil
import sqlite3
import subprocess
import tempfile
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path

from langsmith import Client
from run_experiment import start_service

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.evaluation.langsmith_full_turn import FullTurnBinding, FullTurnTarget
from wattweave_energy_agent.evaluation.tool_assertions import tool_argument_check
from wattweave_energy_agent.observability.tracing import configure_langsmith

ROOT = Path(__file__).resolve().parents[4]
PACKAGE = Path(__file__).resolve().parents[1]
CURATION = PACKAGE / "platform/dataset-curation"
JUDGE = "e332ba6d-6c43-5bd6-9357-794ccd17bd4e"


def read(path):
    return json.loads(path.read_text())


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str) + "\n")


def digest(data):
    return hashlib.sha256(
        json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


async def judge_snapshot(client):
    obj = await client.evaluators.retrieve(JUDGE)
    definition = obj.model_dump(mode="json")["llm_evaluator"]
    selected = client.pull_prompt_commit(
        definition["prompt_repo_handle"] + ":" + definition["commit_hash_or_tag"],
        include_model=True,
        skip_cache=True,
    )
    # Save only opaque hashes, not model nodes, API headers, secrets or endpoint settings.
    return {
        "evaluator_id": JUDGE,
        "definition_sha256": digest(definition),
        "prompt_commit": selected.commit_hash,
        "manifest_sha256": digest(selected.manifest),
    }


def main(execute=False, case_ids=None):
    registry = read(CURATION / "registration.json")
    entry = registry["datasets"]["regression"]
    settings = Settings().model_copy(
        update={
            "harness_mode": "LIVE_MCP",
            "enable_tracing": True,
            "langsmith_tracing": True,
            "tracing_provider": "langsmith",
            "langsmith_project": "wattweave-energy-agent-evaluation",
        }
    )
    client = Client(api_key=settings.langsmith_api_key)
    examples = sorted(
        client.list_examples(dataset_id=entry["id"]), key=lambda ex: ex.metadata["case_id"]
    )
    assert len(examples) == 46 and all(ex.metadata["execution_ready"] for ex in examples)
    assert {ex.metadata["case_id"]: str(ex.id) for ex in examples} == entry["examples"]
    rules = client.request_with_retries(
        "GET", "/runs/rules", params={"dataset_id": entry["id"]}
    ).json()
    rule = next(r for r in rules if r["id"] == entry["judge_rule_id"])
    assert rule["is_enabled"] and rule["sampling_rate"] == 1 and rule["evaluator_id"] == JUDGE
    assert all(str(ex.id) in rule["filter"] for ex in examples)
    content = [
        {"id": str(ex.id), "inputs": ex.inputs, "outputs": ex.outputs, "metadata": ex.metadata}
        for ex in examples
    ]
    pointer_name = "stability-latest.json" if case_ids else "baseline-latest.json"
    phase = "stability" if case_ids else "baseline"
    if case_ids:
        requested = set(case_ids)
        assert requested and requested.issubset({ex.metadata["case_id"] for ex in examples})
        examples = [ex for ex in examples if ex.metadata["case_id"] in requested]
    folder = (
        PACKAGE / "runs" / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + f"-curated-{phase}-v1")
    )
    folder.mkdir(parents=True)
    write(
        CURATION / pointer_name,
        {"folder": str(folder.relative_to(ROOT)), "status": "preflight", "dataset_id": entry["id"]},
    )
    write(folder / "dataset-snapshot.json", content)
    judge_before = asyncio.run(judge_snapshot(client))
    assets = sorted(
        {
            ROOT / "agents/home-energy-agent/system-prompt.md",
            ROOT / "agents/home-energy-agent/knowledge-index.md",
            ROOT / "shared/home-energy/assets/tool-schemas.json",
            *list((ROOT / "skills").rglob("*.md")),
            *list((ROOT / "shared/home-energy").rglob("*.md")),
            *list((ROOT / "src/wattweave_energy_agent").rglob("*.py")),
        }
    )
    hashes = {
        str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in assets
    }
    write(
        folder / "runtime-fingerprint.json",
        {
            "git_head": subprocess.check_output(  # noqa: S603 -- fixed git args, no shell
                [shutil.which("git") or "/usr/bin/git", "rev-parse", "HEAD"], cwd=ROOT, text=True
            ).strip(),
            "files": hashes,
            "asset_sha256": digest(hashes),
            "judge": judge_before,
            "business_model_configuration_sha256": digest(
                {
                    "model": settings.model,
                    "base_url": settings.openai_base_url,
                    "temperature": settings.temperature,
                    "max_tokens": settings.max_tokens,
                }
            ),
            "dataset_content_sha256": digest(content),
        },
    )
    profiles = read(PACKAGE / "preparation/profiles.json")
    s01 = read(PACKAGE / "fixtures/S01/environment.json")
    profiles["s01"] = {
        "database_path": s01["temporary_database_path"],
        "plant_id": s01["trusted_test_plant_id"],
        "clock": s01["clock"],
    }
    environments = {str(ex.id): read(ROOT / ex.inputs["environment_ref"]) for ex in examples}
    used = {env.get("fixture_profile", "s01") for env in environments.values()}
    scratch = Path(tempfile.mkdtemp(prefix="wattweave-curated-baseline-"))
    with ExitStack() as stack:
        stack.callback(shutil.rmtree, scratch)
        clients = {}
        database_hashes = {}
        for profile in sorted(used):
            info = dict(profiles[profile])
            source = Path(info["database_path"])
            assert source.is_file(), ("Missing isolated fixture", profile)
            clone = scratch / (profile + ".sqlite3")
            with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as src:
                with sqlite3.connect(clone) as dst:
                    src.backup(dst)
            with clone.open("rb") as stream:
                database_hashes[profile] = hashlib.file_digest(stream, "sha256").hexdigest()
            info["database_path"] = str(clone)
            clients[profile] = start_service(stack, folder, profile, info)
            print("FIXTURE_READY", profile, flush=True)
        bindings = {}
        verified = {}
        for ex in examples:
            case = ex.metadata["case_id"]
            env = environments[str(ex.id)]
            profile = env.get("fixture_profile", "s01")
            assert profiles[profile]["clock"] == env["clock"]
            for source in env.get("knowledge_sources", []):
                assert (
                    hashlib.sha256((ROOT / source["path"]).read_bytes()).hexdigest()
                    == source["sha256"]
                ), ("Knowledge evidence drift", case, source["path"])
            facts = ex.outputs.get("reference_facts", {})
            observations = facts.get("verified_observations", [])
            if case == "S01":
                observations = [
                    {
                        "tool_name": "get_plant_snapshot",
                        "arguments": {},
                        "result": read(PACKAGE / "fixtures/S01/snapshot-result.json"),
                    }
                ]
            for obs in observations:
                key = digest(
                    {
                        "profile": profile,
                        "tool": obs["tool_name"],
                        "args": obs["arguments"],
                        "expected": obs["result"],
                    }
                )
                if key in verified:
                    continue
                result = clients[profile].call_tool(
                    obs["tool_name"], {**obs["arguments"], "plantId": env["trusted_test_plant_id"]}
                )
                assert not result.is_error, (case, obs["tool_name"], "Tool returned error")
                actual = result.payload.get("data", result.payload)
                if obs["tool_name"] == "get_plant_events":
                    assert actual.get("events") == obs["result"].get("events"), (
                        case,
                        "Event drift",
                    )
                else:
                    assert actual == obs["result"], (case, obs["tool_name"], "Evidence drift")
                verified[key] = {
                    "profile": profile,
                    "tool_name": obs["tool_name"],
                    "arguments": obs["arguments"],
                    "result": actual,
                    "verified": True,
                }
            bindings[ex.inputs["environment_ref"]] = FullTurnBinding(
                case_id=case,
                environment_ref=ex.inputs["environment_ref"],
                question=ex.inputs["question"],
                context_description=ex.inputs["context"],
                client=clients[profile],
                context=AgentRuntimeContext(
                    env.get("trusted_test_user_id", "eval-preparation"),
                    env["trusted_test_plant_id"],
                    env["timezone"],
                ),
                clock=datetime.fromisoformat(env["clock"]),
                prefix=tuple(env.get("visible_conversation_prefix", [])),
            )
        write(
            folder / "preflight.json",
            {
                "cases": [ex.metadata["case_id"] for ex in examples],
                "probes": list(verified.values()),
                "isolated_database_sha256": database_hashes,
                "original_databases_mutated": False,
            },
        )
        print("PREFLIGHT_OK", len(examples), len(verified), flush=True)
        if not execute:
            write(
                CURATION / pointer_name,
                {
                    "folder": str(folder.relative_to(ROOT)),
                    "status": "preflight_passed",
                    "dataset_id": entry["id"],
                },
            )
            return
        configure_langsmith(settings)
        project = client.create_project(
            f"wattweave-full-turn-regression-{phase}-v1-"
            + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"),
            reference_dataset_id=entry["id"],
            tag_value_ids=["3cb8f2f8-b15d-5469-9202-735418bf4c3a"],
            metadata={
                "agent": "wattweave-energy-agent",
                "scope": f"curated-{len(examples)}-case-{phase}",
                "selected_cases": [ex.metadata["case_id"] for ex in examples],
                "baseline_status": "pending_acceptance",
                "excluded_cases": ["D05"],
                "runtime_asset_sha256": digest(hashes),
                "judge": judge_before,
                "dataset_content_sha256": digest(content),
            },
        )
        write(
            folder / "experiment.json",
            {
                "id": str(project.id),
                "name": project.name,
                "dataset_id": entry["id"],
                "judge": judge_before,
            },
        )
        write(
            CURATION / pointer_name,
            {
                "folder": str(folder.relative_to(ROOT)),
                "status": "running",
                "dataset_id": entry["id"],
                "experiment_id": str(project.id),
            },
        )
        print("EXPERIMENT", project.id, project.name, flush=True)
        results = client.evaluate(
            FullTurnTarget(settings, bindings),
            data=examples,
            experiment=project,
            evaluators=[tool_argument_check],
            max_concurrency=2,
        )
        rows = []
        for row in results:
            run = row["run"]
            rows.append(
                {
                    "case_id": row["example"].metadata["case_id"],
                    "run_id": str(run.id),
                    "example_id": str(row["example"].id),
                    "error": run.error,
                    "outputs": run.outputs,
                }
            )
            write(folder / "results.json", rows)
            print("COMPLETED", rows[-1]["case_id"], "error" if run.error else "ok", flush=True)
        client.flush()
        judge_after = asyncio.run(judge_snapshot(client))
        assets_unchanged = all(
            hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == expected
            for path, expected in hashes.items()
        )
        current_examples = sorted(
            client.list_examples(dataset_id=entry["id"]), key=lambda ex: ex.metadata["case_id"]
        )
        current_content = [
            {"id": str(ex.id), "inputs": ex.inputs, "outputs": ex.outputs, "metadata": ex.metadata}
            for ex in current_examples
        ]
        summary = {
            "experiment_id": str(project.id),
            "business_runs": len(rows),
            "business_errors": [row["case_id"] for row in rows if row["error"]],
            "assets_unchanged": assets_unchanged,
            "judge_unchanged": judge_before == judge_after,
            "dataset_unchanged": digest(content) == digest(current_content),
            "judge_feedback_status": "pending_readback",
            "baseline_frozen": False,
        }
        write(folder / "execution-summary.json", summary)
        write(
            CURATION / pointer_name,
            {
                "folder": str(folder.relative_to(ROOT)),
                "status": "execution_complete_pending_judge",
                "dataset_id": entry["id"],
                "experiment_id": str(project.id),
            },
        )
        assert assets_unchanged and judge_before == judge_after and summary["dataset_unchanged"]
        print("EXECUTION_DONE", len(rows), flush=True)
    client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--cases", help="Reviewed comma-separated subset for stability checks")
    args = parser.parse_args()
    main(args.execute, args.cases.split(",") if args.cases else None)
