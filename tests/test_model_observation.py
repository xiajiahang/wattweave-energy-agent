"""Observation contracts: measured latency, summary merging and truthful usage."""

from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, LLMResult
from pydantic import ValidationError

from wattweave_energy_agent.agent import _build_model
from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.observability.model_calls import ModelObservationCollector


def test_summary_requires_master_switch_and_invalid_mode_is_rejected():
    disabled = _build_model(
        Settings(_env_file=None, openai_api_key="test", MODEL_REASONING_SUMMARY="auto")
    )
    assert disabled.reasoning is None
    enabled = _build_model(
        Settings(
            _env_file=None,
            openai_api_key="test",
            WATTWEAVE_AGENT_MODEL_OBSERVATION_ENABLED=True,
            MODEL_REASONING_SUMMARY="auto",
        )
    )
    assert enabled.reasoning == {"effort": "low", "summary": "auto"}
    assert enabled.use_responses_api is True
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MODEL_REASONING_SUMMARY="full")


def test_first_effective_chunk_and_final_summary_calibration():
    now = [10.0]
    collector = ModelObservationCollector(clock=lambda: now[0], summary_requested=True)
    run = uuid4()
    collector.on_chat_model_start(
        {}, [[HumanMessage(content="hello")]], run_id=run, invocation_params={"model": "gpt-6-sol"}
    )
    now[0] = 10.1
    collector.on_llm_new_token(
        "", run_id=run, chunk=ChatGenerationChunk(message=AIMessageChunk(content=""))
    )
    now[0] = 10.3
    reasoning = {
        "type": "reasoning",
        "index": 0,
        "summary": [{"type": "summary_text", "index": 0, "text": "Check "}],
    }
    collector.on_llm_new_token(
        "", run_id=run, chunk=ChatGenerationChunk(message=AIMessageChunk(content=[reasoning]))
    )
    now[0] = 10.5
    collector.on_llm_new_token(
        "answer", run_id=run, chunk=ChatGenerationChunk(message=AIMessageChunk(content="answer"))
    )
    now[0] = 11
    final = AIMessage(
        content=[
            {
                "type": "reasoning",
                "index": 0,
                "summary": [{"type": "summary_text", "text": "Check facts."}],
            }
        ],
        usage_metadata={
            "input_tokens": 20,
            "output_tokens": 8,
            "total_tokens": 28,
            "output_token_details": {"reasoning": 3},
        },
    )
    collector.on_llm_end(LLMResult(generations=[[ChatGeneration(message=final)]]), run_id=run)
    call = collector.records()[0]
    assert call["model_ttft_ms"] == pytest.approx(300)
    assert call["first_answer_ms"] == pytest.approx(500)
    assert call["first_output_kind"] == "reasoning_summary"
    assert call["reasoning_summary"] == ["Check facts."]
    assert call["usage"]["reasoning_tokens"] == 3
    assert call["usage"]["cached_input_tokens"] is None
    assert "input_snapshot" not in call


def test_nonstream_and_cancellation_do_not_fabricate_ttft_or_usage():
    collector = ModelObservationCollector()
    run = uuid4()
    collector.on_chat_model_start({}, [[HumanMessage(content="hello")]], run_id=run)
    collector.finish("cancelled")
    call = collector.records()[0]
    assert call["status"] == "cancelled"
    assert call["model_ttft_ms"] is None
    assert call["usage"]["input_tokens"] is None


def test_tool_parameters_trigger_ttft_but_names_do_not():
    now = [0.0]
    collector = ModelObservationCollector(clock=lambda: now[0])
    run = uuid4()
    collector.on_chat_model_start({}, [[HumanMessage(content="hello")]], run_id=run)
    collector.on_llm_new_token(
        "",
        run_id=run,
        chunk=ChatGenerationChunk(
            message=AIMessageChunk(
                content="", tool_call_chunks=[{"name": "query", "args": "", "id": "c", "index": 0}]
            )
        ),
    )
    now[0] = 0.2
    collector.on_llm_new_token(
        "",
        run_id=run,
        chunk=ChatGenerationChunk(
            message=AIMessageChunk(
                content="", tool_call_chunks=[{"name": None, "args": "{", "id": None, "index": 0}]
            )
        ),
    )
    collector.finish("cancelled")
    assert collector.records()[0]["model_ttft_ms"] == pytest.approx(200)
    assert collector.records()[0]["first_answer_ms"] is None


