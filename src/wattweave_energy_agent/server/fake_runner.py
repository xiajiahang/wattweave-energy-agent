"""Scripted FakeAgentRunner — hermetic stand-in for the DeepAgent graph.

Replays one deterministic scenario (token streaming → tool call → tool
result → todos → final answer) with per-thread state, so hermetic tests and
the Playwright e2e exercise the same protocol surface as the real runner
(spec §7). No LLM, no MCP.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    HumanMessage,
    ToolMessage,
)


def _as_message(raw: Any) -> Any:
    """Coerce a payload entry into a LangChain message (dicts → HumanMessage)."""
    if isinstance(raw, dict):
        return HumanMessage(content=raw.get("content", ""))
    return raw


class FakeAgentRunner:
    """AgentRunner protocol implementation with scripted per-thread runs."""

    def __init__(self) -> None:
        self._threads: dict[str, dict[str, Any]] = {}

    def _state(self, thread_id: str) -> dict[str, Any]:
        return self._threads.setdefault(
            thread_id, {"messages": [], "todos": []}
        )

    async def astream(
        self,
        payload: dict[str, Any],
        *,
        context: Any,
        config: dict[str, Any],
        stream_mode: list[str],
    ) -> AsyncIterator[tuple[str, Any]]:
        thread_id = config["configurable"]["thread_id"]
        state = self._state(thread_id)
        turn_number = 1 + sum(
            getattr(message, "type", None) == "human"
            for message in state["messages"]
        )
        process_id = f"ai-{turn_number}"
        answer_id = f"ai-final-{turn_number}"
        for raw in payload.get("messages", []):
            state["messages"].append(_as_message(raw))

        # 1. partial answer tokens
        for token in ("今天", "家里用电"):
            await asyncio.sleep(0)
            yield "messages", (AIMessageChunk(content=token, id=process_id), {})

        # 2. tool call chunk
        await asyncio.sleep(0)
        yield (
            "messages",
            (
                AIMessageChunk(
                    content="",
                    id=process_id,
                    tool_call_chunks=[
                        {
                            "name": "get_daily_stats",
                            "args": '{"period": "day"}',
                            "id": "call-1",
                            "index": 0,
                            "type": "tool_call_chunk",
                        }
                    ],
                ),
                {},
            ),
        )
        state["messages"].append(
            AIMessage(
                content="",
                id=process_id,
                tool_calls=[
                    {
                        "name": "get_daily_stats",
                        "args": {"period": "day"},
                        "id": "call-1",
                        "type": "tool_call",
                    }
                ],
            )
        )

        # 3. tool result lands, first todo done, second in progress
        state["messages"].append(
            ToolMessage(
                content='{"total_kwh": 12.3}', tool_call_id="call-1"
            )
        )
        state["todos"] = [
            {"content": "读取今日用电", "status": "completed"},
            {"content": "总结今日情况", "status": "in_progress"},
        ]
        yield "values", dict(state)

        # 4. final answer tokens
        for token in ("今日用电 ", "12.3 度。"):
            await asyncio.sleep(0)
            yield "messages", (
                AIMessageChunk(content=token, id=answer_id),
                {},
            )
        state["messages"].append(
            AIMessage(content="今日用电 12.3 度。", id=answer_id)
        )

        # 5. final state: all todos completed
        state["todos"] = [
            {"content": "读取今日用电", "status": "completed"},
            {"content": "总结今日情况", "status": "completed"},
        ]
        yield "values", dict(state)

    async def aget_state(self, config: dict[str, Any]) -> Any:
        thread_id = config["configurable"]["thread_id"]
        return SimpleNamespace(values=dict(self._state(thread_id)))

    async def adelete_thread(self, thread_id: str) -> None:
        self._threads.pop(thread_id, None)
