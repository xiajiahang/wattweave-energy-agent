"""Local protocol fixture. Only used by the isolated Compose smoke test."""

import json

import uvicorn
from fastapi import FastAPI
from fastapi.responses import StreamingResponse

app = FastAPI()


def step(body):
    messages = body["messages"]
    tools = {t["function"]["name"] for t in body["tools"]}
    last = messages[-1]
    data = last.get("content", "")
    if "task" in tools:
        if last["role"] == "user":
            return "task", dict(
                subagent_type="home-energy-analysis", description="查阅分析方法，确认光伏装机容量。"
            )
        assert "5 kW" in data, data
        return None, "WattWeave MCP OK · 5 kW"
    if last["role"] == "user":
        return "read_file", dict(file_path="/home-energy-analysis/SKILL.md")
    if "Household Energy Analysis" in data:
        return "get_plant_context", {}
    assert "pvCapacityKw" in data and json.loads(data)["systemSpecs"]["pvCapacityKw"] == 5
    return None, "5 kW"


@app.post("/v1/chat/completions")
def generate(body: dict):
    name, value = step(body)
    delta = {"role": "assistant"}
    if name:
        delta["tool_calls"] = [
            dict(
                index=0,
                id="call_" + name,
                type="function",
                function=dict(name=name, arguments=json.dumps(value)),
            )
        ]
    else:
        delta["content"] = value

    def stream():
        for chunk, reason in [(delta, None), ({}, "tool_calls" if name else "stop")]:
            response = dict(
                id="chatcmpl-demo",
                model="test-model",
                created=1234567890,
                object="chat.completion.chunk",
                choices=[dict(index=0, delta=chunk, finish_reason=reason)],
            )
            yield "data: " + json.dumps(response) + "\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8945)