def test_composition_attributes_reference_tool_results_and_snapshot_is_opt_in():
    from langchain_core.messages import SystemMessage, ToolMessage

    collector = ModelObservationCollector(
        input_snapshot=True,
        system_fragments={"base_prompt": "owner base", "knowledge_index": "owner index"},
        reference_mounts=("/home-energy-analysis/", "/shared/"),
    )
    collector.on_chat_model_start(
        {},
        [
            [
                SystemMessage(content="owner base\nowner index\nframework"),
                HumanMessage(content="question"),
                AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "read_file", "args": {"file_path": "/shared/ref.md"}, "id": "c"}
                    ],
                ),
                ToolMessage(content="reference", tool_call_id="c"),
                HumanMessage(content="compacted", additional_kwargs={"lc_source": "summarization"}),
            ]
        ],
        run_id=uuid4(),
        invocation_params={"tools": [{"type": "function", "function": {"name": "read_file"}}]},
    )
    call = collector.records()[0]
    groups = {g["name"]: g for g in call["composition"]["groups"]}
    assert groups["skill_references"]["estimated_tokens"] > 0
    assert groups["conversation_summary"]["estimated_tokens"] > 0
    assert groups["tool_definitions"]["estimated_tokens"] > 0
    assert sum(g["share"] for g in groups.values()) == pytest.approx(1)
    assert "input_snapshot" in call


def test_summary_only_public_message_keeps_body_empty_without_mutating_replay():
    from wattweave_energy_agent.server.runs import flatten_message

    message = AIMessage(
        content=[
            {"type": "reasoning", "summary": [{"type": "summary_text", "text": "private summary"}]},
            {"type": "text", "text": "visible answer"},
        ]
    )
    public = flatten_message(message)
    assert public["content"] == [{"type": "text", "text": "visible answer"}]
    assert len(message.content) == 2


def test_callback_observes_bound_tools_and_final_messages_without_network():
    import httpx
    from langchain_core.messages import SystemMessage
    from langchain_openai import ChatOpenAI
    from pydantic import SecretStr

    observed_payloads = []

    def respond(request):
        import json

        observed_payloads.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-1",
                "object": "chat.completion",
                "created": 1,
                "model": "gpt-6-sol",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "ok"},
                    }
                ],
                "usage": {"prompt_tokens": 15, "completion_tokens": 1, "total_tokens": 16},
            },
        )

    collector = ModelObservationCollector(input_snapshot=True)
    model = ChatOpenAI(
        model="gpt-6-sol",
        api_key=SecretStr("test"),
        http_client=httpx.Client(transport=httpx.MockTransport(respond)),
    )
    model.bind_tools(
        [
            {
                "name": "probe",
                "description": "read",
                "parameters": {"type": "object", "properties": {}},
            }
        ]
    ).invoke(
        [
            SystemMessage(content="final middleware instruction"),
            HumanMessage(content="compacted history"),
        ],
        config={"callbacks": [collector]},
    )
    call = collector.records()[0]
    assert call["input_snapshot"]["tools"] == observed_payloads[0]["tools"]
    assert call["input_snapshot"]["messages"][0][0]["content"] == "final middleware instruction"
    assert call["model_ttft_ms"] is None
    assert call["usage"]["input_tokens"] == 15


def test_disabled_does_not_attach_collector(monkeypatch):
    from fastapi.testclient import TestClient

    from wattweave_energy_agent.server.app import create_app
    from wattweave_energy_agent.server.fake_runner import FakeAgentRunner

    def forbidden(*args, **kwargs):
        pytest.fail("disabled observation instantiated a collector")

    monkeypatch.setattr("wattweave_energy_agent.server.app.ModelObservationCollector", forbidden)
    with TestClient(
        create_app(runner=FakeAgentRunner(), settings=Settings(_env_file=None))
    ) as client:
        auth = {"Authorization": "Bearer dev-token"}
        thread = client.post(
            "/threads", json={"metadata": {"plantId": "plant_demo"}}, headers=auth
        ).json()["thread_id"]
        response = client.post(
            f"/threads/{thread}/runs/stream",
            json={"input": {"messages": [{"type": "human", "content": "hi"}]}},
            headers=auth,
        )
        assert response.status_code == 200


