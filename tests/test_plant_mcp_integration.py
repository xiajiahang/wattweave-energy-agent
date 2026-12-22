"""Real Streamable HTTP round trip from an Agent Tool to a Generator fixture."""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import sqlite3
import subprocess
import time
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from tests.conftest import FakeToolChatModel, make_ctx
from wattweave_energy_agent.agent import create_home_energy_agent
from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.tools.mcp_adapter import StreamableHttpPlantMcpClient

GENERATOR_ENV = "WATTWEAVE_PLANT_DATA_GENERATOR_ROOT"
TOOL_SERVICE_ENV = "WATTWEAVE_PLANT_TOOL_SERVICE_ROOT"
GENERATOR_ROOT_TEXT = os.environ.get(GENERATOR_ENV)
TOOL_SERVICE_ROOT_TEXT = os.environ.get(TOOL_SERVICE_ENV)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not GENERATOR_ROOT_TEXT or not TOOL_SERVICE_ROOT_TEXT,
        reason=f"set {GENERATOR_ENV} and {TOOL_SERVICE_ENV}",
    ),
]


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _build_generator_database(database: Path, scenario_path: Path | None = None) -> str:
    generator = Path(GENERATOR_ROOT_TEXT or "")
    tool_service = Path(TOOL_SERVICE_ROOT_TEXT or "")
    python = generator / ".venv" / "bin" / "python"
    scenario = scenario_path or tool_service / "tests" / "fixtures" / "integration-scenario.yaml"
    script = """
from pathlib import Path
from sqlalchemy import create_engine
from wattweave_plant_data.compiler import compile_scenario
from wattweave_plant_data.contracts import ContractCatalog
from wattweave_plant_data.loader import load_scenario
from wattweave_plant_data.storage import Base, SqlAlchemyFixtureRepository

root = Path(__import__('sys').argv[1])
scenario_path = Path(__import__('sys').argv[2])
database = Path(__import__('sys').argv[3])
scenario = load_scenario(scenario_path)
catalog = ContractCatalog.load(root / 'contracts' / 'home-energy-plant')
bundle = compile_scenario(
    scenario, catalog=catalog, templates_directory=root / 'scenarios' / 'templates'
)
plant_id = bundle.documents['context']['plantId']
engine = create_engine(f'sqlite:///{database}')
Base.metadata.create_all(engine)
repository = SqlAlchemyFixtureRepository(engine)
repository.register_plant(plant_id, 'TEST')
repository.apply(bundle, scenario, catalog)
print(plant_id)
"""
    completed = subprocess.run(  # noqa: S603 -- explicit sibling venv executable
        [str(python), "-c", script, str(generator), str(scenario), str(database)],
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip().splitlines()[-1]


def test_live_eval_fixture_snapshot_keeps_scenario_observation_time(tmp_path: Path) -> None:
    script = Path(__file__).parents[1] / "evals/home-energy-plant/scripts/run-live-mcp-e2e.py"
    spec = importlib.util.spec_from_file_location("run_live_mcp_e2e", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    database = tmp_path / "eval-plant.db"
    module._build_database(
        generator_root=Path(GENERATOR_ROOT_TEXT or ""),
        scenario=Path(TOOL_SERVICE_ROOT_TEXT or "") / "tests/fixtures/integration-scenario.yaml",
        database=database,
    )
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT effective_at FROM plant_snapshot_documents LIMIT 1"
        ).fetchone()
    assert row is not None
    assert str(row[0]).startswith("2026-09-08 11:30:00")


def _wait_ready(port: int, process: subprocess.Popen[str]) -> None:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise AssertionError(f"Tool Service exited early: {process.stderr.read()}")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.1)
    raise AssertionError("Tool Service did not become ready.")


TOOL_ARGUMENTS = {
    "get_plant_context": {},
    "get_plant_snapshot": {},
    "get_plant_configuration": {},
    "get_plant_timeseries": {
        "signals": ["batterySoc"],
        "start": "2026-09-08T18:30:00+08:00",
        "end": "2026-09-08T19:30:00+08:00",
    },
    "get_plant_events": {
        "start": "2026-09-08T18:30:00+08:00",
        "end": "2026-09-08T19:30:00+08:00",
    },
    "get_plant_statistics": {
        "start": "2026-09-08T18:30:00+08:00",
        "end": "2026-09-08T19:30:00+08:00",
        "metrics": ["gridImportEnergy", "pvEnergy"],
    },
    "diagnose_plant_behavior": {
        "diagnosticType": "ESS_NOT_DISCHARGING",
        "time": {"target": {"kind": "OBSERVATION", "observedAt": "2026-09-08T19:30:00+08:00"}},
    },
}


