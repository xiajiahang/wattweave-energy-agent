"""LangGraph protocol SSE wire format: ``event: <name>\\ndata: <json>\\n\\n``."""

from wattweave_energy_agent.server.sse import encode_event


def test_encode_event_shape() -> None:
    wire = encode_event("metadata", {"run_id": "r1"})
    assert wire == 'event: metadata\ndata: {"run_id": "r1"}\n\n'


def test_encode_event_unicode_and_nested() -> None:
    wire = encode_event("values", {"messages": [{"content": "你好"}]})
    assert "你好" in wire  # ensure_ascii=False
    assert wire.count("\n\n") == 1


async def test_provider_quota_error_has_safe_service_message() -> None:
    import httpx
    from openai import RateLimitError

    from wattweave_energy_agent.server.runs import run_events

    class RefusingRunner:
        async def astream(self, *args, **kwargs):
            raise RateLimitError("secret credential detail", response=httpx.Response(
                429, request=httpx.Request("POST", "http://test")),
                body={"code": "model_cooldown"})
            yield  # pragma: no cover

    events = [event async for event in run_events(
        RefusingRunner(), {}, context=None, run_config={})]
    assert events[1] == ("error", {"code": "MODEL_UNAVAILABLE",
                                  "message": "本次处理遇到问题，暂时无法完成，请稍后重试。"})
    assert events[-1][0] == "end"
