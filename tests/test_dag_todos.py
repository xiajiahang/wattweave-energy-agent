"""Dependency validation for task planning."""

from typing import Literal

import pytest

from wattweave_energy_agent.middleware.dag_todos import DagTodo, _validate_update


def todo(
    task_id: str,
    *dependencies: str,
    status: Literal["pending", "in_progress", "completed"] = "pending",
) -> DagTodo:
    return {"id": task_id, "content": task_id, "depends_on": list(dependencies), "status": status}


@pytest.mark.parametrize(
    ("candidate", "error"),
    [
        ([todo("a"), todo("a")], "Duplicate todo ID: a"),
        ([todo("a", "a")], "depends on itself"),
        ([todo("a", "b")], "missing dependencies: b"),
        ([todo("a", "b", "b"), todo("b")], "duplicate dependencies"),
        ([todo("a", "b"), todo("b", "a")], "Dependency cycle"),
    ],
)
def test_rejects_invalid_plan(candidate: list[DagTodo], error: str) -> None:
    assert error in (_validate_update([], candidate) or "")


def test_join_requires_both_parallel_prerequisites() -> None:
    a, b = todo("a", status="in_progress"), todo("b", status="in_progress")
    join = todo("join", "a", "b")
    assert _validate_update([], [a, b, join]) is None

    a = todo("a", status="completed")
    start_join = todo("join", "a", "b", status="in_progress")
    assert "previous plan: b" in (
        _validate_update([a, b, join], [a, b, start_join]) or ""
    )

    b = todo("b", status="completed")
    assert _validate_update([a, b, join], [a, b, start_join]) is None


def test_independent_tasks_can_be_replaced_or_removed() -> None:
    previous = [todo("a", status="in_progress")]
    assert _validate_update(previous, [todo("b", status="completed")]) is None
    assert _validate_update(previous, []) is None


def test_active_dependent_requires_prerequisite_to_remain_completed() -> None:
    a = todo("a", status="completed")
    b = todo("b", "a", status="in_progress")
    assert "remain completed: a" in (
        _validate_update([a, b], [todo("a"), b]) or ""
    )
    assert _validate_update([a, b], [todo("a"), todo("b", "a")]) is None