TOOL_ARGUMENTS["energy_composition"] = {
    "start": "2026-09-08T17:30:00+08:00",
    "end": "2026-09-08T19:30:00+08:00",
    "metrics": ["loadEnergy"],
    "composition": {"metric": "loadEnergy", "scope": "PERIOD"},
}
TOOL_ARGUMENTS["signed_power"] = {
    "start": "2026-09-08T19:10:00+08:00",
    "end": "2026-09-08T19:30:00+08:00",
    "signals": ["gridPower", "batteryPower"],
}

TOOL_ARGUMENTS["timeseries_summary"] = {**TOOL_ARGUMENTS["signed_power"], "responseMode": "SUMMARY"}
TOOL_ARGUMENTS["minute_trend"] = {
    "start": "2026-10-02T19:00:00+08:00",
    "end": "2026-10-02T20:00:00+08:00",
    "metrics": ["loadEnergy"],
    "breakdown": {
        "groupBy": "TIME",
        "focus": "TREND",
        "metric": "loadEnergy",
        "granularity": "MINUTE",
        "bucketMinutes": 5,
    },
}
TOOL_ARGUMENTS["event_summary"] = {
    "start": "2026-10-02T19:00:00+08:00",
    "end": "2026-10-02T20:00:00+08:00",
    "levels": ["INFO"],
    "responseMode": "SUMMARY",
}
TOOL_ARGUMENTS["event_points"] = {**TOOL_ARGUMENTS["event_summary"], "responseMode": "DETAIL"}


TOOL_ARGUMENTS["bucket_composition"] = {
    "start": "2026-09-08T17:30:00+08:00",
    "end": "2026-09-08T19:30:00+08:00",
    "metrics": ["loadEnergy"],
    "composition": {"metric": "loadEnergy", "scope": "TIME_BUCKETS"},
    "breakdown": {
        "groupBy": "TIME",
        "focus": "TREND",
        "metric": "loadEnergy",
        "granularity": "DAY",
    },
}
TOOL_ARGUMENTS["bucket_comparison"] = {
    "start": "2026-09-08T17:30:00+08:00",
    "end": "2026-09-08T19:30:00+08:00",
    "metrics": ["loadEnergy"],
    "comparison": {
        "mode": "SPECIFIED_PERIOD",
        "start": "2026-09-07T17:30:00+08:00",
        "end": "2026-09-07T19:30:00+08:00",
    },
    "breakdown": {"groupBy": "TIME", "focus": "TREND", "metric": "loadEnergy"},
}
TOOL_ARGUMENTS["price_series"] = {
    "start": "2026-09-08T00:00:00+08:00",
    "end": "2026-09-09T00:00:00+08:00",
    "priceAnalysis": "PRICE_SERIES",
}


