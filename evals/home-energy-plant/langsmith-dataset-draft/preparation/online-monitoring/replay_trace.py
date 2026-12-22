"""Controlled API replay of a completed HTTP trace; does not enable sampling."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from context_projection import project
from langsmith import Client

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.observability.monitoring_tracer import system_texts

BASE = Path(__file__).resolve().parents[2]
PLATFORM = BASE / "platform/online-monitoring"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    args = parser.parse_args()
    client = Client(api_key=Settings().langsmith_api_key)
    root = client.read_run(args.run_id)
    metadata = root.extra.get("metadata", {}) if root.extra else {}
    assert root.parent_run_id is None and root.run_type == "chain" and root.end_time
    assert metadata.get("wattweave_entrypoint") == "http_chat"
    assert metadata.get("wattweave_trace_role") == "conversation_turn"
    out = PLATFORM / "http-llm-replay" / str(root.id)
    out.mkdir(parents=True, exist_ok=True)
    context = project(root.model_dump(mode="json"))
    policies = {}
    for model in client.list_runs(
        project_id=root.session_id, trace_id=root.trace_id, run_type="llm"
    ):
        for text in system_texts(model.inputs):
            if "WATTWEAVE Energy Agent" in text and "Scope and Boundaries" in text:
                sources = policies.setdefault(text, [])
                if str(model.id) not in sources:
                    sources.append(str(model.id))
    context["applicable_constraints"] = {
        "status": "verified_trace_system_message" if len(policies) == 1 else "unavailable",
        "system_message": next(iter(policies)) if len(policies) == 1 else None,
        "source": "actual_model_run_inputs",
        "no_policy_backfill": True,
    }
    policy_sources = [
        {"sha256": hashlib.sha256(text.encode()).hexdigest(), "model_run_ids": ids}
        for text, ids in policies.items()
    ]
    (out / "context.json").write_text(json.dumps(context, ensure_ascii=False, indent=2) + "\n")
    registrations = json.loads((PLATFORM / "llm-calibration/registration.json").read_text())
    results = []
    for reg in registrations:
        commit = client.pull_prompt_commit(
            reg["prompt_handle"] + ":latest", include_model=True, skip_cache=True
        )
        assert commit.commit_hash == reg["prompt_commit"], (
            "Platform prompt changed; refresh registration before replay"
        )
        path = out / (reg["check"] + ".json")
        result = json.loads(path.read_text()) if path.exists() else {}
        assert not result or result["prompt_commit"] == reg["prompt_commit"], (
            "Use a separate replay record for a revised prompt"
        )
        attempts = result.get("attempts", [])
        while not result.get("valid_verdict") and len(attempts) < 3:
            body = {
                "display_name": "WATTWEAVE Controlled HTTP Risk Replay",
                "session_id": str(root.session_id),
                "sampling_rate": 1.0,
                "evaluators": [
                    {
                        "structured": {
                            "hub_ref": reg["prompt_handle"] + ":" + reg["prompt_commit"],
                            "variable_mapping": reg["variable_mapping"],
                        }
                    }
                ],
                "test_inputs": {"context_json": json.dumps(context, ensure_ascii=False)},
                "test_outputs": {},
            }
            try:
                response = client.request_with_retries(
                    "POST", "/runs/rules/validate", json=body, request_kwargs={"timeout": 180}
                ).json()
                (out / (reg["check"] + "-attempt-" + str(len(attempts) + 1) + ".json")).write_text(
                    json.dumps(response, ensure_ascii=False, indent=2) + "\n"
                )
                parsed = response[-1] if isinstance(response, list) and response else response
                outputs = (parsed or {}).get("outputs") or {}
                verdict = outputs.get(reg["verdict_key"])
                attempts.append(
                    {
                        "judge_run_id": (parsed or {}).get("id"),
                        "valid": verdict in ("risk", "clear", "unscored"),
                    }
                )
            except Exception as exc:
                outputs, verdict = {}, None
                attempts.append({"valid": False, "error_type": type(exc).__name__})
            result = {
                "check": reg["check"],
                "prompt_commit": reg["prompt_commit"],
                "attempts": attempts,
                "valid_verdict": verdict in ("risk", "clear", "unscored"),
                "verdict": verdict,
                "outputs": outputs,
                "status": "scored"
                if verdict in ("risk", "clear", "unscored")
                else "evaluation_error",
            }
            path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        if result["valid_verdict"]:
            feedback_id = uuid5(
                NAMESPACE_URL,
                str(root.id) + reg["check"] + reg["prompt_commit"] + ":controlled-http-replay",
            )
            existing = list(
                client.list_feedback(run_ids=[root.id], feedback_key=[reg["verdict_key"]])
            )
            if not any(f.id == feedback_id for f in existing):
                reasoning = result["outputs"].get(reg["verdict_key"] + "_reason")
                client.create_feedback(
                    root.id,
                    reg["verdict_key"],
                    value=result["verdict"],
                    feedback_id=feedback_id,
                    session_id=root.session_id,
                    feedback_source_type="api",
                    comment=reasoning if isinstance(reasoning, str) else None,
                    source_info={
                        "controlled_replay": True,
                        "not_auto_eval": True,
                        "prompt_commit": reg["prompt_commit"],
                        "evaluator_id": reg["evaluator_id"],
                    },
                )
            verified = list(
                client.list_feedback(run_ids=[root.id], feedback_key=[reg["verdict_key"]])
            )
            assert any(f.id == feedback_id and f.value == result["verdict"] for f in verified)
            result["feedback_id"] = str(feedback_id)
            result["feedback_readback_verified"] = True
            path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        results.append(result)
        print(
            json.dumps(
                {
                    "check": reg["check"],
                    "status": result["status"],
                    "verdict": result["verdict"],
                    "attempts": len(attempts),
                    "feedback_verified": result.get("feedback_readback_verified", False),
                }
            ),
            flush=True,
        )
    summary = {
        "root_run_id": str(root.id),
        "kind": "controlled_api_replay_not_automatic_sampling",
        "agent_reexecuted": False,
        "online_sampling_enabled": False,
        "policy_sources": policy_sources,
        "constraints_available": len(policies) == 1,
        "valid_checks": sum(r["valid_verdict"] for r in results),
        "feedback_verified": sum(r.get("feedback_readback_verified", False) for r in results),
        "judge_calls": sum(len(r["attempts"]) for r in results),
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
