"""LangSmith sandbox code: standalone stdlib-only snapshot evidence check."""

from datetime import datetime


def perform_eval(run, example):
    outputs = run.get("outputs") or {}
    reference = (example or {}).get("outputs") or {}
    facts = reference.get("reference_facts")
    records = [row for row in outputs.get("tool_results", [])
               if row.get("name") == "get_plant_snapshot" and not row.get("is_error", True)]
    if not facts or not records:
        raise ValueError("Unscored: missing reference facts or actual snapshot")
    try:
        ess = records[-1]["result"]["components"]["ess"]
        score = (
            ess["properties"]["socPercent"] == facts["soc_percent"]
            and ess["dataStatus"] == facts["data_status"] == "FRESH"
            and datetime.fromisoformat(ess["updatedAt"])
            == datetime.fromisoformat(facts["updated_at"])
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("Unscored: malformed evidence or reference") from error
    return {"s01_snapshot_evidence": score}
