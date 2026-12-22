"""Server-owned ordered answer anchors, independent of tool completion order."""

from __future__ import annotations

import re
from typing import Any

from wattweave_energy_agent.presentation.contracts import COMPONENTS, TOOL_NAMES
from wattweave_energy_agent.presentation.storage import stable_id


def visible(message: Any) -> str:
    content = message.content
    text = (
        content
        if isinstance(content, str)
        else "\n".join(
            b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"
        )
    )
    text = re.sub(r"<think>.*?</think>\s*", "", text, flags=re.S)
    return text.split("<think>")[0].strip()


def turn(messages: list[Any]) -> list[Any]:
    for i in range(len(messages) - 1, -1, -1):
        if getattr(messages[i], "type", None) == "human":
            return messages[i:]
    return []


def build_manifest(messages: list[Any], old: dict[str, Any] | None = None) -> dict[str, Any] | None:
    current = turn(messages)
    if not current or not current[0].id:
        return None
    first = next(
        (
            i
            for i, m in enumerate(current)
            if any(c["name"] in TOOL_NAMES for c in getattr(m, "tool_calls", []))
        ),
        None,
    )
    if first is None and old is None:
        return None
    answer = stable_id("answer", current[0].id)
    blocks = list(old["blocks"]) if old else []
    seen = {b["block_id"] for b in blocks}
    for m in current[first or 1 :]:
        if m.type != "ai" or not m.id:
            continue
        if visible(m):
            key = stable_id("text", m.id)
            if key not in seen:
                blocks.append(
                    {"kind": "text", "block_id": key, "order": len(blocks), "message_id": m.id}
                )
                seen.add(key)
        for call in m.tool_calls:
            if call["name"] not in TOOL_NAMES:
                continue
            key = stable_id("component", answer + ":" + call["id"])
            if key not in seen:
                blocks.append(
                    {
                        "kind": "component",
                        "block_id": key,
                        "order": len(blocks),
                        "call_id": call["id"],
                        "component": COMPONENTS[call["name"]],
                    }
                )
                seen.add(key)
    manifest = {
        "answer_id": answer,
        "human_message_id": current[0].id,
        "status": "GENERATING",
        "revision": (old["revision"] if old else 0) + 1,
        "blocks": blocks,
    }
    return manifest


def event_base(manifest: dict[str, Any], block: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "presentation",
        "event_version": 1,
        "answer_id": manifest["answer_id"],
        "block_id": block["block_id"],
        "order": block["order"],
        "revision": 1,
        "component": block["component"],
        "component_version": 1,
    }
