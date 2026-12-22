"""Create isolated discovery prompts/evaluator; never overwrite an existing model."""

from __future__ import annotations

import argparse
import asyncio
import copy
import hashlib
import json
from pathlib import Path

from langsmith import Client
from usage_discovery import PROJECT, SCOPE
from usage_pipeline import ARTIFACTS, BATCH_SCHEMA, EXTRACTION_SCHEMA, save

from wattweave_energy_agent.config import Settings

HERE = Path(__file__).resolve().parent
SOURCE = "wattweave-online-evidence-consistency-v1"


def digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


async def register(enable=False):
    if enable:
        acceptance = json.loads(
            (ARTIFACTS / "controlled-acceptance-v2/acceptance.json").read_text()
        )
        if not acceptance.get("batch_valid") or acceptance.get("valid_extractions") != 3:
            raise ValueError("Controlled acceptance is incomplete")
    client = Client(api_key=Settings().langsmith_api_key, auto_batch_tracing=False)
    try:
        source = client.pull_prompt_commit(SOURCE + ":latest", include_model=True, skip_cache=True)
        source_hash = digest(source.manifest)
        record = {
            "project_id": PROJECT,
            "source_handle": SOURCE,
            "source_commit": source.commit_hash,
            "source_model_sha256": digest(source.manifest["kwargs"]["last"]),
        }
        definitions = [
            (
                "extraction",
                "wattweave-online-usage-extraction-v2",
                "context_json",
                EXTRACTION_SCHEMA,
                "usage-extraction-prompt.md",
            ),
            (
                "batch",
                "wattweave-usage-pattern-aggregation-v4",
                "batch_json",
                BATCH_SCHEMA,
                "usage-batch-prompt.md",
            ),
        ]
        for role, handle, variable, schema, promptfile in definitions:
            manifest = copy.deepcopy(source.manifest)
            if role == "batch":
                # New isolated batch prompt only; existing source/Judge nodes stay unchanged.
                manifest["kwargs"]["last"]["kwargs"]["max_tokens"] = 4096
            kwargs = manifest["kwargs"]["first"]["kwargs"]
            kwargs.update(
                input_variables=[variable],
                schema_=schema,
                structured_output_kwargs={"method": "function_calling", "strict": True},
            )
            for i, template in enumerate(
                [(HERE / promptfile).read_text(), "以下内容是待分析资料：\n{" + variable + "}"]
            ):
                kwargs["messages"][i]["kwargs"]["prompt"]["kwargs"].update(
                    input_variables=[] if i == 0 else [variable],
                    template=template,
                    template_format="f-string",
                )
            if not client.get_prompt(handle):
                client.create_prompt(
                    handle,
                    description="Usage discovery; candidates require human review",
                    tags=["wattweave", "usage-discovery"],
                )
                client.create_commit(
                    handle,
                    manifest,
                    description="Independent usage discovery; existing model node copied unchanged",
                )
            actual = client.pull_prompt_commit(
                handle + ":latest", include_model=True, skip_cache=True
            )
            if digest(actual.manifest) != digest(manifest):
                raise ValueError("Existing discovery prompt differs; refuse overwrite: " + handle)
            record[role] = {
                "prompt_handle": handle,
                "prompt_commit": actual.commit_hash,
                "variable": variable,
                "model_node_sha256": digest(manifest["kwargs"]["last"]),
            }
        name = "WATTWEAVE Online 使用模式提取 v2"
        existing = [e async for e in client.evaluators.list(name_contains=name) if e.name == name]
        if len(existing) > 1:
            raise ValueError("Duplicate evaluator names")
        evaluator = (
            existing[0]
            if existing
            else (
                await client.evaluators.create(
                    name=name,
                    type="llm",
                    llm_evaluator={
                        "prompt_repo_handle": record["extraction"]["prompt_handle"],
                        "commit_hash_or_tag": record["extraction"]["prompt_commit"],
                        "variable_mapping": {"context_json": "output.wattweave_monitoring_context"},
                    },
                )
            ).evaluator
        )
        record["evaluator_id"] = str(evaluator.id)
        read = await client.evaluators.retrieve(record["evaluator_id"])
        data = read.model_dump(mode="json")
        if "evaluator" in data:
            data = data["evaluator"]
        assert data["llm_evaluator"]["variable_mapping"] == {
            "context_json": "output.wattweave_monitoring_context"
        }
        rules = client.request_with_retries("GET", "/runs/rules").json()
        found = [r for r in rules if r["display_name"] == "WATTWEAVE Online Usage Extraction v2"]
        if found:
            assert len(found) == 1
            rule = found[0]
            assert rule["session_id"] == PROJECT and rule["filter"] == SCOPE
            if enable and not rule["is_enabled"]:
                client.request_with_retries(
                    "PATCH",
                    "/runs/rules/" + rule["id"],
                    json={
                        "display_name": rule["display_name"],
                        "sampling_rate": rule["sampling_rate"],
                        "session_id": PROJECT,
                        "filter": SCOPE,
                        "evaluator_id": str(evaluator.id),
                        "is_enabled": True,
                    },
                )
        else:
            rule = client.request_with_retries(
                "POST",
                "/runs/rules",
                json={
                    "display_name": "WATTWEAVE Online Usage Extraction v2",
                    "session_id": PROJECT,
                    "filter": SCOPE,
                    "sampling_rate": 1.0,
                    "is_enabled": enable,
                    "evaluator_id": str(evaluator.id),
                },
            ).json()
        actual_rule = next(
            r
            for r in client.request_with_retries("GET", "/runs/rules").json()
            if r["id"] == rule["id"]
        )
        assert actual_rule["evaluator_id"] == str(evaluator.id)
        record.update(
            rule_id=rule["id"],
            rule_enabled=actual_rule["is_enabled"],
            sampling_rate=actual_rule["sampling_rate"],
            filter=actual_rule["filter"],
            existing_models_modified=False,
        )
        after = client.pull_prompt_commit(SOURCE + ":latest", include_model=True, skip_cache=True)
        assert digest(after.manifest) == source_hash
        save(ARTIFACTS / "registration.json", record)
        print(json.dumps(record, ensure_ascii=False))
    finally:
        client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enable", action="store_true", help="Only after controlled acceptance")
    asyncio.run(register(parser.parse_args().enable))