def test_purpose_aggregates_report_partial_usage_and_exclude_internal_first_answer():
    collector = ModelObservationCollector()
    summary_run, main_run = uuid4(), uuid4()
    collector.on_chat_model_start(
        {},
        [[HumanMessage(content="history")]],
        run_id=summary_run,
        metadata={"lc_source": "summarization"},
    )
    collector.on_llm_new_token("summary", run_id=summary_run)
    assert collector.turn_first_answer_ms is None
    collector.on_llm_end(
        LLMResult(generations=[[ChatGeneration(message=AIMessage(content="summary"))]]),
        run_id=summary_run,
    )
    collector.on_chat_model_start({}, [[HumanMessage(content="hello")]], run_id=main_run)
    collector.on_llm_end(
        LLMResult(
            generations=[
                [
                    ChatGeneration(
                        message=AIMessage(
                            content="ok",
                            usage_metadata={
                                "input_tokens": 0,
                                "output_tokens": 1,
                                "total_tokens": 1,
                            },
                        )
                    )
                ]
            ]
        ),
        run_id=main_run,
    )
    summary = collector.aggregates()
    assert summary["conversation_summary"]["usage"]["input_tokens"] == {
        "observed": 0,
        "complete": False,
    }
    assert summary["agent"]["usage"]["input_tokens"] == {"observed": 0, "complete": True}


def test_missing_tokenizer_does_not_download_or_block_observation(tmp_path, monkeypatch):
    import tiktoken

    def forbidden(*args, **kwargs):
        pytest.fail("request attempted to load an unprepared tokenizer")

    monkeypatch.setattr(tiktoken, "get_encoding", forbidden)
    collector = ModelObservationCollector(tokenizer_cache_dir=str(tmp_path))
    run = uuid4()
    collector.on_chat_model_start({}, [[HumanMessage(content="hello")]], run_id=run)
    collector.finish("completed")
    assert collector.records()[0]["composition"]["status"] == "unavailable"
    assert collector.records()[0]["status"] == "completed"


def test_offloaded_results_are_other_and_do_not_count_original_contents():
    from langchain_core.messages import ToolMessage

    from wattweave_energy_agent.presentation.offload import PresentationFilesystemMiddleware

    result = PresentationFilesystemMiddleware.preserve(
        ToolMessage(content="stored at /artifacts/result", tool_call_id="c"), True
    )
    collector = ModelObservationCollector()
    collector.on_chat_model_start(
        {},
        [
            [
                AIMessage(
                    content="", tool_calls=[{"name": "get_plant_snapshot", "args": {}, "id": "c"}]
                ),
                result,
            ]
        ],
        run_id=uuid4(),
    )
    groups = {g["name"] for g in collector.records()[0]["composition"]["groups"]}
    assert result.additional_kwargs.get("observation_source") == "other"
    assert "plant_tool_results" not in groups


def test_persistence_failure_preserves_answer_observations_and_marks_incomplete():
    def broken_store(record):
        raise RuntimeError("database unavailable")

    collector = ModelObservationCollector(save=broken_store)
    run = uuid4()
    collector.on_chat_model_start({}, [[HumanMessage(content="question")]], run_id=run)
    collector.on_llm_end(
        LLMResult(generations=[[ChatGeneration(message=AIMessage(content="answer"))]]), run_id=run
    )
    assert collector.incomplete is True
    assert collector.records()[0]["status"] == "completed"


def test_parallel_calls_merge_summary_by_run_and_preserve_partial_on_cancel():
    collector = ModelObservationCollector(summary_requested=True)
    a, b = uuid4(), uuid4()
    for run in (a, b):
        collector.on_chat_model_start({}, [[HumanMessage(content="question")]], run_id=run)
    for run, text in ((a, "A"), (b, "B"), (a, "2")):
        collector.on_llm_new_token(
            "",
            run_id=run,
            chunk=ChatGenerationChunk(
                message=AIMessageChunk(
                    content=[
                        {
                            "type": "reasoning",
                            "index": 0,
                            "summary": [{"type": "summary_text", "index": 0, "text": text}],
                        }
                    ]
                )
            ),
        )
    collector.finish("cancelled")
    records = {r["model_call_id"]: r for r in collector.records()}
    assert records[str(a)]["reasoning_summary"] == ["A2"]
    assert records[str(b)]["reasoning_summary"] == ["B"]
    assert records[str(a)]["summary_status"] == "partial"


