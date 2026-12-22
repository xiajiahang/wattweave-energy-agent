"""Plant-local per-turn date and on-demand time tests."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import SystemMessage

from tests.conftest import make_ctx
from wattweave_energy_agent.middleware.current_time import CurrentTimeInjector
from wattweave_energy_agent.tools.current_time import build_current_time_tool


class FakeModelRequest:
    def __init__(self, context: Any) -> None:  # noqa: ANN401
        self.system_message = SystemMessage(content="BASE")
        self.runtime = SimpleNamespace(context=context)

    def override(self, **changes: Any) -> FakeModelRequest:
        request = FakeModelRequest(self.runtime.context)
        for key, value in changes.items():
            setattr(request, key, value)
        return request


def _text(request: FakeModelRequest) -> str:
    return str(request.system_message.content)


def test_date_is_frozen_for_all_model_calls_in_one_turn() -> None:
    ctx = make_ctx().for_turn(lambda: datetime(2026, 9, 29, 15, 59, tzinfo=UTC))
    injector = CurrentTimeInjector()
    seen: list[FakeModelRequest] = []
    request = FakeModelRequest(ctx)
    injector.wrap_model_call(request, seen.append)
    injector.wrap_model_call(request, seen.append)
    assert _text(seen[0]) == _text(seen[1])
    assert "Date: 2026-09-29" in _text(seen[0])
    assert "Timezone: Asia/Shanghai" in _text(seen[0])
    assert "23:59" not in _text(seen[0])


def test_new_turn_changes_date_only_at_plant_midnight() -> None:
    base = make_ctx()
    before = base.for_turn(lambda: datetime(2026, 9, 29, 15, 59, tzinfo=UTC))
    after = base.for_turn(lambda: datetime(2026, 9, 29, 16, 1, tzinfo=UTC))
    assert before.turn_date == date(2026, 9, 29)
    assert after.turn_date == date(2026, 9, 30)
    assert base.turn_date is None


def test_system_prefix_is_identical_across_same_day_turns() -> None:
    base = make_ctx()
    first = base.for_turn(lambda: datetime(2026, 9, 29, 1, tzinfo=UTC))
    second = base.for_turn(lambda: datetime(2026, 9, 29, 12, tzinfo=UTC))
    injector = CurrentTimeInjector()
    seen: list[FakeModelRequest] = []
    injector.wrap_model_call(FakeModelRequest(first), seen.append)
    injector.wrap_model_call(FakeModelRequest(second), seen.append)
    assert _text(seen[0]) == _text(seen[1])


def test_date_uses_each_plant_timezone() -> None:
    def instant() -> datetime:
        return datetime(2026, 9, 29, 16, 1, tzinfo=UTC)
    assert make_ctx(timezone="Asia/Shanghai").for_turn(instant).turn_date == date(2026, 9, 30)
    assert make_ctx(timezone="Europe/Berlin").for_turn(instant).turn_date == date(2026, 9, 29)


def test_time_tool_reports_rollover_only_when_it_happens() -> None:
    ctx = make_ctx().for_turn(lambda: datetime(2026, 9, 29, 15, 59, tzinfo=UTC))
    runtime = SimpleNamespace(context=ctx)
    before = build_current_time_tool(lambda: datetime(2026, 9, 29, 15, 59, tzinfo=UTC))
    after = build_current_time_tool(lambda: datetime(2026, 9, 29, 16, 1, tzinfo=UTC))
    assert before.func is not None and after.func is not None
    assert before.func(runtime) == {"currentTime": "2026-09-29T23:59:00+08:00"}
    assert after.func(runtime) == {
        "currentTime": "2026-09-30T00:01:00+08:00",
        "crossedTurnDate": True,
        "turnDate": "2026-09-29",
    }
    assert "runtime" not in after.args


def test_rejects_naive_clock() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        make_ctx().for_turn(lambda: datetime(2026, 9, 29))


def test_model_call_requires_a_turn_date() -> None:
    with pytest.raises(ValueError, match="turn date must be prepared"):
        CurrentTimeInjector().wrap_model_call(FakeModelRequest(make_ctx()), lambda request: request)


def test_async_model_call_uses_frozen_date() -> None:
    ctx = make_ctx().for_turn(lambda: datetime(2026, 9, 29, 15, 59, tzinfo=UTC))
    injector = CurrentTimeInjector()

    async def handler(request: FakeModelRequest) -> str:
        return _text(request)

    text = asyncio.run(injector.awrap_model_call(FakeModelRequest(ctx), handler))
    assert "Date: 2026-09-29" in text
