"""LangSmith environment wiring tests."""

from __future__ import annotations

import os

import pytest

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.observability.tracing import configure_langsmith

_LANGSMITH_NAMES = (
    "LANGSMITH_TRACING",
    "LANGSMITH_TRACING_V2",
    "LANGSMITH_API_KEY",
    "LANGSMITH_PROJECT",
)


@pytest.fixture(autouse=True)
def _restore_langsmith_environment():
    original = {name: os.environ.get(name) for name in _LANGSMITH_NAMES}
    yield
    for name, value in original.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


def test_configure_langsmith_enables_standard_environment(
    monkeypatch,
) -> None:
    for name in _LANGSMITH_NAMES:
        monkeypatch.delenv(name, raising=False)
    settings = Settings(
        openai_api_key="sk-test",
        enable_tracing=True,
        langsmith_tracing=True,
        langsmith_api_key="ls-test",
        langsmith_project="intent-eval",
    )

    assert configure_langsmith(settings) is True
    assert os.environ["LANGSMITH_TRACING"] == "true"
    assert os.environ["LANGSMITH_API_KEY"] == "ls-test"
    assert os.environ["LANGSMITH_PROJECT"] == "intent-eval"


def test_configure_langsmith_stays_disabled_without_key(monkeypatch) -> None:
    for name in _LANGSMITH_NAMES:
        monkeypatch.delenv(name, raising=False)
    settings = Settings(
        openai_api_key="sk-test",
        enable_tracing=True,
        langsmith_tracing=True,
        langsmith_api_key="",
    )

    assert configure_langsmith(settings) is False
    assert os.environ["LANGSMITH_TRACING"] == "false"


def test_configure_langsmith_respects_master_switch(monkeypatch) -> None:
    for name in _LANGSMITH_NAMES:
        monkeypatch.delenv(name, raising=False)
    settings = Settings(
        openai_api_key="sk-test",
        enable_tracing=False,
        langsmith_tracing=True,
        langsmith_api_key="ls-test",
    )

    assert configure_langsmith(settings) is False
    assert os.environ["LANGSMITH_TRACING"] == "false"


def test_factory_configures_tracing_before_model_construction(monkeypatch) -> None:
    from wattweave_energy_agent.agent import create_home_energy_agent

    settings = Settings(
        openai_api_key="test", enable_tracing=True, langsmith_tracing=True,
        langsmith_api_key="ls-test", langsmith_project="factory-startup",
    )

    class StopAfterStartupError(Exception):
        pass

    def model_after_tracing(config):
        actual_tracing = os.environ.get("LANGSMITH_TRACING")
        actual_project = os.environ.get("LANGSMITH_PROJECT")
        assert actual_tracing == "true"
        assert actual_project == "factory-startup"
        raise StopAfterStartupError

    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", model_after_tracing)
    with pytest.raises(StopAfterStartupError):
        create_home_energy_agent(settings=settings)


def test_disabled_settings_override_inherited_tracing(monkeypatch) -> None:
    from langsmith.utils import tracing_is_enabled

    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "true")
    settings = Settings(
        openai_api_key="test", enable_tracing=False, langsmith_api_key="ls-test"
    )
    assert configure_langsmith(settings) is False
    assert tracing_is_enabled() is False
