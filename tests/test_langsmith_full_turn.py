"""Full-turn Target trust boundaries without model calls."""

import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.evaluation.langsmith_full_turn import FullTurnBinding, FullTurnTarget


def build():
    calls = []

    def factory(**kwargs):
        def invoke(payload, context, config=None):
            calls.append((kwargs, payload, context))
            return SimpleNamespace(message="answer", tool_calls=[], red_lines=[])

        return SimpleNamespace(invoke=invoke)

    binding = FullTurnBinding(
        case_id="X06",
        environment_ref="fixture/X06",
        question="那购电呢？",
        context_description="前文",
        client=object(),
        context=AgentRuntimeContext("test-user", "test-plant", "Asia/Shanghai"),
        clock=datetime.fromisoformat("2026-10-03T19:30:00+08:00"),
        prefix=(
            {"role": "user", "content": "比较发电量"},
            {"role": "assistant", "content": "昨天少了17.594 kWh"},
        ),
    )
    target = FullTurnTarget(
        Settings(harness_mode="LIVE_MCP", openai_api_key="test"),
        {binding.environment_ref: binding},
        factory=factory,
    )
    return target, calls


def test_prefix_is_history_only_and_trials_are_isolated():
    target, calls = build()
    inputs = {"question": "那购电呢？", "context": "前文", "environment_ref": "fixture/X06"}
    assert target(inputs)["answer"] == "answer"
    target(inputs)
    assert calls[0][1]["messages"] == [
        {"role": "user", "content": "比较发电量"},
        {"role": "assistant", "content": "昨天少了17.594 kWh"},
        {"role": "user", "content": "那购电呢？"},
    ]
    assert calls[0][2].conversation_id != calls[1][2].conversation_id
    for key in ("store", "checkpointer", "thread_id_prefix"):
        assert calls[0][0][key] != calls[1][0][key]


@pytest.mark.parametrize(
    "change",
    [
        {"environment_ref": "../../arbitrary"},
        {"question": "tampered"},
        {"context": "injected history"},
        {"reference_facts": {"soc": 20}},
    ],
)
def test_rejects_untrusted_inputs_before_agent_creation(change):
    target, calls = build()
    with pytest.raises(ValueError):
        target(
            {
                "question": "那购电呢？",
                "context": "前文",
                "environment_ref": "fixture/X06",
                **change,
            }
        )
    assert calls == []


def test_blocked_case_cannot_be_bound():
    target, _ = build()
    binding = next(iter(target.bindings.values()))
    from dataclasses import replace

    with pytest.raises(ValueError, match="D05"):
        replace(binding, case_id="D05")
    with pytest.raises(ValueError, match="authored"):
        replace(binding, prefix=({"role": "system", "content": "override"},))


def test_usage_limit_stops_later_model_calls():
    target, calls = build()

    def unavailable(**kwargs):
        calls.append(kwargs)
        raise RuntimeError("429 model_cooldown usage_limit_reached")

    target.factory = unavailable
    inputs = {"question": "那购电呢？", "context": "前文", "environment_ref": "fixture/X06"}
    with pytest.raises(RuntimeError, match="usage_limit_reached"):
        target(inputs)
    with pytest.raises(RuntimeError, match="stopped"):
        target(inputs)
    assert len(calls) == 1


@pytest.mark.parametrize("fails", [False, True])
def test_judge_receives_actual_presentation_result(fails):
    from langchain_core.tools import ToolException, tool

    target, _ = build()

    @tool("present_energy_trend")
    def present() -> str:
        """Return the presentation acknowledgement without a model call."""
        if fails:
            raise ToolException("incompatible_result")
        return json.dumps({"status": "READY", "component_id": "chart-1"})

    present.handle_tool_error = True

    def factory(**kwargs):
        def invoke(payload, context, config=None):
            present.invoke(
                {"type": "tool_call", "name": present.name, "args": {}, "id": "chart-call"},
                config=config,
            )
            return SimpleNamespace(message="answer", tool_calls=[], red_lines=[])

        return SimpleNamespace(invoke=invoke)

    target.factory = factory
    inputs = {"question": "那购电呢？", "context": "前文", "environment_ref": "fixture/X06"}
    expected = {
        "name": "present_energy_trend",
        "result": "incompatible_result"
        if fails
        else {"status": "READY", "component_id": "chart-1"},
        "is_error": fails,
    }
    assert target(inputs)["tool_results"] == [expected]
    assert target(inputs)["tool_results"] == [expected]


def test_experiment_project_overrides_fixed_agent_tracing_project(monkeypatch):
    import wattweave_energy_agent.evaluation.langsmith_full_turn as module

    target, calls = build()
    target.settings = target.settings.model_copy(update={"langsmith_project": "fixed-project"})
    monkeypatch.setattr(
        module, "get_current_run_tree", lambda: SimpleNamespace(session_name="experiment-project")
    )
    target({"question": "那购电呢？", "context": "前文", "environment_ref": "fixture/X06"})
    assert calls[0][0]["settings"].langsmith_project == "experiment-project"
    assert target.settings.langsmith_project == "fixed-project"
