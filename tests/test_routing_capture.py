"""RoutingCapture unit tests."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.messages import AIMessage

from wattweave_energy_agent.middleware.routing_capture import RoutingCapture
from wattweave_energy_agent.observability.tracing import get_red_lines

VALID = (
    '{"domainStatus": "HOME_ENERGY", "intent": "DIAGNOSIS", '
    '"diagnosticScenario": "ESS_NOT_CHARGING"}'
)


@pytest.fixture(autouse=True)
def _clear_red_lines() -> None:
    get_red_lines()


class FakeModelResponse:
    """Mimics langchain ``ModelResponse`` (``.result`` holds the message)."""

    def __init__(self, message: Any) -> None:
        self.result = message
        self.structured_response = None


def test_extract_valid_routing_json() -> None:
    rc = RoutingCapture()
    obj = rc.extract(f"路由决定: {VALID}")
    assert obj is not None
    assert obj["domainStatus"] == "HOME_ENERGY"
    assert obj["intent"] == "DIAGNOSIS"


def test_extract_rejects_invalid_enum_values() -> None:
    rc = RoutingCapture()
    bad = '{"intent": "NOT_AN_INTENT", "diagnosticScenario": null}'
    assert rc.extract(bad) is None
    bad2 = '{"intent": "KNOWLEDGE", "diagnosticScenario": "ESS_NOT_CHARGING"}'
    assert rc.extract(bad2) is None


def test_extract_rejects_missing_keys() -> None:
    rc = RoutingCapture()
    assert rc.extract('{"intent": "KNOWLEDGE"}') is None
    assert rc.extract("no json here at all") is None
    assert rc.extract("") is None


def test_extract_rejects_execution_planning_fields() -> None:
    rc = RoutingCapture()
    invalid = (
        '{"intent": "KNOWLEDGE", "diagnosticScenario": null, '
        '"executionMode": "DIRECT_DOMAIN_RESPONSE"}'
    )
    assert rc.extract(invalid) is None


def test_wrap_model_call_captures_from_model_response() -> None:
    rc = RoutingCapture()

    def handler(request: Any) -> FakeModelResponse:  # noqa: ARG001
        return FakeModelResponse(AIMessage(content=f"路由: {VALID}"))

    rc.wrap_model_call(object(), handler)

    assert rc.captured is not None
    assert rc.captured["intent"] == "DIAGNOSIS"
    codes = [event["code"] for event in get_red_lines()]
    assert codes == ["ROUTING_CAPTURED"]


@pytest.mark.asyncio
async def test_awrap_model_call_captures_from_model_response() -> None:
    rc = RoutingCapture()

    async def handler(request: Any) -> FakeModelResponse:  # noqa: ARG001
        return FakeModelResponse(AIMessage(content=VALID))

    await rc.awrap_model_call(object(), handler)
    assert rc.captured is not None
    assert rc.captured["intent"] == "DIAGNOSIS"


def test_capture_only_first_occurrence() -> None:
    rc = RoutingCapture()

    def handler(request: Any) -> FakeModelResponse:  # noqa: ARG001
        return FakeModelResponse(AIMessage(content=VALID))

    rc.wrap_model_call(object(), handler)
    first = rc.captured
    rc.wrap_model_call(object(), handler)
    assert rc.captured is first
