"""The evaluation judge must not silently reuse the candidate Agent model."""

from __future__ import annotations

import pytest

from wattweave_energy_agent.evaluation.judge_config import JudgeSettings


def test_judge_defaults_are_independent_of_agent_model(monkeypatch) -> None:
    monkeypatch.setenv("MODEL_NAME", "gpt-6-sol")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:8317/v1")
    monkeypatch.setenv("LLM_API_KEY", "agent-key")

    judge = JudgeSettings(_env_file=None)

    assert judge.model == "MiniMax-M3"
    assert judge.base_url == "https://api.minimax.cn/v1"
    assert judge.api_key == ""
    with pytest.raises(RuntimeError, match="JUDGE_LLM_API_KEY"):
        judge.require_key()


def test_judge_credentials_use_judge_namespace_only(monkeypatch) -> None:
    monkeypatch.setenv("JUDGE_MODEL_NAME", "MiniMax-M3")
    monkeypatch.setenv("JUDGE_OPENAI_BASE_URL", "https://api.minimax.cn/v1")
    monkeypatch.setenv("JUDGE_LLM_API_KEY", "judge-key")

    judge = JudgeSettings(_env_file=None)

    assert judge.api_key == "judge-key"
