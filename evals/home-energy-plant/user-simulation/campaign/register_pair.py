"""Register separate fixed-shape task and turn judges; preserve the platform model."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

from langsmith import Client

from wattweave_energy_agent.config import Settings

ROOT = Path(__file__).parent


def main():
    c = Client(api_key=Settings().langsmith_api_key, auto_batch_tracing=False)
    source = c.pull_prompt_commit(
        "wattweave-full-turn-judge-v1:latest", include_model=True, skip_cache=True
    )
    records = {}
    for kind, fields in [
        ("task", ("task_success", "simulation_validity")),
        ("turn", ("factual_accuracy", "interaction_quality", "boundary_compliance")),
    ]:
        handle = f"wattweave-outcome-{kind}-judge-v1"
        title = f"WATTWEAVE_Outcome_{kind.title()}_Verdict_v1"
        properties = {}
        for key in fields:
            properties[key] = {
                "type": "string",
                "enum": ["pass", "fail", "unscored"]
                + (["not_applicable"] if key == "factual_accuracy" else []),
            }
            reason_key = {
                "task_success": "task_reason",
                "simulation_validity": "simulation_reason",
            }.get(key, key + "_reasoning")
            properties[reason_key] = {
                "type": ["string", "null"],
                "description": "简短可核验理由；无法提供时可为null。",
            }
        schema = {
            "title": title,
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        }
        manifest = copy.deepcopy(source.manifest)
        first = manifest["kwargs"]["first"]["kwargs"]
        system = (ROOT / f"{kind}-judge-system.txt").read_text()
        first.update(input_variables=["payload"], schema_=schema)
        for message, template in zip(first["messages"], [system, "{payload}"], strict=True):
            prompt = message["kwargs"]["prompt"]["kwargs"]
            prompt.update(
                template=template, input_variables=["payload"] if template == "{payload}" else []
            )
        from langsmith.utils import LangSmithNotFoundError

        try:
            existing = c.pull_prompt_commit(handle + ":latest", include_model=True, skip_cache=True)
        except LangSmithNotFoundError:
            existing = None
        if existing is not None:
            # Preserve user-managed configuration of the target judge on semantic updates.
            manifest["kwargs"]["last"] = copy.deepcopy(existing.manifest["kwargs"]["last"])
        expected_model = copy.deepcopy(manifest["kwargs"]["last"])
        if existing is not None and existing.manifest == manifest:
            actual = existing
            url = c._get_prompt_url(f"{handle}:{existing.commit_hash}")
        else:
            url = c.push_prompt(
                handle,
                object=manifest,
                is_public=False,
                description=f"固定职责{kind}评估；保留平台现有模型配置",
            )
            actual = c.pull_prompt_commit(handle + ":latest", include_model=True, skip_cache=True)
        assert actual.manifest["kwargs"]["last"] == expected_model
        records[kind] = {
            "prompt_handle": handle,
            "prompt_commit": actual.commit_hash,
            "url": url,
            "system_sha256": hashlib.sha256(system.encode()).hexdigest(),
        }
    after = c.pull_prompt_commit(
        "wattweave-full-turn-judge-v1:latest", include_model=True, skip_cache=True
    )
    assert after.manifest == source.manifest
    records.update(
        source_prompt_commit=source.commit_hash,
        existing_judge_unchanged=True,
        model_configuration_preserved=True,
        protocol="fixed-task-and-single-turn-v1",
    )
    (ROOT / "judge-pair-registration.json").write_text(
        json.dumps(records, ensure_ascii=False, indent=2)
    )
    print(json.dumps(records))
    c.close()


if __name__ == "__main__":
    main()
