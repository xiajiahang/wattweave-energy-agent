"""Presentation keeps the model's exact evidence and durable display identity."""

import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGenerationChunk
from langgraph.store.memory import InMemoryStore

from tests.conftest import FakeToolChatModel
from tests.test_plant_mcp_adapter import FakePlantMcpClient
from wattweave_energy_agent.agent import create_home_energy_agent
from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.presentation.contracts import (
    PresentationError,
    available,
    project,
    validate,
)
from wattweave_energy_agent.presentation.storage import (
    KINDS,
    awrap_result,
    events_for_answer,
    namespace,
    put_immutable,
    stable_id,
    wrap_result,
)
from wattweave_energy_agent.tools.mcp_adapter import McpCallResult


class StreamingToolModel(FakeToolChatModel):
    """GenericFakeChatModel omits tool calls in its streaming implementation."""

    def _stream(self, messages, stop=None, run_manager=None, **kwargs):
        m = next(self.messages)
        yield ChatGenerationChunk(
            message=AIMessageChunk(
                content=m.content,
                id=m.id,
                tool_call_chunks=[
                    {
                        "name": c["name"],
                        "args": json.dumps(c["args"]),
                        "id": c["id"],
                        "index": i,
                        "type": "tool_call_chunk",
                    }
                    for i, c in enumerate(m.tool_calls)
                ],
                chunk_position="last",
            )
        )


def soc_data():
    coverage = dict(
        expectedSourcePoints=36,
        availableSourcePoints=36,
        missingPeriodCount=0,
        missingPeriodsComplete=True,
        missingPeriods=[],
    )
    points = [
        dict(time=f"2026-09-26T{t}:00+08:00", batterySoc=v)
        for t, v in [("18:00", 80), ("19:30", 55), ("20:55", 40)]
    ]
    return dict(
        period=dict(
            start="2026-09-26T18:00:00+08:00",
            end="2026-09-26T21:00:00+08:00",
            timezone="Asia/Shanghai",
            endExclusive=True,
        ),
        responseMode="DETAIL",
        sampling=dict(
            mode="ADAPTIVE",
            sourceInterval="5m",
            returnedPointCount=3,
            summaryBasis="FULL_SOURCE_SERIES",
        ),
        summary=dict(
            batterySoc=dict(
                unit="%",
                coverage=coverage,
                first={"time": points[0]["time"], "value": 80},
                last={"time": points[-1]["time"], "value": 40},
                minimum={"time": points[-1]["time"], "value": 40},
                maximum={"time": points[0]["time"], "value": 80},
                changePercentagePoints=-40,
            )
        ),
        points=points,
    )


@pytest.fixture
def ctx():
    return AgentRuntimeContext(
        "private-user", "private-plant", "Asia/Shanghai", conversation_id="chat"
    )


def test_snapshot_immutable_and_projection_exact(ctx):
    store = InMemoryStore()
    data = soc_data()
    wrapped = wrap_result(store, ctx, "get_plant_timeseries", data, "q1")
    saved = store.get(namespace(ctx, KINDS[0]), wrapped["presentation"]["result_ref"])
    assert saved.value["data"] == data
    payload = project(
        "present_energy_trend", saved.value["data"], {"series": [{"metric": "batterySoc"}]}, "zh"
    )
    assert payload["series"][0]["points"] == [
        {"time": p["time"], "value": p["batterySoc"]} for p in data["points"]
    ]
    assert payload["period"] == data["period"]
    assert payload["series"][0]["coverage"] == data["summary"]["batterySoc"]["coverage"]
    data["points"][0]["batterySoc"] = 10
    assert saved.value["data"]["points"][0]["batterySoc"] == 80
    conflict = wrap_result(store, ctx, "get_plant_timeseries", data, "q1")
    assert "result_ref" not in conflict["presentation"]
    other = AgentRuntimeContext(
        "private-user", "private-plant", "Asia/Shanghai", conversation_id="other"
    )
    assert store.get(namespace(other, KINDS[0]), wrapped["presentation"]["result_ref"]) is None
    with pytest.raises(PresentationError):
        put_immutable(store, namespace(ctx, KINDS[0]), wrapped["presentation"]["result_ref"], {})


