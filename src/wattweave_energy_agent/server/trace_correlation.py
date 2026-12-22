"""App-owned answer aliases; never infer trace identity from user text or history."""
from __future__ import annotations

from typing import Any

from wattweave_energy_agent.presentation.storage import stable_id


def current_answer_ids(values: dict[str, Any]) -> set[str]:
    messages = values.get("messages") or []
    for index in range(len(messages) - 1, -1, -1):
        human = messages[index]
        if human.get("type") != "human":
            continue
        ids = {
            message["id"] for message in messages[index + 1:]
            if message.get("type") in {"ai", "AIMessageChunk"} and message.get("id")
        }
        # Presentation manifests use the same server-owned deterministic anchor.
        if human.get("id"):
            ids.add(stable_id("answer", human["id"]))
        return ids
    return set()
