"""Title task stays separate from the Agent and uses the first question's language."""

from __future__ import annotations

from typing import Any

import pytest

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.server import titles
from wattweave_energy_agent.usage_guard import ModelUsage


@pytest.mark.asyncio
async def test_title_generator_uses_luna_and_language_instruction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    class FakeModel:
        def __init__(self, **kwargs: Any) -> None:
            seen["model"] = kwargs["model"]
            seen["timeout"] = kwargs["timeout"]
            seen["retries"] = kwargs["max_retries"]

        async def ainvoke(self, messages: list[Any], *, config: Any) -> Any:
            seen["system"] = messages[0].content
            seen["question"] = messages[1].content
            return type("Response", (), {"content": "Mein Solarstrom heute"})()

    monkeypatch.setattr(titles, "ChatOpenAI", FakeModel)
    settings = Settings(_env_file=None, LLM_API_KEY="test-key")  # type: ignore[call-arg]
    result = await titles.generate_title(
        settings, "Wie viel Strom habe ich heute verbraucht?" + "x" * 1200, ModelUsage()
    )
    assert result == "Mein Solarstrom heute"
    assert seen["model"] == "gpt-6-luna"
    assert seen["timeout"] == 30
    assert seen["retries"] == 0
    assert len(seen["question"]) == 1000
    assert "Do not answer" in seen["system"]
    assert "same language" in seen["system"]
    assert "Wie viel Strom" in seen["question"]


def test_title_is_preserved_without_pii_filter() -> None:
    assert titles.valid_title("anna@example.de") == "anna@example.de"