def test_snapshot_excludes_model_invisible_tool_artifacts_and_internal_tags():
    from langchain_core.messages import ToolMessage

    collector = ModelObservationCollector(input_snapshot=True)
    collector.on_chat_model_start(
        {},
        [
            [
                ToolMessage(
                    content="visible",
                    tool_call_id="c",
                    artifact={"user_id": "trusted-user", "full_unloaded_result": "hidden"},
                    additional_kwargs={"observation_source": "other"},
                )
            ]
        ],
        run_id=uuid4(),
    )
    snapshot = collector.records()[0]["input_snapshot"]
    assert "trusted-user" not in str(snapshot)
    assert "observation_source" not in str(snapshot)
    assert "visible" in str(snapshot)


def test_responses_summary_survives_real_agent_tool_roundtrip_without_leaking_answer(monkeypatch):
    import json

    import httpx

    from tests.conftest import make_ctx
    from wattweave_energy_agent.agent import create_home_energy_agent

    requests = []
    model_modes = []

    def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        output = [
            {
                "type": "reasoning",
                "id": f"rs_{len(requests)}",
                "summary": [{"type": "summary_text", "text": "Check current time."}],
            }
        ]
        if len(requests) == 1:
            output.append(
                {
                    "type": "function_call",
                    "id": "fc_1",
                    "call_id": "call_1",
                    "name": "get_current_time",
                    "arguments": "{}",
                    "status": "completed",
                }
            )
        else:
            output.append(
                {
                    "type": "message",
                    "id": "msg_2",
                    "role": "assistant",
                    "status": "completed",
                    "content": [
                        {"type": "output_text", "text": "Time checked.", "annotations": []}
                    ],
                }
            )
        return httpx.Response(
            200,
            json={
                "id": f"resp_{len(requests)}",
                "object": "response",
                "created_at": 1,
                "status": "completed",
                "model": "gpt-6-sol",
                "output": output,
                "usage": {
                    "input_tokens": 50,
                    "output_tokens": 10,
                    "total_tokens": 60,
                    "input_tokens_details": {"cached_tokens": 0},
                    "output_tokens_details": {"reasoning_tokens": 3},
                },
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(respond))
    # Build with the transport at constructor time so OpenAI's resource clients
    # cannot retain a previously constructed network transport.
    from langchain_openai import ChatOpenAI
    from pydantic import SecretStr

    def build(settings):
        model_modes.append(settings.reasoning_summary)
        enabled = settings.reasoning_summary != "off"
        return ChatOpenAI(
            model=settings.model,
            api_key=SecretStr("test"),
            http_client=client,
            use_responses_api=enabled,
            output_version="responses/v1" if enabled else "v0",
            reasoning={"effort": "low", "summary": "auto"} if enabled else None,
        )

    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", build)
    settings = Settings(
        _env_file=None,
        openai_api_key="test",
        WATTWEAVE_AGENT_MODEL_OBSERVATION_ENABLED=True,
        MODEL_REASONING_SUMMARY="auto",
    )
    handle = create_home_energy_agent(settings=settings)
    collector = ModelObservationCollector(summary_requested=True)
    result = handle.invoke(
        {"messages": [{"role": "user", "content": "Check current time"}]},
        make_ctx(),
        {"callbacks": [collector]},
    )
    assert model_modes == ["auto", "off"]
    assert result.message == "Time checked."
    assert len(collector.records()) == 2
    assert collector.records()[0]["reasoning_summary"] == ["Check current time."]
    assert any(item.get("type") == "reasoning" for item in requests[1]["input"])
    assert any(item.get("type") == "function_call_output" for item in requests[1]["input"])


def test_responses_function_call_blocks_are_not_counted_again_as_tool_call_metadata():
    call = {"name": "get_current_time", "args": {}, "id": "c"}
    messages = [
        AIMessage(content="", tool_calls=[call]),
        AIMessage(
            content=[
                {
                    "type": "function_call",
                    "name": "get_current_time",
                    "arguments": "{}",
                    "call_id": "c",
                }
            ],
            tool_calls=[call],
        ),
    ]
    counts = []
    for message in messages:
        collector = ModelObservationCollector()
        collector.on_chat_model_start({}, [[message]], run_id=uuid4())
        groups = collector.records()[0]["composition"]["groups"]
        counts.append(
            next(g["estimated_tokens"] for g in groups if g["name"] == "assistant_history")
        )
    assert counts[0] == counts[1]