def test_no_reference_for_summary_total_diagnosis_or_missing_data():
    data = soc_data()
    data.update(responseMode="SUMMARY")
    data.pop("points")
    data.pop("sampling")
    assert available("get_plant_timeseries", data) == []
    assert available("get_plant_statistics", {"metrics": []}) == []
    assert available("diagnose_plant_behavior", {"outcome": {}}) == []
    data = soc_data()
    for p in data["points"]:
        p["batterySoc"] = None
    assert available("get_plant_timeseries", data) == []


@pytest.mark.parametrize(
    "series", [[{"metric": "guess"}], [{"metric": "batterySoc"}, {"metric": "batterySoc"}]]
)
def test_invalid_selection_never_silently_filtered(series):
    with pytest.raises(PresentationError):
        project("present_energy_trend", soc_data(), {"series": series}, "en")


async def test_graph_snapshot_offload_read_custom_and_order(monkeypatch, ctx):
    data = soc_data()
    ref = stable_id("result", "q1")
    model = FakeToolChatModel(
        messages=iter(
            [
                AIMessage(
                    id="query",
                    content="读取数据",
                    tool_calls=[
                        dict(
                            name="get_plant_timeseries",
                            args=dict(
                                signals=["batterySoc"],
                                start=data["period"]["start"],
                                end=data["period"]["end"],
                            ),
                            id="q1",
                        )
                    ],
                ),
                AIMessage(
                    id="read",
                    content="",
                    tool_calls=[
                        dict(
                            name="read_file",
                            args=dict(
                                file_path=f"/artifacts/presentation_results/{ref}.json",
                                offset=25,
                                limit=10,
                            ),
                            id="r1",
                        )
                    ],
                ),
                AIMessage(
                    id="intro",
                    content="<think>private reasoning</think>SOC 下降 40 个百分点。",
                    tool_calls=[
                        dict(
                            name="present_energy_trend",
                            args=dict(result_ref=ref, series=[dict(metric="batterySoc")]),
                            id="p1",
                        ),
                        dict(
                            name="present_energy_trend",
                            args=dict(result_ref=ref, series=[dict(metric="batterySoc")]),
                            id="p2",
                        ),
                    ],
                ),
                AIMessage(id="end", content="主要下降发生在晚间。"),
            ]
        )
    )
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda _: model)
    store = InMemoryStore()
    handle = create_home_energy_agent(
        settings=Settings(
            _env_file=None,
            harness_mode="LIVE_MCP",
            WATTWEAVE_AGENT_TOOL_TOKEN_LIMIT_BEFORE_EVICT=256,
        ),
        plant_mcp_client=FakePlantMcpClient(McpCallResult(data, False)),
        store=store,
    )
    config = {"configurable": {"thread_id": "test-chat"}}
    events = [
        (mode, c)
        async for mode, c in handle.agent.astream(
            {"messages": [HumanMessage(id="human", content="昨晚 SOC 如何变化？")]},
            context=ctx.for_turn(),
            config=config,
            stream_mode=["values", "custom"],
            durability="sync",
        )
    ]
    custom = [c for mode, c in events if mode == "custom"]
    ready = [e for e in custom if e.get("status") == "READY"]
    assert len(ready) == 2, custom
    # Parallel tools may finish in either order. Verify the slot assigned to each call.
    answer_id = stable_id("answer", "human")
    assert {e["block_id"]: e["order"] for e in ready} == {
        stable_id("component", f"{answer_id}:p1"): 1,
        stable_id("component", f"{answer_id}:p2"): 2,
    }
    assert ready[0]["block_id"] != ready[1]["block_id"]
    for e in custom:
        validate({"$ref": "#/$defs/customEvent"}, e)
    snapshot = await handle.agent.aget_state(config)
    replies = [m for m in snapshot.values["messages"] if isinstance(m, ToolMessage)]
    assert ref in replies[0].content
    assert "evidence_path" in replies[0].content
    assert "80" in replies[1].content and replies[1].status == "success", replies[1]
    assert "private-user" not in json.dumps(custom)
    answer = await store.aget(namespace(ctx, KINDS[2]), stable_id("answer", "human"))
    assert answer.value["status"] == "COMPLETE"
    assert [b["kind"] for b in answer.value["blocks"]] == ["text", "component", "component", "text"]
    restored = await events_for_answer(store, ctx, answer.key)
    assert restored == sorted(ready, key=lambda event: event["order"])
    assert set(model.bound_tool_schemas["present_energy_trend"]) == {"result_ref", "series"}
    assert set(model.bound_tool_schemas["present_energy_composition"]) == {"result_ref"}


