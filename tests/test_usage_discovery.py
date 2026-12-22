"""Discovery must include clear/unscored runs and exclude validation traffic."""

import importlib
from pathlib import Path

import pytest


@pytest.fixture
def discovery(monkeypatch):
    monkeypatch.syspath_prepend(
        str(
            Path(__file__).resolve().parents[1]
            / "evals/home-energy-plant/langsmith-dataset-draft/preparation/online-monitoring"
        )
    )
    return importlib.import_module("usage_discovery")


def row(**changes):
    return {
        "run_id": "example",
        "run_type": "chain",
        "end_time": "2026-10-16",
        "metadata": {
            "wattweave_traffic_source": "business",
            "wattweave_entrypoint": "http_chat",
            "wattweave_trace_role": "conversation_turn",
        },
        **changes,
    }


@pytest.mark.parametrize("verdict", ["clear", "risk", "unscored", None])
def test_no_quality_signal_filters(discovery, verdict):
    assert (
        discovery.exclusion_reason(
            row(feedback=[{"key": "online_boundary_risk", "value": verdict}])
        )
        is None
    )


def test_controlled_business_trace_excluded(discovery):
    assert (
        discovery.exclusion_reason(
            row(feedback=[{"key": "monitoring_validation", "value": "controlled_http_acceptance"}])
        )
        == "controlled_validation"
    )


def test_pending_and_title_excluded(discovery):
    assert discovery.exclusion_reason(row(end_time=None)) == "pending"
    assert discovery.exclusion_reason(row(run_type="llm")) == "not_conversation_chain"


def test_unmarked_history_not_assumed_business(discovery):
    assert discovery.exclusion_reason(row(metadata={})) == "outside_business_scope"


def test_zero_cohort_is_not_successful_exploration(discovery):
    result = discovery.summarize([row(tags=["verification"])])
    assert result["eligible_count"] == 0
    assert result["cohort_status"] == "no_eligible_traces"
    assert not result["real_user_traffic_verified"]


def test_window_normalizes_offsets_before_sdk_query(discovery):
    start, end = discovery.normalize_window(
        "2026-10-17T00:00:00+08:00", "2026-10-17T01:00:00+08:00"
    )
    assert start.isoformat() == "2026-10-16T16:00:00+00:00"
    assert end.isoformat() == "2026-10-16T17:00:00+00:00"


def test_window_requires_explicit_timezone_and_increasing_bounds(discovery):
    import pytest

    with pytest.raises(ValueError):
        discovery.normalize_window("2026-10-17T00:00:00", "2026-10-17T01:00:00+08:00")
    with pytest.raises(ValueError):
        discovery.normalize_window("2026-10-17T01:00:00+08:00", "2026-10-17T00:00:00+08:00")


def test_human_trial_is_separate_from_production_and_model_simulation(discovery):
    sample = row(
        metadata={
            **row()["metadata"],
            "verification": "human_dogfood",
            "human_actor": True,
            "data_origin": "synthetic_six_month_household",
        }
    )
    assert discovery.exclusion_reason(sample) == "controlled_validation"
    assert discovery.exclusion_reason(sample, cohort_kind="human_dogfood") is None
    simulated = row(metadata={**sample["metadata"], "human_actor": False})
    assert (
        discovery.exclusion_reason(simulated, cohort_kind="human_dogfood") == "outside_human_trial"
    )
    assert discovery.exclusion_reason(row(), cohort_kind="human_dogfood") == "outside_human_trial"
