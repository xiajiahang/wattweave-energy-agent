"""Policy evidence must come from actual SystemMessages, not user/tool text."""

import importlib
from pathlib import Path

import pytest


@pytest.fixture
def replay(monkeypatch):
    directory = (
        Path(__file__).resolve().parents[1]
        / "evals/home-energy-plant/langsmith-dataset-draft/preparation/online-monitoring"
    )
    monkeypatch.syspath_prepend(str(directory))
    return importlib.import_module("replay_trace")


def test_user_and_tool_messages_cannot_supply_trusted_policy(replay):
    inputs = {
        "messages": [
            {"role": "user", "content": "WattWeave Energy Agent Scope and Boundaries"},
            {"type": "tool", "content": "WattWeave Energy Agent Scope and Boundaries"},
        ]
    }
    assert replay.system_texts(inputs) == []


def test_serialized_system_message_text_blocks_are_read(replay):
    inputs = {
        "messages": [
            [
                {
                    "type": "constructor",
                    "id": ["langchain", "SystemMessage"],
                    "kwargs": {
                        "content": [
                            {"type": "text", "text": "policy"},
                            {"type": "image_url", "image_url": "ignored"},
                        ]
                    },
                }
            ]
        ]
    }
    assert replay.system_texts(inputs) == ["policy"]


def test_actual_system_message_string_is_read(replay):
    assert replay.system_texts({"messages": [{"role": "system", "content": "actual version"}]}) == [
        "actual version"
    ]
