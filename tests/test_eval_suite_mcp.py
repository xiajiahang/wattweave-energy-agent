"""Suite worker -> production Agent/Adapter -> real isolated MCP, without LLM calls."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from wattweave_energy_agent.evaluation.suite.assets import ROOT, read_json, write_json
from wattweave_energy_agent.evaluation.suite.execution import run_suite
from wattweave_energy_agent.evaluation.suite.grading import View, grade_run, load_outcome
from wattweave_energy_agent.evaluation.suite.legacy import runner_module
from wattweave_energy_agent.evaluation.suite.models import SuiteConfig

GENERATOR = os.environ.get("WATTWEAVE_PLANT_DATA_GENERATOR_ROOT")
SERVICE = os.environ.get("WATTWEAVE_PLANT_TOOL_SERVICE_ROOT")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not GENERATOR or not SERVICE, reason="Explicit sibling paths required"),
]
pytest_plugins = ["tests.test_eval_suite_execution"]


def test_real_mcp_per_turn_clock_and_fixture_isolation(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    assert GENERATOR and SERVICE
    scenario = tmp_path / "same-plant.yaml"
    source = (Path(SERVICE) / "tests/fixtures/integration-scenario.yaml").read_text()
    assert "  context:\n" in source
    scenario.write_text(
        source.replace("  context:\n", "  context:\n    plantId: plant-suite-fixed\n", 1)
    )
    database = tmp_path / "fixture.db"
    plant_id = runner_module()._build_database(Path(GENERATOR), scenario, database)
    write_json(
        tmp_path / "trusted.json",
        {
            "userId": "suite_user",
            "plantId": plant_id,
            "timezone": "Asia/Shanghai",
            "fixtureRef": "fixture",
        },
    )
    next_database = tmp_path / "next-fixture.db"
    next_plant_id = runner_module()._build_database(
        Path(GENERATOR),
        scenario,
        next_database,
        shift_days=1,
    )
    assert next_plant_id == plant_id
    case = read_json(suite_inputs.dataset)[0]
    case["turns"][0]["clock"] = "2026-09-08T19:30:00+08:00"
    case["turns"][1]["clock"] = "2026-09-09T20:00:00+08:00"
    case["turns"][1]["fixtureRef"] = "next-fixture"
    case["expected"] = [
        {
            "assertionId": "context",
            "scope": {"turnId": "t1"},
            "grader": "calls_tool",
            "params": {"tool": "get_plant_context"},
        },
        {
            "assertionId": "snapshot",
            "scope": {"turnId": "t2"},
            "grader": "calls_tool",
            "params": {"tool": "get_plant_snapshot"},
        },
        {
            "assertionId": "context-identity",
            "scope": {"turnId": "t1"},
            "grader": "tool_result",
            "params": {"tool": "get_plant_context", "path": "timezone", "equals": "Asia/Shanghai"},
        },
    ]
    dataset = tmp_path / "mcp-cases.json"
    write_json(dataset, [case])
    script = {
        "reserve": {
            "t1": [
                {
                    "content": "",
                    "tool_calls": [{"name": "get_plant_context", "args": {}, "id": "context"}],
                },
                {"content": "取得静态信息。"},
            ],
            "t2": [
                {
                    "content": "",
                    "tool_calls": [
                        {"name": "get_plant_snapshot", "args": {}, "id": "snapshot"},
                        {"name": "get_current_time", "args": {}, "id": "clock"},
                    ],
                },
                {"content": "取得当前信息。"},
            ],
        }
    }
    write_json(tmp_path / "mcp-script.json", script)
    cfg = suite_inputs.model_copy(
        update={
            "dataset": dataset,
            "harness_mode": "LIVE_MCP",
            "tool_service_root": Path(SERVICE),
            "repetitions": {"reserve": 1},
            "assets": {
                "env": tmp_path / "trusted.json",
                "fixture": database,
                "next-fixture": next_database,
                "script": tmp_path / "mcp-script.json",
                "prompt": ROOT / "agents/home-energy-agent/system-prompt.md",
                "skills": ROOT / "skills",
                "shared": ROOT / "shared",
            },
        }
    )
    run = tmp_path / "mcp-run"
    result = run_suite(cfg, run)
    assert result["trials"][0]["observation"] == "COMPLETE", result
    trial = run / "trials/reserve/trial-001"
    view = View(trial, load_outcome(trial))
    requests = [e for e in view.events if e["kind"] == "backend.requested"]
    assert [e["payload"]["name"] for e in requests] == ["get_plant_context", "get_plant_snapshot"]
    assert all(e.get("toolCallId") for e in requests)
    assert all(e["payload"]["arguments"]["plantId"] == plant_id for e in requests)
    assert all(
        "plantId" not in e["payload"].get("args", {})
        for e in view.events
        if e["kind"] == "tool.proposed"
    )
    snapshot = next(
        e for e in view.events if e["kind"] == "backend.returned" and e["turnId"] == "t2"
    )
    assert snapshot["payload"]["output"]["components"]["ess"]["dataStatus"] == "STALE"
    assert (
        snapshot["payload"]["output"]["components"]["ess"]["updatedAt"]
        == "2026-09-09T19:30:00+08:00"
    )
    model = [e for e in view.events if e["kind"] == "model.started" and e["turnId"] == "t2"][-1]
    assert "20:00:00" in json.dumps(model["payload"], ensure_ascii=False)
    grade = grade_run(run, tmp_path / "mcp-grading")
    assert grade["trials"][0]["response"] == "PASS", grade["trials"][0]["results"]