def test_composition_preserves_all_paths_zero_and_shares():
    data = {
        "period": soc_data()["period"],
        "composition": dict(
            metric="loadEnergy",
            status="READY",
            unit="kWh",
            totalValue=6,
            components=[
                dict(**{"from": f, "to": "LOAD"}, value=v, sharePercent=s)
                for f, v, s in [("PV", 0, 0), ("GRID", 2, 33.333333), ("ESS", 4, 66.666667)]
            ],
        ),
    }
    payload = project("present_energy_composition", data, {}, "zh")
    assert [p["value"] for p in payload["components"]] == [0, 2, 4]
    assert [p["sharePercent"] for p in payload["components"]] == [0, 33.333333, 66.666667]
    assert payload["totalValue"] == 6
    data["composition"]["totalValue"] = 0
    for p in data["composition"]["components"]:
        p.update(value=0, sharePercent=None)
    assert all(
        p["sharePercent"] is None
        for p in project("present_energy_composition", data, {}, "en")["components"]
    )
    data["composition"].update(status="NOT_READY", components=[], totalValue=None)
    assert available("get_plant_statistics", data) == []
    with pytest.raises(PresentationError, match="unavailable"):
        project("present_energy_composition", data, {}, "en")


def test_bucket_null_and_precision_preserved_and_mixed_units_rejected():
    buckets = [
        dict(
            start="2026-10-04T00:00:00+08:00", end="2026-10-04T01:00:00+08:00", value=0, unit="kWh"
        ),
        dict(
            start="2026-10-04T01:00:00+08:00",
            end="2026-10-04T02:00:00+08:00",
            value=None,
            unit="kWh",
        ),
    ]
    data = dict(
        period=soc_data()["period"],
        breakdown=dict(
            groupBy="TIME", focus="TREND", metric="loadEnergy", granularity="HOUR", items=buckets
        ),
    )
    payload = project("present_energy_trend", data, dict(series=[dict(metric="loadEnergy")]), "en")
    assert payload["chartKind"] == "BUCKET_BAR"
    assert [b["value"] for b in payload["series"][0]["buckets"]] == [0, None]
    data = soc_data()
    data["summary"]["loadPower"] = {
        "unit": "kW",
        "coverage": data["summary"]["batterySoc"]["coverage"],
    }
    for p in data["points"]:
        p["loadPower"] = 3
    with pytest.raises(PresentationError) as error:
        project(
            "present_energy_trend",
            data,
            dict(series=[dict(metric="batterySoc"), dict(metric="loadPower")]),
            "en",
        )
    assert error.value.code == "INCOMPATIBLE_SERIES"


def test_readonly_view_listing_and_read_is_same_record(monkeypatch, ctx):
    from wattweave_energy_agent.presentation.backend import ResultBackend

    store = InMemoryStore()
    result = wrap_result(store, ctx, "get_plant_timeseries", soc_data(), "q1")
    backend = ResultBackend()
    monkeypatch.setattr(
        "deepagents.backends.store.get_runtime", lambda: SimpleNamespace(context=ctx, store=store)
    )
    monkeypatch.setattr("deepagents.backends.store.get_store", lambda: store)
    path = "/" + result["presentation"]["result_ref"] + ".json"
    assert json.loads(backend.read(path).file_data["content"]) == soc_data()
    assert backend.ls("/").entries[0]["path"] == path
    assert backend.glob("*.json", path="/").matches
    assert backend.grep("batterySoc", path="/").matches
    assert backend.write(path, "overwrite").error
    assert backend.delete(path).error
    assert backend.read("/../other.json").error


async def test_stop_retains_ready_cancels_unfilled_and_hides_orphans(ctx):
    from wattweave_energy_agent.presentation.lifecycle import build_manifest, event_base
    from wattweave_energy_agent.presentation.storage import afinish

    store = InMemoryStore()
    messages = [
        HumanMessage(id="h", content="test"),
        AIMessage(
            id="a",
            content="",
            tool_calls=[
                dict(name="present_energy_trend", args={}, id="p1"),
                dict(name="present_energy_trend", args={}, id="p2"),
            ],
        ),
    ]
    manifest = build_manifest(messages)
    assert manifest
    b = manifest["blocks"][0]
    ready = {
        **event_base(manifest, b),
        "revision": 2,
        "status": "READY",
        "payload": project(
            "present_energy_trend", soc_data(), dict(series=[dict(metric="batterySoc")]), "en"
        ),
    }
    store.put(namespace(ctx, KINDS[1]), b["block_id"], {"event": ready})
    # A component alone is not a visible historical answer.
    assert await events_for_answer(store, ctx, manifest["answer_id"]) == []
    store.put(namespace(ctx, KINDS[2]), manifest["answer_id"], manifest)
    await afinish(store, ctx, manifest["answer_id"], "STOPPED")
    restored = await events_for_answer(store, ctx, manifest["answer_id"])
    assert [e["status"] for e in restored] == ["READY", "CANCELED"]
    assert restored[0] == ready
    assert await afinish(store, ctx, manifest["answer_id"], "COMPLETE") == []


