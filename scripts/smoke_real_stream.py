"""Manual smoke: the real graph streams with context= (spec R3).

Run from repo root with a real .env (LLM_API_KEY):
    uv run python scripts/smoke_real_stream.py
Expected: prints metadata, several (messages|values) mode lines, no crash.
"""

import asyncio

from wattweave_energy_agent.agent import create_home_energy_agent
from wattweave_energy_agent.context import AgentRuntimeContext


async def main() -> None:
    handle = create_home_energy_agent()
    ctx = AgentRuntimeContext(
        user_id="smoke-user", plant_id="plant_demo", timezone="Asia/Shanghai"
    )
    config = {"configurable": {"thread_id": f"smoke:{ctx.user_id}:{ctx.plant_id}"}}
    counts = {"messages": 0, "values": 0}
    async for mode, chunk in handle.agent.astream(
        {"messages": [{"type": "human", "content": "你好"}]},
        context=ctx,
        config=config,
        stream_mode=["messages", "values"],
    ):
        counts[mode] = counts.get(mode, 0) + 1
        if mode == "messages":
            inner, metadata = chunk
            print(
                "messages chunk:",
                repr(getattr(inner, "content", "")[:40]),
                metadata.get("langgraph_node"),
            )
        else:
            print("values keys:", sorted(chunk.keys()))
    print("counts:", counts)


if __name__ == "__main__":
    asyncio.run(main())