@pytest.mark.parametrize("tool_name", list(TOOL_ARGUMENTS))
def test_generator_fixture_reaches_agent_tool_message(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    tool_name: str,
) -> None:
    tool_service = Path(TOOL_SERVICE_ROOT_TEXT or "")
    database = tmp_path / "plant.db"
    case = tool_name
    arguments = TOOL_ARGUMENTS[case]
    scenario = None
    if case in {"energy_composition", "signed_power", "timeseries_summary"}:
        scenario = (
            Path(GENERATOR_ROOT_TEXT or "")
            / "scenarios/status"
            / (
                "interval-energy-composition.yaml"
                if case == "energy_composition"
                else "evening-seven-signal-trend.yaml"
            )
        )
        tool_name = (
            "get_plant_statistics" if case == "energy_composition" else "get_plant_timeseries"
        )
    if case in {"minute_trend", "event_summary", "event_points"}:
        scenario = (
            Path(GENERATOR_ROOT_TEXT or "") / "scenarios/status/context-budget-minute-events.yaml"
        )
        tool_name = "get_plant_statistics" if case == "minute_trend" else "get_plant_events"
    if case in {"bucket_composition", "bucket_comparison", "price_series"}:
        scenario = (
            Path(GENERATOR_ROOT_TEXT or "")
            / "scenarios/status/statistics-comparison-composition-tariff.yaml"
        )
        tool_name = "get_plant_statistics"

    plant_id = _build_generator_database(database, scenario)
    port = _free_port()
    executable = tool_service / ".venv" / "bin" / "wattweave-plant-tool-service"
    environment = {
        **os.environ,
        "WATTWEAVE_PLANT_DB_PATH": str(database),
        "WATTWEAVE_PLANT_PLANT_ID": plant_id,
        "WATTWEAVE_PLANT_TRANSPORT": "http",
        "WATTWEAVE_PLANT_HTTP_HOST": "127.0.0.1",
        "WATTWEAVE_PLANT_HTTP_PORT": str(port),
    }
    process = subprocess.Popen(  # noqa: S603 -- explicit sibling venv executable
        [str(executable)],
        env=environment,
        cwd=tool_service,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        _wait_ready(port, process)

        class RecordingModel(FakeToolChatModel):
            received_prompts: list[list] = []

            def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # noqa: ANN001, ANN003
                self.received_prompts.append(list(messages))
                return super()._generate(messages, stop, run_manager, **kwargs)

        model = RecordingModel(
            messages=iter(
                [
                    AIMessage(
                        content="",
                        tool_calls=[
                            {
                                "name": tool_name,
                                "args": arguments,
                                "id": "call-1",
                            }
                        ],
                    ),
                    AIMessage(content="已读取家庭电站信息。"),
                ]
            )
        )
        monkeypatch.setattr(
            "wattweave_energy_agent.agent._build_model",
            lambda settings: model,
        )
        handle = create_home_energy_agent(
            settings=Settings(
                harness_mode="LIVE_MCP",
                openai_api_key="sk-test",
            ),
            plant_mcp_client=StreamableHttpPlantMcpClient(f"http://127.0.0.1:{port}/mcp"),
        )

        response = handle.invoke(
            {"messages": [{"role": "user", "content": "我的系统配置是什么？"}]},
            make_ctx(plant_id=plant_id),
        )
        tool_messages = [
            message
            for prompt in model.received_prompts
            for message in prompt
            if isinstance(message, ToolMessage)
        ]

        assert response.message == "已读取家庭电站信息。"
        assert tool_messages
        result = json.loads(tool_messages[-1].content)
        result = result.get("data", result)
        if case == "bucket_composition":
            assert result["composition"]["buckets"][0]["status"] == "READY"
        elif case == "bucket_comparison":
            assert result["comparison"]["alignment"]["pairs"]
        elif case == "price_series":
            assert len(result["priceEvidence"]["intervals"]) == 96
            assert result["priceEvidence"]["intervals"][44]["importPrice"] == -0.03
        elif case == "minute_trend":
            assert len(result["breakdown"]["items"]) == 12
            assert sum(row["value"] for row in result["breakdown"]["items"]) == pytest.approx(4.2)
            assert "MINUTE" in json.dumps(model.bound_tool_schemas)
        elif case == "event_summary":
            assert result["summary"]["groups"] == [
                {"level": "INFO", "subject": "ESS", "status": "OCCURRED", "count": 2}
            ]
            assert "events" not in result
        elif case == "event_points":
            assert result["totalEvents"] == 2
            assert all(row["lifecycleKind"] == "POINT" for row in result["events"])
        elif case == "timeseries_summary":
            assert result["responseMode"] == "SUMMARY"
            assert "points" not in result and "sampling" not in result
        elif case == "energy_composition":
            assert result["composition"]["status"] == "READY"
            assert result["composition"]["totalValue"] == 6
            assert [row["value"] for row in result["composition"]["components"]] == [0, 2, 4]
            assert "Include metric in metrics" in json.dumps(model.bound_tool_schemas)
        elif case == "signed_power":
            assert result["summary"]["gridPower"]["max"]["value"] == 1
            assert result["summary"]["batteryPower"]["min"]["value"] == 1
            assert "positive discharge, negative charge" in json.dumps(model.bound_tool_schemas)
        elif tool_name == "get_plant_context":
            assert set(result) == {"name", "timezone", "currency", "systemSpecs"}
            assert result["systemSpecs"]["batteryCapacityKwh"] == 10
        elif tool_name == "get_plant_snapshot":
            assert set(result) == {"components", "energyFlow"}
            assert result["components"]["ess"]["properties"]["socPercent"] == 50
            assert result["components"]["grid"]["properties"] == {
                "activePowerKw": 2,
                "direction": "IMPORTING",
            }
            assert result["components"]["pv"]["updatedAt"] == "2026-09-08T19:30:00+08:00"
            assert "maxAgeSeconds" not in json.dumps(model.bound_tool_schemas)
        elif tool_name == "get_plant_configuration":
            assert result["strategy"] == "SELF_CONSUMPTION"
            assert result["battery"]["backupReserveSocPercent"] == 20
        elif tool_name == "get_plant_timeseries":
            assert result["summary"]["batterySoc"]["coverage"]["availableSourcePoints"] > 0
            assert len(result["points"]) <= 96
        elif tool_name == "get_plant_events":
            assert result["totalEvents"] == 1
            assert result["events"][0]["type"] == "ESS_LIMIT_REACHED"
        elif tool_name == "get_plant_statistics":
            assert {metric["name"] for metric in result["metrics"]} == {
                "gridImportEnergy",
                "pvEnergy",
            }
            assert (
                next(metric for metric in result["metrics"] if metric["name"] == "pvEnergy")[
                    "value"
                ]
                is None
            )
        else:
            assert result["diagnosticType"] == "ESS_NOT_DISCHARGING"
            assert result["outcome"]["code"]
        model_schemas = json.dumps(model.bound_tool_schemas, sort_keys=True)
        assert "plantId" not in model_schemas
        assert "plant_id" not in model_schemas
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_actual_soc_detail_presentation_snapshot(tmp_path: Path, monkeypatch) -> None:
    """Real Generator + MCP evidence survives offload and drives SDK custom data."""
    from langchain_core.messages import HumanMessage
    from langgraph.store.memory import InMemoryStore

    from wattweave_energy_agent.context import AgentRuntimeContext
    from wattweave_energy_agent.presentation.storage import KINDS, namespace, stable_id

    service = Path(TOOL_SERVICE_ROOT_TEXT or "")
    scenario = Path(GENERATOR_ROOT_TEXT or "") / "scenarios/status/evening-seven-signal-trend.yaml"
    plant_id = _build_generator_database(tmp_path / "presentation.db", scenario)
    port = _free_port()
    process = subprocess.Popen(  # noqa: S603 -- explicit sibling executable
        [str(service / ".venv/bin/wattweave-plant-tool-service")],
        cwd=service,
        env={
            **os.environ,
            "WATTWEAVE_PLANT_DB_PATH": str(tmp_path / "presentation.db"),
            "WATTWEAVE_PLANT_PLANT_ID": plant_id,
            "WATTWEAVE_PLANT_TRANSPORT": "http",
            "WATTWEAVE_PLANT_HTTP_HOST": "127.0.0.1",
            "WATTWEAVE_PLANT_HTTP_PORT": str(port),
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        _wait_ready(port, process)
        ref = stable_id("result", "soc-real-query")
        model = FakeToolChatModel(
            messages=iter(
                [
                    AIMessage(
                        id="query",
                        content="",
                        tool_calls=[
                            dict(
                                name="get_plant_timeseries",
                                args={
                                    **TOOL_ARGUMENTS["signed_power"],
                                    "signals": ["batterySoc"],
                                    "responseMode": "DETAIL",
                                },
                                id="soc-real-query",
                            )
                        ],
                    ),
                    AIMessage(
                        id="show",
                        content="SOC 的变化如下。",
                        tool_calls=[
                            dict(
                                name="present_energy_trend",
                                args=dict(result_ref=ref, series=[dict(metric="batterySoc")]),
                                id="soc-real-chart",
                            )
                        ],
                    ),
                    AIMessage(id="final", content="已展示该时段的变化。"),
                ]
            )
        )
        monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda _: model)
        ctx = AgentRuntimeContext(
            "test-user", plant_id, "Asia/Shanghai", conversation_id="real-soc"
        )
        store = InMemoryStore()
        handle = create_home_energy_agent(
            settings=Settings(
                _env_file=None,
                harness_mode="LIVE_MCP",
                WATTWEAVE_AGENT_TOOL_TOKEN_LIMIT_BEFORE_EVICT=256,
            ),
            store=store,
            plant_mcp_client=StreamableHttpPlantMcpClient(f"http://127.0.0.1:{port}/mcp"),
        )
        config = {"configurable": {"thread_id": "real-soc"}}
        chunks = list(
            handle.agent.stream(
                {"messages": [HumanMessage(id="human-real", content="昨晚 SOC 变化")]},
                context=ctx.for_turn(),
                config=config,
                stream_mode=["custom", "values"],
                durability="sync",
            )
        )
        ready = [c for mode, c in chunks if mode == "custom" and c.get("status") == "READY"]
        assert len(ready) == 1, chunks
        record = store.get(namespace(ctx, KINDS[0]), ref)
        assert record is not None
        raw = record.value["data"]
        assert ready[0]["payload"]["period"] == raw["period"]
        assert ready[0]["payload"]["series"][0]["points"] == [
            {"time": p["time"], "value": p.get("batterySoc")} for p in raw["points"]
        ]
        assert len(raw["points"]) <= 96
        replies = [
            m
            for m in handle.agent.get_state(config).values["messages"]
            if isinstance(m, ToolMessage)
        ]
        assert ref in replies[0].content
        assert json.loads(replies[1].content)["status"] == "READY"
    finally:
        process.terminate()
        process.wait(timeout=10)
