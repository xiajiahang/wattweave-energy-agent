from uuid import uuid4

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage

from wattweave_energy_agent.evaluation.metrics import EvaluationMetrics
from wattweave_energy_agent.evaluation.tool_core_judge import invoke_judge_with_retries


def test_real_callback_propagation_accumulates_usage_and_keeps_cache_separate():
    model = GenericFakeChatModel(messages=iter([
        AIMessage(content="first", usage_metadata={
            "input_tokens": 10, "output_tokens": 2, "total_tokens": 12,
            "input_token_details": {"cache_read": 4},
        }),
        AIMessage(content="second", usage_metadata={
            "input_tokens": 20, "output_tokens": 3, "total_tokens": 23,
            "input_token_details": {"cache_read": 0},
        }),
    ]))
    metrics = EvaluationMetrics()
    with metrics:
        for _ in range(2):
            model.invoke([HumanMessage(content="test")], config={"callbacks": [metrics]})
    result = metrics.snapshot()
    assert result["modelCalls"] == 2
    assert result["usage"] == {"inputTokens": 30, "outputTokens": 5,
                                "totalTokens": 35, "cacheReadTokens": 4}
    assert result["durationSeconds"] >= 0
    assert metrics.snapshot()["durationSeconds"] == result["durationSeconds"]
    assert result["cost"] is None


def test_missing_usage_does_not_make_partial_sum_look_complete():
    model = GenericFakeChatModel(messages=iter([
        AIMessage(content="has usage", usage_metadata={
            "input_tokens": 10, "output_tokens": 2, "total_tokens": 12,
        }), AIMessage(content="missing usage"),
    ]))
    metrics = EvaluationMetrics()
    with metrics:
        for _ in range(2):
            model.invoke("test", config={"callbacks": [metrics]})
    result = metrics.snapshot()
    assert result["usage"] is None
    assert result["callsWithUsage"] == 1
    assert result["observedUsage"]["totalTokens"] == 12
    assert result["observedUsage"]["cacheReadTokens"] is None


def test_failure_and_separate_collectors_preserve_unknown_cost_and_error():
    agent, judge = EvaluationMetrics(), EvaluationMetrics()
    run_id = uuid4()
    try:
        with agent:
            agent.on_chat_model_start({}, [], run_id=run_id)
            agent.on_llm_error(RuntimeError("failure"), run_id=run_id)
            raise RuntimeError("failure")
    except RuntimeError:
        pass
    assert agent.snapshot()["executionStatus"] == "ERROR"
    assert agent.snapshot()["modelErrors"] == 1
    assert agent.snapshot()["usage"] is None
    assert judge.snapshot()["modelCalls"] == 0
    assert judge.snapshot()["durationSeconds"] is None


def test_exhausted_judge_parser_retries_keep_all_usage():
    import pytest

    model = GenericFakeChatModel(messages=iter([
        AIMessage(content="invalid", usage_metadata={
            "input_tokens": 10, "output_tokens": 2, "total_tokens": 12,
        }) for _ in range(3)
    ]))
    metrics = EvaluationMetrics()

    def invoke():
        model.invoke("test", config={"callbacks": [metrics]})
        return {"parsed": None}

    with pytest.raises(ValueError, match="after 3 attempts"), metrics:
        invoke_judge_with_retries(invoke)
    result = metrics.snapshot()
    assert result["executionStatus"] == "ERROR"
    assert result["modelCalls"] == 3
    assert result["usage"]["totalTokens"] == 36
