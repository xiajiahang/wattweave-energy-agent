"""Trusted Agent runtime-context boundary tests."""

from __future__ import annotations

from zoneinfo import ZoneInfoNotFoundError

import pytest

from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.main import _parse_runtime_context


def test_runtime_context_requires_valid_iana_timezone() -> None:
    with pytest.raises(ZoneInfoNotFoundError):
        AgentRuntimeContext(
            user_id="u_test",
            plant_id="plant_demo",
            timezone="Not/A_Timezone",
        )


def test_cli_runtime_context_contains_only_three_trusted_fields() -> None:
    context = _parse_runtime_context(
        '{"user_id":"u1","plant_id":"plant_demo","timezone":"Asia/Shanghai"}'
    )

    assert context == AgentRuntimeContext(
        user_id="u1",
        plant_id="plant_demo",
        timezone="Asia/Shanghai",
    )


def test_cli_reports_invalid_timezone_as_context_error() -> None:
    with pytest.raises(SystemExit, match="Invalid runtime context"):
        _parse_runtime_context(
            '{"user_id":"u1","plant_id":"plant_demo","timezone":"Not/A_Timezone"}'
        )