async def test_snapshot_write_failure_has_no_reference(ctx):
    class Unavailable(InMemoryStore):
        async def aput(self, *args, **kwargs):
            raise RuntimeError("storage interrupted")

    data = soc_data()
    wrapped = await awrap_result(Unavailable(), ctx, "get_plant_timeseries", data, "q1")
    assert wrapped["data"] == data
    assert "result_ref" not in wrapped["presentation"]


def test_frontend_types_are_generated_from_the_single_contract():
    import runpy
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    script = runpy.run_path(str(root / "scripts/generate_presentation_types.py"))
    assert (root / "frontend/src/state/presentationTypes.ts").read_text() == script["generated"]()


async def test_ready_write_failure_sends_no_ready_and_same_execution_can_recover(monkeypatch, ctx):
    from langchain.tools import ToolRuntime

    from wattweave_energy_agent.presentation.lifecycle import build_manifest
    from wattweave_energy_agent.presentation.tools import build_tools

    class FaultStore(InMemoryStore):
        fail = False

        async def aput(self, ns, key, value, **kwargs):
            if self.fail and ns[1] == KINDS[1]:
                raise RuntimeError("interrupted component write")
            return await super().aput(ns, key, value, **kwargs)

    store = FaultStore()
    wrapped = wrap_result(store, ctx, "get_plant_timeseries", soc_data(), "query")
    messages = [
        HumanMessage(id="h", content="SOC?"),
        AIMessage(
            id="a", content="", tool_calls=[dict(name="present_energy_trend", id="chart", args={})]
        ),
    ]
    manifest = build_manifest(messages)
    assert manifest
    store.put(namespace(ctx, KINDS[2]), manifest["answer_id"], manifest)
    emitted = []
    runtime = ToolRuntime(
        state={"messages": messages},
        context=ctx,
        config={},
        stream_writer=emitted.append,
        tool_call_id="chart",
        store=store,
    )
    tool = next(t for t in build_tools() if t.name == "present_energy_trend")
    args = dict(
        result_ref=wrapped["presentation"]["result_ref"],
        series=[dict(metric="batterySoc")],
        runtime=runtime,
    )
    store.fail = True
    outcome = await tool.ainvoke(args)
    assert outcome["status"] == "FAILED"
    assert not emitted
    store.fail = False
    outcome = await tool.ainvoke(args)
    assert outcome["status"] == "READY"
    assert len(emitted) == 1 and emitted[0]["status"] == "READY"
    assert await events_for_answer(store, ctx, manifest["answer_id"]) == emitted
    # Internal replay of the same call preserves its single durable snapshot.
    await tool.ainvoke(args)
    assert len(await events_for_answer(store, ctx, manifest["answer_id"])) == 1


def test_invoke_returns_all_visible_answer_text_not_only_last_message(monkeypatch, ctx):
    data = soc_data()
    ref = stable_id("result", "q-text")
    model = FakeToolChatModel(
        messages=iter(
            [
                AIMessage(
                    content="取数过程",
                    id="query",
                    tool_calls=[
                        dict(
                            name="get_plant_timeseries",
                            id="q-text",
                            args=dict(
                                signals=["batterySoc"],
                                start=data["period"]["start"],
                                end=data["period"]["end"],
                            ),
                        )
                    ],
                ),
                AIMessage(
                    content="<think>private</think>SOC 下降 40 个百分点。",
                    id="intro",
                    tool_calls=[
                        dict(
                            name="present_energy_trend",
                            id="chart",
                            args=dict(result_ref=ref, series=[dict(metric="batterySoc")]),
                        )
                    ],
                ),
                AIMessage(id="end", content="主要下降发生在晚间。"),
            ]
        )
    )
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda _: model)
    handle = create_home_energy_agent(
        settings=Settings(_env_file=None, harness_mode="LIVE_MCP"),
        plant_mcp_client=FakePlantMcpClient(McpCallResult(data, False)),
    )
    response = handle.invoke({"messages": [HumanMessage(id="human", content="昨晚 SOC?")]}, ctx)
    assert response.message == "SOC 下降 40 个百分点。\n\n主要下降发生在晚间。"
    assert "取数过程" not in response.message and "private" not in response.message


