"""Default runtime model selection for the local WATTWEAVE evaluation environment."""

from __future__ import annotations

from wattweave_energy_agent.agent import _build_model
from wattweave_energy_agent.config import Settings


def test_default_settings_select_gpt_6_sol_local_endpoint(
    monkeypatch,
) -> None:
    for name in ("MODEL_NAME", "WATTWEAVE_AGENT_MODEL", "OPENAI_BASE_URL"):
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert settings.model == "gpt-6-sol"
    assert settings.openai_base_url == "http://127.0.0.1:8317/v1"
    assert settings.reasoning_effort == "low"


def test_agent_model_requests_low_reasoning_effort() -> None:
    model = _build_model(Settings(_env_file=None, openai_api_key="sk-test"))
    assert model.reasoning_effort == "low"
