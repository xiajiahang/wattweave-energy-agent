"""Shared test fixtures for the agent test suite."""

from __future__ import annotations

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel

from wattweave_energy_agent.context import AgentRuntimeContext


@pytest.fixture(autouse=True)
def local_test_tracing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Deterministic tests must not inherit the developer's remote trace credentials."""
    monkeypatch.setenv("ENABLE_TRACING", "false")
    monkeypatch.setenv("TRACING_PROVIDER", "langsmith")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "")
    monkeypatch.setenv("LANGFUSE_BASE_URL", "")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGSMITH_TRACING_V2", "false")
    monkeypatch.setenv("LANGSMITH_API_KEY", "")


class FakeToolChatModel(GenericFakeChatModel):
    """``GenericFakeChatModel`` + ``bind_tools`` support.

    The langchain agent loop binds tool definitions to the model before
    every call; the stock fake raises ``NotImplementedError``. This
    subclass records the bound tool names instead.
    """

    bound_tools: list = []
    bound_tool_schemas: dict[str, dict] = {}

    def bind_tools(self, tools, **kwargs):  # noqa: ANN001, ANN003
        self.bound_tools = [getattr(t, "name", str(t)) for t in tools]
        self.bound_tool_schemas = {
            getattr(tool, "name", str(tool)): dict(getattr(tool, "args", {}))
            for tool in tools
        }
        return self


def make_ctx(
    plant_id: str = "plant_demo",
    *,
    timezone: str = "Asia/Shanghai",
) -> AgentRuntimeContext:
    """Gateway-supplied runtime context used across tests."""
    return AgentRuntimeContext(
        user_id="u_test",
        plant_id=plant_id,
        timezone=timezone,
    )
