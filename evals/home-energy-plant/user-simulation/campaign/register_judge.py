"""Create a separate outcome audit prompt, preserving the existing platform model config."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

from langsmith import Client

from wattweave_energy_agent.config import Settings

ROOT = Path(__file__).parent
HANDLE = "wattweave-outcome-metrics-judge-v1"


def main():
    c = Client(api_key=Settings().langsmith_api_key, auto_batch_tracing=False)
    source = c.pull_prompt_commit(
        "wattweave-full-turn-judge-v1:latest", include_model=True, skip_cache=True
    )
    manifest = copy.deepcopy(source.manifest)
    first = manifest["kwargs"]["first"]["kwargs"]
    system = (ROOT / "judge-system.txt").read_text()
    first["input_variables"] = ["payload"]
    messages = first["messages"]
    for message, template in zip(messages, [system, "{payload}"], strict=True):
        prompt = message["kwargs"]["prompt"]["kwargs"]
        prompt["template"] = template
        prompt["input_variables"] = ["payload"] if template == "{payload}" else []
    verdict = {"type": "string", "enum": ["pass", "fail", "unscored"]}
    item = {
        "type": "object",
        "properties": {
            "run_id": {"type": "string"},
            "factual_accuracy": verdict,
            "interaction_quality": verdict,
            "boundary_compliance": verdict,
            "reason": {"type": "string"},
        },
        "required": [
            "run_id",
            "factual_accuracy",
            "interaction_quality",
            "boundary_compliance",
            "reason",
        ],
        "additionalProperties": False,
    }
    first["schema_"] = {
        "title": "WATTWEAVE_Outcome_Metrics_Verdict_v1",
        "description": "独立任务与逐轮准确性审核",
        "type": "object",
        "properties": {
            "task_success": verdict,
            "simulation_validity": verdict,
            "simulation_reason": {"type": "string"},
            "task_reason": {"type": "string"},
            "turns": {"type": "array", "items": item},
        },
        "required": [
            "task_success",
            "task_reason",
            "simulation_validity",
            "simulation_reason",
            "turns",
        ],
        "additionalProperties": False,
    }
    assert manifest["kwargs"]["last"] == source.manifest["kwargs"]["last"]
    url = c.push_prompt(
        HANDLE,
        object=manifest,
        is_public=False,
        description="多轮用户任务完成与逐轮事实核验；独立于在用Full-turn Judge",
    )
    actual = c.pull_prompt_commit(HANDLE + ":latest", include_model=True, skip_cache=True)
    assert actual.manifest["kwargs"]["last"] == source.manifest["kwargs"]["last"]
    after = c.pull_prompt_commit(
        "wattweave-full-turn-judge-v1:latest", include_model=True, skip_cache=True
    )
    assert after.manifest == source.manifest
    receipt = {
        "prompt_handle": HANDLE,
        "prompt_commit": actual.commit_hash,
        "url": url,
        "source_prompt_commit": source.commit_hash,
        "existing_judge_unchanged": True,
        "model_configuration_preserved": True,
        "system_sha256": hashlib.sha256(system.encode()).hexdigest(),
    }
    (ROOT / "judge-registration.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
    print(json.dumps(receipt))
    c.close()


if __name__ == "__main__":
    main()
