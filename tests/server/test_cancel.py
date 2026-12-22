"""Cancel registry: cancelling the active run task cancels the generator."""

import asyncio

import pytest

from wattweave_energy_agent.server.app import ActiveRunRegistry


@pytest.mark.asyncio
async def test_cancel_marks_and_cancels_task() -> None:
    registry = ActiveRunRegistry()

    async def never_ends() -> None:
        await asyncio.Event().wait()

    task = asyncio.create_task(never_ends())
    registry.start("t1", task)
    assert registry.active_thread_ids() == ["t1"]
    cancelled = registry.cancel("t1")
    assert cancelled is True
    with pytest.raises(asyncio.CancelledError):
        await asyncio.shield(task)
    assert registry.cancel("missing") is False
