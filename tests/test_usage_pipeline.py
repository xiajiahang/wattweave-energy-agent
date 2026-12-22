import importlib
from pathlib import Path

import pytest


@pytest.fixture
def pipeline(monkeypatch):
    monkeypatch.syspath_prepend(
        str(
            Path(__file__).resolve().parents[1]
            / "evals/home-energy-plant/langsmith-dataset-draft/preparation/online-monitoring"
        )
    )
    return importlib.import_module("usage_pipeline")


def extracted(goal="查当前电池 SOC"):
    return {
        "online_usage_status": "ready",
        "online_usage_goals": goal,
        "online_usage_variants": "",
        "online_usage_findings": "",
    }


def test_missing_extraction_is_not_no_finding(pipeline):
    assert pipeline.extraction_status(None) == "missing_or_invalid"
    assert pipeline.extraction_status(extracted()) == "ready"
    assert pipeline.extraction_status(extracted("")) == "missing_or_invalid"
    assert (
        pipeline.extraction_status({**extracted(""), "online_usage_status": "insufficient_context"})
        == "insufficient_context"
    )


def test_latest_incomplete_extraction_does_not_reuse_old_fields(pipeline):
    feedback = [
        {"key": k, "value": v, "created_at": "2026-10-16T00:00:00Z", "source_run_id": "old"}
        for k, v in extracted().items()
    ]
    feedback.append(
        {
            "key": "online_usage_status",
            "value": "ready",
            "created_at": "2026-10-17T00:00:00Z",
            "source_run_id": "new",
        }
    )
    assert pipeline.extraction_status(pipeline.latest_extraction(feedback)) == "missing_or_invalid"


def pattern(ids, **changes):
    return {
        "kind": "usage",
        "title": "电池状态查询",
        "description": "查询电池状态",
        "member_run_ids": ids,
        "representative_run_ids": ids[:1],
        "coverage_suggestion": "待人工核对 S01",
        "suggested_action": "观察",
        **changes,
    }


def test_statistics_are_unique_counts_with_explicit_denominators(pipeline):
    result = pipeline.finalize_patterns({"patterns": [pattern(["a", "a", "b"])]}, ["a", "b"], 3)
    assert result[0]["count"] == 2
    assert result[0]["eligible_turn_fraction"] == pytest.approx(2 / 3)
    assert result[0]["analyzed_turn_fraction"] == 1


def test_unknown_members_and_representatives_are_rejected(pipeline):
    with pytest.raises(ValueError):
        pipeline.finalize_patterns({"patterns": [pattern(["unknown"])]}, ["a"], 1)
    with pytest.raises(ValueError):
        pipeline.finalize_patterns(
            {"patterns": [pattern(["a"], representative_run_ids=["b"])]}, ["a"], 1
        )


def test_unassigned_usage_cannot_silently_disappear(pipeline):
    with pytest.raises(ValueError):
        pipeline.finalize_patterns({"patterns": [pattern(["a"])]}, ["a", "b"], 2)


def test_empty_cohort_does_not_generate_findings(pipeline):
    assert pipeline.finalize_patterns({"patterns": []}, [], 0) == []


def test_native_feedback_uses_run_metadata(pipeline):
    feedback = [
        {
            "key": k,
            "value": v,
            "created_at": "2026-10-17T00:00:00Z",
            "feedback_source": {"metadata": {"__run": {"run_id": "one"}}},
        }
        for k, v in extracted().items()
    ]
    assert pipeline.extraction_status(pipeline.latest_extraction(feedback)) == "ready"


def test_empty_batch_does_not_call_model(pipeline, tmp_path):
    class NoNetwork:
        def request_with_retries(self, *args, **kwargs):
            raise AssertionError("No model call expected")

    result = pipeline.aggregate(NoNetwork(), {"records": [], "eligible_count": 0}, {}, tmp_path)
    assert result["model_calls"] == 0


def test_duplicate_analyzed_ids_rejected(pipeline):
    with pytest.raises(ValueError):
        pipeline.finalize_patterns({"patterns": [pattern(["a"])]}, ["a", "a"], 2)


def test_controlled_collection_requires_explicit_mode(pipeline):
    from datetime import UTC, datetime
    from types import SimpleNamespace

    feedback = [
        {
            "id": key,
            "key": key,
            "value": value,
            "created_at": "2026-10-17T00:00:00Z",
            "feedback_source": {"metadata": {"rule_id": "rule", "__run": {"run_id": "model"}}},
        }
        for key, value in extracted().items()
    ]

    class Reader:
        def read_run(self, run_id):
            return SimpleNamespace(
                start_time=datetime(2026, 10, 17, tzinfo=UTC),
                end_time=True,
                parent_run_id=None,
                session_id="project",
                run_type="chain",
                extra={
                    "metadata": {
                        "wattweave_traffic_source": "business",
                        "wattweave_entrypoint": "http_chat",
                        "wattweave_trace_role": "conversation_turn",
                        "verification": "protocol",
                    }
                },
                tags=["verification"],
            )

        def list_feedback(self, **kwargs):
            return [SimpleNamespace(model_dump=lambda mode, f=f: f) for f in feedback]

        def list_examples(self, **kwargs):
            return []

        def get_run_url(self, **kwargs):
            return "https://example.test/trace"

    cohort = {
        "project_id": "project",
        "eligible_run_ids": ["a"],
        "window_start": "2026-10-16T00:00:00+00:00",
        "window_end": "2026-10-18T00:00:00+00:00",
    }
    registration = {
        "project_id": "project",
        "rule_id": "rule",
        "extraction": {"prompt_commit": "commit"},
    }
    assert pipeline.collect(Reader(), cohort, registration)["eligible_count"] == 0
    controlled = pipeline.collect(Reader(), cohort, registration, controlled_validation=True)
    assert controlled["source_kind"] == "controlled_validation"
    assert controlled["records"][0]["extraction_execution_id"] == "model"
    assert controlled["records"][0]["status"] == "ready"
    assert len(controlled["records"][0]["extraction_feedback_ids"]) == 4

    class HumanReader(Reader):
        def read_run(self, run_id):
            run = super().read_run(run_id)
            run.extra["metadata"].update(
                verification="human_dogfood",
                human_actor=True,
                data_origin="synthetic_six_month_household",
            )
            run.tags = []
            return run

    human_cohort = {**cohort, "source_kind": "human_dogfood"}
    human = pipeline.collect(HumanReader(), human_cohort, registration)
    assert human["eligible_count"] == 1
    assert human["source_kind"] == "human_dogfood"
    assert pipeline.collect(HumanReader(), cohort, registration)["eligible_count"] == 0
    with pytest.raises(ValueError, match="cannot be mixed"):
        pipeline.collect(HumanReader(), human_cohort, registration, controlled_validation=True)
