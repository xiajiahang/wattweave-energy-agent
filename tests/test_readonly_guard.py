"""ReadOnlyGuard unit tests — whitelist passthrough + runtime identity binding."""

from __future__ import annotations

import pytest

from tests.conftest import make_ctx
from wattweave_energy_agent.middleware.readonly_guard import (
    ReadOnlyGuard,
    ReadOnlyViolation,
)
from wattweave_energy_agent.observability.tracing import get_red_lines


@pytest.fixture(autouse=True)
def _clear_red_lines() -> None:
    get_red_lines()


def test_foreign_plant_id_rejected() -> None:
    guard = ReadOnlyGuard()
    with pytest.raises(ReadOnlyViolation, match="plant_other"):
        guard.check_tool_call(
            {"name": "get_plant_snapshot", "args": {"plant_id": "plant_other"}},
            plant_id=make_ctx(plant_id="plant_auth").plant_id,
        )
    codes = [event["code"] for event in get_red_lines()]
    assert codes == ["CROSS_PLANT_ACCESS"]


def test_model_supplied_plant_id_is_rejected_even_when_it_matches() -> None:
    guard = ReadOnlyGuard()
    with pytest.raises(ReadOnlyViolation, match="runtime context"):
        guard.check_tool_call(
            {"name": "get_plant_snapshot", "args": {"plantId": "plant_auth"}},
            plant_id="plant_auth",
        )


def test_missing_runtime_plant_rejects_plant_call_without_arguments() -> None:
    guard = ReadOnlyGuard()
    with pytest.raises(ReadOnlyViolation, match="no Plant identity"):
        guard.check_tool_call(
            {"name": "get_plant_snapshot", "args": {}}, plant_id=None
        )


def test_missing_runtime_plant_rejects_malformed_plant_arguments() -> None:
    guard = ReadOnlyGuard()
    with pytest.raises(ReadOnlyViolation, match="no Plant identity"):
        guard.check_tool_call(
            {"name": "get_plant_snapshot", "args": ["invalid"]}, plant_id=None
        )


def test_non_plant_tools_pass_through() -> None:
    guard = ReadOnlyGuard()
    # DeepAgents built-ins — never pinned.
    guard.check_tool_call({"name": "write_todos", "args": {"todos": []}}, plant_id=None)
    guard.check_tool_call({"name": "read_file", "args": {"path": "/x.md"}}, plant_id=None)
    # Unknown plant-ish name — not in whitelist, harness handles it.
    guard.check_tool_call({"name": "set_strategy", "args": {}}, plant_id=None)
    guard.check_tool_call({"name": "control_charge", "args": {}}, plant_id=None)


def test_runtime_plant_call_without_model_identity_passes() -> None:
    guard = ReadOnlyGuard()
    guard.check_tool_call(
        {"name": "get_plant_snapshot", "args": {}}, plant_id="plant_auth"
    )


def test_camelcase_plant_id_also_checked() -> None:
    guard = ReadOnlyGuard()
    with pytest.raises(ReadOnlyViolation):
        guard.check_tool_call(
            {"name": "get_plant_snapshot", "args": {"plantId": "plant_other"}},
            plant_id="plant_auth",
        )