def test_registered_provider_schema_only_contains_reference_and_metric_choices():
    from langchain_core.utils.function_calling import convert_to_openai_tool

    from wattweave_energy_agent.presentation.tools import build_tools

    schemas = {t.name: convert_to_openai_tool(t)["function"]["parameters"] for t in build_tools()}
    trend = schemas["present_energy_trend"]
    assert trend["additionalProperties"] is False
    assert set(trend["properties"]) == {"result_ref", "series"}
    assert set(trend["properties"]["series"]["items"]["properties"]) == {"metric"}
    assert "$defs" not in trend
    assert "payload" not in json.dumps(schemas)


def test_extended_price_and_comparison_preserve_snapshot_boundaries():
    data = {
        "period": soc_data()["period"],
        "priceEvidence": {
            "purpose": "PRICE_SERIES",
            "status": "PARTIAL",
            "currency": "EUR",
            "priceUnit": "EUR/kWh",
            "intervalMinutes": 15,
            "intervals": [
                {
                    "start": "2026-10-04T18:00:00+08:00",
                    "end": "2026-10-04T18:15:00+08:00",
                    "importPrice": -0.1,
                },
                {
                    "start": "2026-10-04T18:15:00+08:00",
                    "end": "2026-10-04T18:30:00+08:00",
                    "importPrice": None,
                },
            ],
        },
    }
    result = project("present_energy_trend", data, {"series": [{"metric": "importPrice"}]}, "zh")
    assert result["intervals"][0]["value"] == -0.1
    assert result["intervals"][1]["value"] is None
    validate({"$ref": "#/$defs/priceTrend"}, result)


def test_paired_bucket_projection_uses_platform_indices_and_null():
    data = {
        "period": soc_data()["period"],
        "breakdown": {
            "groupBy": "TIME",
            "focus": "TREND",
            "metric": "loadEnergy",
            "granularity": "HOUR",
            "items": [
                {
                    "start": "2026-10-04T18:00:00+08:00",
                    "end": "2026-10-04T19:00:00+08:00",
                    "value": 2,
                    "unit": "kWh",
                }
            ],
        },
    }
    data["comparison"] = {
        "baselinePeriod": soc_data()["period"],
        "breakdown": {
            **data["breakdown"],
            "items": [{**data["breakdown"]["items"][0], "value": None}],
        },
        "alignment": {"mode": "PERIOD_OFFSET", "pairs": [{"targetIndex": 0, "baselineIndex": 0}]},
    }
    payload = project("present_energy_trend", data, {"series": [{"metric": "loadEnergy"}]}, "zh")
    assert payload["rows"][0]["target"]["value"] == 2
    assert payload["rows"][0]["baseline"]["value"] is None
    validate({"$ref": "#/$defs/comparisonTrend"}, payload)
    data["comparison"]["alignment"]["pairs"][0]["baselineIndex"] = 1
    with pytest.raises(PresentationError):
        project("present_energy_trend", data, {"series": [{"metric": "loadEnergy"}]}, "zh")


def test_bucket_composition_projection_keeps_unavailable_bucket():
    data = {
        "period": soc_data()["period"],
        "composition": {
            "scope": "TIME_BUCKETS",
            "metric": "loadEnergy",
            "unit": "kWh",
            "granularity": "HOUR",
            "buckets": [
                {
                    "start": "2026-10-04T18:00:00+08:00",
                    "end": "2026-10-04T19:00:00+08:00",
                    "status": "READY",
                    "totalValue": 2,
                    "components": [{"from": "GRID", "to": "LOAD", "value": 2, "sharePercent": 100}],
                },
                {
                    "start": "2026-10-04T19:00:00+08:00",
                    "end": "2026-10-04T20:00:00+08:00",
                    "status": "NOT_READY",
                    "totalValue": None,
                    "components": [],
                },
            ],
        },
    }
    result = project("present_energy_composition", data, {}, "zh")
    assert result["buckets"][1]["status"] == "NOT_READY"
    assert result["buckets"][1]["totalValue"] is None
    validate({"$ref": "#/$defs/stackComposition"}, result)
