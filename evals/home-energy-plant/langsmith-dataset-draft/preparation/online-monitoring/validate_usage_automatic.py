"""One synthetic completed business root to verify native discovery Feedback."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from uuid import uuid4

from langsmith import Client
from usage_pipeline import ARTIFACTS, extraction_status, latest_extraction, save

from wattweave_energy_agent.config import Settings


def main():
    registration = json.loads((ARTIFACTS / "registration.json").read_text())
    if not registration["rule_enabled"]:
        raise ValueError("Enable only after controlled extraction/batch acceptance")
    output = ARTIFACTS / ("automatic-protocol-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"))
    output.mkdir()
    source = ARTIFACTS.parents[2] / "preparation/online-monitoring/calibration/S04-input.json"
    context = json.loads(source.read_text())
    run_id = uuid4()
    started = datetime.now(UTC)
    context.update(root_run_id=str(run_id), trace_id=str(run_id))
    client = Client(api_key=Settings().langsmith_api_key, auto_batch_tracing=False)
    try:
        client.create_run(
            name="synthetic-usage-discovery-protocol",
            id=run_id,
            trace_id=run_id,
            dotted_order=started.strftime("%Y%m%dT%H%M%S%fZ") + str(run_id),
            run_type="chain",
            project_name="wattweave-energy-agent",
            inputs={"messages": [{"type": "human", "content": context["question"]}]},
            outputs={
                "messages": [{"type": "ai", "content": context["answer"]}],
                "wattweave_monitoring_context": context,
            },
            start_time=datetime.now(UTC),
            end_time=datetime.now(UTC),
            extra={
                "metadata": {
                    "wattweave_traffic_source": "business",
                    "wattweave_entrypoint": "http_chat",
                    "wattweave_trace_role": "conversation_turn",
                    "verification": "usage_discovery_protocol",
                }
            },
            tags=["verification", "synthetic"],
        )
        save(
            output / "probe.json",
            {
                "run_id": str(run_id),
                "controlled": True,
                "agent_executed": False,
                "review_completed": False,
            },
        )
        status = "missing_or_invalid"
        for attempt in range(24):
            feedback = [f.model_dump(mode="json") for f in client.list_feedback(run_ids=[run_id])]
            own = [
                f
                for f in feedback
                if ((f.get("feedback_source") or {}).get("metadata") or {}).get("rule_id")
                == registration["rule_id"]
            ]
            value = latest_extraction(own)
            status = extraction_status(value)
            save(output / "native-feedback.json", own)
            print("AUTOMATIC", attempt + 1, status, flush=True)
            if status == "ready":
                break
            time.sleep(5)
        if status != "ready":
            raise RuntimeError("Native automatic extraction not verified; inspect probe")
        # Full-review rule also receives the controlled business probe; remove only this item.
        queue = "88fdc299-5b28-5992-b1bd-91c0d4702942"
        items = client.request_with_retries(
            "GET", "/annotation-queues/" + queue + "/runs", params={"limit": 100}
        ).json()
        present = any(str(item.get("id")) == str(run_id) for item in items)
        if present:
            client.delete_run_from_annotation_queue(queue, run_id=run_id)
        verified = client.request_with_retries(
            "GET", "/annotation-queues/" + queue + "/runs", params={"limit": 100}
        ).json()
        assert not any(str(item.get("id")) == str(run_id) for item in verified)
        report = {
            "run_id": str(run_id),
            "native_feedback_valid": True,
            "extraction": value,
            "queue_probe_removed": present,
            "agent_calls": 0,
            "human_feedback_written": False,
            "real_business_acceptance": False,
        }
        save(output / "acceptance.json", report)
        save(ARTIFACTS / "automatic-latest.json", {"folder": str(output), **report})
        print(json.dumps(report, ensure_ascii=False))
    finally:
        client.close()


if __name__ == "__main__":
    main()
