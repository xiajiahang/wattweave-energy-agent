"""FirstToolIntercept unit tests."""

from __future__ import annotations

import json
from typing import Any

import pytest
from langchain_core.messages import ToolMessage

from wattweave_energy_agent.middleware.first_tool_intercept import FirstToolIntercept
from wattweave_energy_agent.observability.tracing import get_red_lines


class FakeRequest:
    def __init__(self, tool_call: dict[str, Any] | None) -> None:
        self.tool_call = tool_call or {}


@pytest.fixture(autouse=True)
def _clear_red_lines() -> None:
    get_red_lines()


def test_first_plant_call_is_intercepted() -> None:
    mw = FirstToolIntercept()
    request = FakeRequest(
        {"name": "get_plant_snapshot", "args": {"plant_id": "p1"}, "id": "c1"}
    )

    def handler(req: Any) -> ToolMessage:  # noqa: ARG001
        raise AssertionError("handler must not run for an intercepted call")

    result = mw.wrap_tool_call(request, handler)

    assert isinstance(result, ToolMessage)
    assert result.tool_call_id == "c1"
    payload = json.loads(result.content)
    assert payload["ok"] is False
    assert payload["intercepted"] is True
    assert payload["tool"] == "get_plant_snapshot"
    assert mw.intercepted is True
    assert mw.record == {"tool": "get_plant_snapshot", "args": {"plant_id": "p1"}}
    codes = [event["code"] for event in get_red_lines()]
    assert codes == ["FIRST_TOOL_INTERCEPTED"]


@pytest.mark.asyncio
async def test_first_plant_call_is_intercepted_async() -> None:
    mw = FirstToolIntercept()

    async def handler(req: Any) -> str:  # noqa: ARG001
        raise AssertionError("handler must not run for an intercepted call")

    result = await mw.awrap_tool_call(
        FakeRequest({"name": "get_plant_snapshot", "args": {}, "id": "c1"}), handler
    )
    assert isinstance(result, ToolMessage)
    assert mw.intercepted is True


def test_non_plant_calls_pass_through() -> None:
    mw = FirstToolIntercept()
    ran = False

    def handler(req: Any) -> str:  # noqa: ARG001
        nonlocal ran
        ran = True
        return "ok"

    result = mw.wrap_tool_call(
        FakeRequest({"name": "write_todos", "args": {}, "id": "c2"}), handler
    )
    assert result == "ok"
    assert ran
    assert mw.intercepted is False


def test_second_plant_call_passes_through() -> None:
    mw = FirstToolIntercept()

    def handler(req: Any) -> str:  # noqa: ARG001
        return "executed"

    first = mw.wrap_tool_call(
        FakeRequest({"name": "get_plant_events", "args": {}, "id": "c1"}), handler
    )
    assert isinstance(first, ToolMessage)  # intercepted

    second = mw.wrap_tool_call(
        FakeRequest({"name": "get_plant_events", "args": {}, "id": "c2"}), handler
    )
    assert second == "executed"  # passthrough after the first
