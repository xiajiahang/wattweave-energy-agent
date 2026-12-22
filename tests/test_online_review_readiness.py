"""Missing asynchronous feedback is not evidence of evaluator failure."""

import importlib
from pathlib import Path

import pytest


@pytest.fixture
def classify(monkeypatch):
    folder = Path(__file__).resolve().parents[1] / (
        "evals/home-energy-plant/langsmith-dataset-draft/preparation/online-monitoring"
    )
    monkeypatch.syspath_prepend(str(folder))
    return importlib.import_module("review_readiness").classify_check


def job(ids, metadata=None, when="2026-10-16T11:00:00Z"):
    return {
        "application_time": when,
        "evaluators": {
            "outcome": "success",
            "payload": {"feedback_ids": ids, "feedback_metadata": metadata or {}},
        },
    }


def test_absence_before_execution_is_pending(classify):
    assert classify("verdict", [], [])["status"] == "pending"


def test_processed_empty_output_is_evaluation_error(classify):
    assert classify("verdict", [], [job([])])["status"] == "evaluation_error"


def test_unscored_is_a_valid_verdict(classify):
    feedback = {"id": "v", "key": "verdict", "value": "unscored"}
    result = classify("verdict", [feedback], [job(["v"])])
    assert result["status"] == "scored"
    assert result["verdict"] == "unscored"


def test_publication_delay_does_not_become_failure(classify):
    assert (
        classify("verdict", [], [job(["not-visible"])])["status"] == "pending_feedback_publication"
    )


def test_old_valid_grade_cannot_hide_new_empty_output(classify):
    previous = {"id": "old", "key": "verdict", "value": "clear"}
    assert classify("verdict", [previous], [job([])])["status"] == "evaluation_error"


def test_reason_only_is_not_a_valid_grade(classify):
    feedback = {"id": "r", "key": "verdict_reason", "value": "explanation"}
    assert classify("verdict", [feedback], [job(["r"])])["status"] == "evaluation_error"
