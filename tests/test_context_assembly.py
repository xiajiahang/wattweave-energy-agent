"""Resident context assembly: configured assets, order, and fail-fast behavior."""

from pathlib import Path

import pytest

from wattweave_energy_agent.agent import _system_prompt_for
from wattweave_energy_agent.config import Settings


@pytest.fixture
def prompt_settings(tmp_path: Path) -> Settings:
    (tmp_path / "custom.md").write_text(
        "# WattWeave Energy Agent System Prompt\n\nVersion: test\n\nBASE", encoding="utf-8"
    )
    (tmp_path / "knowledge-index.md").write_text("INDEX", encoding="utf-8")
    return Settings(system_prompt_path=tmp_path / "custom.md", harness_mode="ANSWER_ONLY")


def test_assembles_configured_siblings_once_in_order(prompt_settings: Settings) -> None:
    assert _system_prompt_for(prompt_settings) == "BASE\n\nINDEX"


def test_resident_prompt_defines_relative_calendar_boundaries() -> None:
    prompt_path = Path(__file__).resolve().parents[1] / "agents/home-energy-agent/system-prompt.md"
    prompt = _system_prompt_for(Settings(system_prompt_path=prompt_path))

    assert "previous complete Plant-local Monday-to-Sunday" in prompt
    assert "ending when the current week begins" in prompt
    assert "N calendar dates before today" in prompt


def test_versioned_prompt_candidate_uses_existing_knowledge_index() -> None:
    prompt_path = (
        Path(__file__).resolve().parents[1]
        / "agents/home-energy-agent/system-prompt-v4.2.0.md"
    )
    prompt = _system_prompt_for(Settings(system_prompt_path=prompt_path))

    assert "The runtime has already bound this conversation" in prompt
    assert "## Knowledge Index" in prompt
    assert "Version: 4.2.0" not in prompt


def test_retired_guide_is_not_loaded_even_if_present(prompt_settings: Settings) -> None:
    (prompt_settings.system_prompt_path.parent / "operating-guide.md").write_text("OLD GUIDE")
    assert _system_prompt_for(prompt_settings) == "BASE\n\nINDEX"


@pytest.mark.parametrize("filename", ["custom.md", "knowledge-index.md"])
def test_missing_context_asset_fails_without_default_fallback(
    prompt_settings: Settings, filename: str
) -> None:
    (prompt_settings.system_prompt_path.parent / filename).unlink()
    with pytest.raises(RuntimeError, match=filename):
        _system_prompt_for(prompt_settings)


@pytest.mark.parametrize("filename", ["custom.md", "knowledge-index.md"])
def test_empty_context_asset_is_not_silently_omitted(
    prompt_settings: Settings, filename: str
) -> None:
    (prompt_settings.system_prompt_path.parent / filename).write_text("\n ", encoding="utf-8")
    with pytest.raises(RuntimeError, match=filename):
        _system_prompt_for(prompt_settings)
