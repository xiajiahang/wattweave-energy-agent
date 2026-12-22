"""Cross-repository aggregate-diagnosis acceptance over real MCP."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import time
from pathlib import Path

import pytest

from wattweave_energy_agent.evaluation.diagnosis import (
    DiagnosisCase,
    load_diagnosis_cases,
)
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

DATASET = (
    Path(__file__).parents[1]
    / "evals/home-energy-plant/diagnosis-e2e/smoke-v1.jsonl"
)
CASES = load_diagnosis_cases(DATASET)


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _build_generator_database(database: Path, scenario_relative: str) -> dict[str, str]:
    generator = Path(GENERATOR_ROOT_TEXT or "")
    python = generator / ".venv" / "bin" / "python"
    scenario = generator / "scenarios" / scenario_relative
    script = """
import json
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
print(json.dumps({'plantId': plant_id, 'anchor': scenario.clock.anchor.isoformat()}))
"""
    completed = subprocess.run(  # noqa: S603 -- explicit sibling venv executable
        [str(python), "-c", script, str(generator), str(scenario), str(database)],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout.strip().splitlines()[-1])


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


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.case_id)
def test_generator_scenario_reaches_aggregate_diagnosis_result(
    tmp_path: Path,
    case: DiagnosisCase,
) -> None:
    tool_service = Path(TOOL_SERVICE_ROOT_TEXT or "")
    database = tmp_path / "plant.db"
    fixture = _build_generator_database(database, case.scenario)
    port = _free_port()
    executable = tool_service / ".venv" / "bin" / "wattweave-plant-tool-service"
    environment = {
        **os.environ,
        "WATTWEAVE_PLANT_DB_PATH": str(database),
        "WATTWEAVE_PLANT_PLANT_ID": fixture["plantId"],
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
        result = StreamableHttpPlantMcpClient(
            f"http://127.0.0.1:{port}/mcp"
        ).call_tool(
            "diagnose_plant_behavior",
            {
                "plantId": fixture["plantId"],
                "diagnosticType": case.expected.diagnostic_type,
                "time": {
                    "target": {
                        "kind": "OBSERVATION",
                        "observedAt": fixture["anchor"],
                    }
                },
            },
        )

        assert not result.is_error
        assert set(result.payload) == {
            "diagnosticType",
            "time",
            "outcome",
            "findings",
            "missing",
        }
        assert result.payload["diagnosticType"] == case.expected.diagnostic_type
        assert result.payload["outcome"]["code"] == case.expected.outcome_code  # type: ignore[index]
        findings = result.payload["findings"]
        assert isinstance(findings, list)
        finding_codes = {finding["code"] for finding in findings}
        assert set(case.expected.required_finding_codes).issubset(finding_codes)
        assert result.payload["missing"] == case.expected.required_missing_codes
    finally:
        process.terminate()
        process.wait(timeout=10)
