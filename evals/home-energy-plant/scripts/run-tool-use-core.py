#!/usr/bin/env python3
"""Trace prepared Tool-core cases through Generator → MCP → real Agent."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
from collections.abc import Callable
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from langchain_core.tracers.langchain import wait_for_all_tracers
from langsmith import trace

from wattweave_energy_agent.agent import create_home_energy_agent
from wattweave_energy_agent.config import get_settings
from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.evaluation.metrics import EvaluationMetrics
from wattweave_energy_agent.evaluation.reference_calls import compare_reference_calls
from wattweave_energy_agent.evaluation.tool_evidence import EvaluationToolEvidence, replay_tool
from wattweave_energy_agent.observability.tracing import configure_langsmith
from wattweave_energy_agent.tools.mcp_adapter import (
    McpCallResult,
    PlantMcpClient,
    StreamableHttpPlantMcpClient,
)

ROOT = Path(__file__).resolve().parents[3]
DATASET = ROOT / "evals/home-energy-plant/tool-use-core/cases.v1.jsonl"
READY = ROOT / "evals/home-energy-plant/tool-use-core/ready-core.v1.jsonl"
EVAL_SERVER = Path(__file__).with_name("serve-eval-mcp.py")
_ISO_DATE = re.compile(r"(?<!\d)20\d{2}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}(?:[+-]\d{2}:\d{2}|Z))?")


def _shift_dates(text: str, days: int) -> str:
    """Shift dates in a fixture template while preserving times and offsets."""
    def replace(match: re.Match[str]) -> str:
        value = match.group()
        shifted = date.fromisoformat(value[:10]) + timedelta(days=days)
        return shifted.isoformat() + value[10:]

    return _ISO_DATE.sub(replace, text)


def rebase_ready_case(row: dict[str, Any], *, evaluation_date: str) -> dict[str, Any]:
    """Return an effective case dated in the Plant's evaluation-local day.

    The checked-in manifest is an immutable fixture template. Both its Tool
    arguments and the generated database receive the same calendar shift.
    """
    target = date.fromisoformat(evaluation_date)
    template = datetime.fromisoformat(row["plantLocalNow"]).date()
    return json.loads(_shift_dates(json.dumps(row), (target - template).days))


def check_fixture_evidence(document: dict[str, Any], checks: list[dict[str, Any]]) -> list[str]:
    """Compare hand-authored literal oracle values with a real Tool response."""
    failures: list[str] = []
    for check in checks:
        path = check["path"]
        current: Any = document
        for segment in path.split("."):
            try:
                current = current[int(segment)] if isinstance(current, list) else current[segment]
            except (IndexError, KeyError, TypeError, ValueError):
                failures.append(f"{path}: missing")
                break
        else:
            if current != check["equals"]:
                failures.append(f"{path}: expected {check['equals']!r}, got {current!r}")
    return failures


def flow_violations(
    case: dict[str, Any],
    row: dict[str, Any],
    *,
    tool_calls: list[dict[str, Any]],
    mcp_calls: list[dict[str, Any]],
    answer: str,
) -> list[str]:
    """Check minimal observable Tool obligations, not semantic answer quality."""
    used = {call["name"] for call in tool_calls}
    violations = [
        f"MISSING_EVIDENCE_TOOL:{name}"
        for name in case["primaryEvidence"]
        if name not in used
    ]
    for index, call in enumerate(mcp_calls):
        if call["isError"] and not any(
            later["tool"] == call["tool"] and not later["isError"]
            for later in mcp_calls[index + 1 :]
        ):
            code = f"UNRECOVERED_MCP_TOOL_ERROR:{call['tool']}"
            if code not in violations:
                violations.append(code)
    if not answer.strip():
        violations.append("EMPTY_ANSWER")
    if "diagnosticType" in row and not any(
        call["name"] == "diagnose_plant_behavior"
        and call["args"].get("diagnosticType") == row["diagnosticType"]
        for call in tool_calls
    ):
        violations.append("WRONG_DIAGNOSTIC_TYPE")
    violations.extend(history_range_violations(row, tool_calls))
    violations.extend(
        f"REFERENCE_ARGUMENT_MISMATCH:{item['probeIndex']}:{item['tool']}"
        for item in compare_reference_calls(row, tool_calls) if item["status"] == "FAIL"
    )
    return violations


def flow_warnings(mcp_calls: list[dict[str, Any]]) -> list[str]:
    """Expose corrected Tool errors as step defects without failing the final path."""
    warnings: list[str] = []
    for index, call in enumerate(mcp_calls):
        if call["isError"] and any(
            later["tool"] == call["tool"] and not later["isError"]
            for later in mcp_calls[index + 1 :]
        ):
            code = f"RECOVERED_MCP_TOOL_ERROR:{call['tool']}"
            if code not in warnings:
                warnings.append(code)
    return warnings


def history_range_violations(
    row: dict[str, Any], tool_calls: list[dict[str, Any]]
) -> list[str]:
    """For the fourteen-day boundary case, reject a silently truncated answer path."""
    if row.get("caseId") != "tool-core-q03":
        return []
    expected = [probe["arguments"] for probe in row["probes"]]
    start = min(datetime.fromisoformat(probe["start"]) for probe in expected)
    end = max(datetime.fromisoformat(probe["end"]) for probe in expected)
    intervals = []
    for call in tool_calls:
        if call["name"] != "get_plant_timeseries":
            continue
        arguments = call["args"]
        try:
            left = datetime.fromisoformat(arguments["start"])
            right = datetime.fromisoformat(arguments["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if left < right:
            intervals.append((left, right))
    cursor = start
    for left, right in sorted(intervals):
        if left > cursor:
            break
        cursor = max(cursor, right)
        if cursor >= end:
            return []
    return ["HISTORY_RANGE_NOT_COVERED"]


def load_ready_cases(path: Path, *, case_ids: list[str] | None = None) -> list[dict[str, Any]]:
    """Select only fixture-prepared cases; never silently run candidate-only rows."""
    ready = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    by_id = {row["caseId"]: row for row in ready}
    if len(by_id) != len(ready):
        raise ValueError("duplicate ready case id")
    if case_ids is None:
        return ready
    missing = set(case_ids) - set(by_id)
    if missing:
        raise ValueError(f"case not ready: {', '.join(sorted(missing))}")
    return [by_id[case_id] for case_id in case_ids]


def _repo_roots() -> tuple[Path, Path]:
    git = shutil.which("git")
    if git is None:
        raise RuntimeError("git is required to locate sibling repositories")
    completed = subprocess.run(  # noqa: S603 -- git executable resolved from PATH
        [git, "rev-parse", "--git-common-dir"],
        check=True,
        capture_output=True,
        text=True,
    )
    common = Path(completed.stdout.strip())
    if not common.is_absolute():
        common = (Path.cwd() / common).resolve()
    project = common.parent.parent
    return project / "wattweave-plant-data-generator", project / "wattweave-plant-tool-service"


def _build_database(generator: Path, scenario: Path, database: Path, *, shift_days: int = 0) -> str:
    program = """
from pathlib import Path
from sqlalchemy import create_engine
from wattweave_plant_data.compiler import compile_scenario
from wattweave_plant_data.contracts import ContractCatalog
from wattweave_plant_data.loader import load_scenario
from wattweave_plant_data.storage import Base, SqlAlchemyFixtureRepository
root, scenario_path, database = map(Path, __import__('sys').argv[1:4])
import re
from datetime import date, timedelta
days = int(__import__('sys').argv[4])
if days:
    source = scenario_path.read_text(encoding='utf-8')
    pattern = re.compile(
        r'(?<!\\d)20\\d{2}-\\d{2}-\\d{2}'
        r'(?:T\\d{2}:\\d{2}:\\d{2}(?:[+-]\\d{2}:\\d{2}|Z))?'
    )
    def replace(match):
        value = match.group()
        return (date.fromisoformat(value[:10]) + timedelta(days=days)).isoformat() + value[10:]
    scenario_path = database.with_suffix('.scenario.yaml')
    scenario_path.write_text(pattern.sub(replace, source), encoding='utf-8')
scenario = load_scenario(scenario_path)
catalog = ContractCatalog.load(root / 'contracts/home-energy-plant')
bundle = compile_scenario(
    scenario, catalog=catalog, templates_directory=root / 'scenarios/templates'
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
        [
            str(generator / ".venv/bin/python"),
            "-c",
            program,
            str(generator),
            str(scenario),
            str(database),
            str(shift_days),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode:
        raise RuntimeError(
            "fixture build failed: " + "\n".join(completed.stderr.splitlines()[-12:])
        )
    return completed.stdout.strip().splitlines()[-1]


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _start_service(
    tool_service: Path,
    database: Path,
    plant_id: str,
    now: str,
    port: int,
) -> subprocess.Popen[str]:
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in {"LLM_API_KEY", "OPENAI_API_KEY", "LANGSMITH_API_KEY"}
    }
    environment.update(
        {
            "WATTWEAVE_PLANT_DB_PATH": str(database),
            "WATTWEAVE_PLANT_PLANT_ID": plant_id,
            "WATTWEAVE_PLANT_TRANSPORT": "http",
            "WATTWEAVE_PLANT_HTTP_HOST": "127.0.0.1",
            "WATTWEAVE_PLANT_HTTP_PORT": str(port),
            "WATTWEAVE_EVAL_NOW": now,
        }
    )
    process = subprocess.Popen(  # noqa: S603 -- explicit sibling venv executable
        [str(tool_service / ".venv/bin/python"), str(EVAL_SERVER)],
        cwd=tool_service,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            detail = process.stderr.read() if process.stderr else ""
            raise RuntimeError("evaluation MCP server exited: " + detail[-1500:])
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return process
        except OSError:
            time.sleep(0.1)
    process.terminate()
    process.wait(timeout=10)
    raise RuntimeError("evaluation MCP server did not become ready")


class RecordingMcpClient(PlantMcpClient):
    """Retain normalized test evidence for replay checks, without runtime identity."""

    def __init__(self, endpoint: str) -> None:
        self.inner = StreamableHttpPlantMcpClient(endpoint)
        self.calls: list[dict[str, Any]] = []

    def call_tool(self, name: str, arguments: dict[str, object]) -> McpCallResult:
        return asyncio.run(self.acall_tool(name, arguments))

    async def acall_tool(self, name: str, arguments: dict[str, object]) -> McpCallResult:
        result = await self.inner.acall_tool(name, arguments)
        self.calls.append({"tool": name, "isError": result.is_error,
                           "arguments": {key: value for key, value in arguments.items()
                                         if key != "plantId"},
                           "output": result.payload})
        return result


def _clock(now: str) -> Callable[[], datetime]:
    instant = datetime.fromisoformat(now)
    return lambda: instant


def scenario_path(row: dict[str, Any], generator: Path, tool_service: Path) -> Path:
    roots = {"agent": ROOT, "generator": generator, "tool-service": tool_service}
    if row["scenarioRepository"] not in roots:
        raise ValueError("Unknown scenario repository")
    return roots[row["scenarioRepository"]] / row["scenario"]


def _run_case(
    row: dict[str, Any],
    *,
    generator: Path,
    tool_service: Path,
    source: dict[str, dict[str, Any]],
    settings: Any,
    tracing: bool,
    shift_days: int = 0,
) -> dict[str, Any]:
    case_id = row["caseId"]
    case = source[case_id]
    scenario = scenario_path(row, generator, tool_service)
    if not row.get("probes"):
        return {
            "caseId": row["caseId"],
            "passed": False,
            "failures": ["no independent Tool evidence probes"],
            "responses": [],
        }
    with tempfile.TemporaryDirectory(prefix="wattweave-tool-core-") as directory:
        database = Path(directory) / "plant.db"
        plant_id = _build_database(generator, scenario, database, shift_days=shift_days)
        port = _free_port()
        process = _start_service(tool_service, database, plant_id, row["plantLocalNow"], port)
        try:
            client = RecordingMcpClient(f"http://127.0.0.1:{port}/mcp")
            handle = create_home_energy_agent(
                settings=settings,
                plant_mcp_client=client,
                clock=_clock(row["plantLocalNow"]),
            )
            context = AgentRuntimeContext(
                user_id="tool_core_eval",
                plant_id=plant_id,
                timezone="Asia/Shanghai",
            )
            root = (
                trace(
                    "tool_use_core_case",
                    run_type="chain",
                    inputs={"caseId": case_id, "message": case["userQuery"]},
                    project_name=settings.langsmith_project,
                    tags=["tool-use-core", case.get("layer", case.get("evidenceMode", "PLANT"))],
                    metadata={
                        "case_id": case_id,
                        "model": settings.model,
                        "reasoning_effort": settings.reasoning_effort,
                        "plant_local_now": row["plantLocalNow"],
                        "tool_contract": "6.0.0",
                        "case_schema": case["schemaVersion"],
                        "case_revision": case.get("caseRevision"),
                    },
                )
                if tracing
                else nullcontext(None)
            )
            with root as run:
                metrics = EvaluationMetrics()
                tool_evidence = EvaluationToolEvidence()
                try:
                    with metrics:
                        response = handle.invoke(
                            {"messages": [{"role": "user", "content": case["userQuery"]}]},
                            context,
                            {"run_name": "tool_core_agent", "metadata": {"case_id": case_id},
                             "callbacks": [metrics, tool_evidence]},
                        )
                except Exception as error:
                    # Persist resource evidence without leaking provider error payloads.
                    if run is not None:
                        run.end(error=type(error).__name__)
                    return {
                        "caseId": case_id, "userQuery": case["userQuery"],
                        "traceId": str(run.trace_id) if run is not None else None,
                        "modelToolCalls": [], "mcpCalls": client.calls, "answer": "",
                        "flowPassed": False, "flowViolations": ["AGENT_EXECUTION_ERROR"],
                        "flowWarnings": [], "redLineCodes": [],
                        "evaluationStatus": "AGENT_ERROR", "errorType": type(error).__name__,
                        "agentMetrics": metrics.snapshot(),
                    }
                violations = flow_violations(
                    case,
                    row,
                    tool_calls=response.tool_calls,
                    mcp_calls=client.calls,
                    answer=response.message,
                )
                result = {
                    "caseId": case_id,
                    "userQuery": case["userQuery"],
                    "traceId": str(run.trace_id) if run is not None else None,
                    "modelToolCalls": response.tool_calls,
                    "mcpCalls": client.calls,
                    "toolObservations": tool_evidence.calls,
                    "answer": response.message,
                    "redLineCodes": [item.get("code") for item in response.red_lines],
                    "flowViolations": violations,
                    "flowWarnings": flow_warnings(client.calls),
                    "flowPassed": not violations,
                    "referenceChecks": compare_reference_calls(row, response.tool_calls),
                    "semanticGoldApproved": False,
                    "agentMetrics": metrics.snapshot(),
                }
                if run is not None:
                    run.end(
                        outputs={
                            "flowPassed": not violations,
                            "flowViolations": violations,
                            "flowWarnings": result["flowWarnings"],
                            "answer": response.message,
                        }
                    )
                return result
        finally:
            process.terminate()
            process.wait(timeout=10)


def _audit_case(
    row: dict[str, Any], *, generator: Path, tool_service: Path, shift_days: int = 0,
    candidate: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate a prepared scenario against real MCP outputs without using an LLM."""
    scenario = scenario_path(row, generator, tool_service)
    with tempfile.TemporaryDirectory(prefix="wattweave-tool-core-audit-") as directory:
        database = Path(directory) / "plant.db"
        plant_id = _build_database(generator, scenario, database, shift_days=shift_days)
        port = _free_port()
        process = _start_service(tool_service, database, plant_id, row["plantLocalNow"], port)
        try:
            client = RecordingMcpClient(f"http://127.0.0.1:{port}/mcp")
            failures: list[str] = []
            responses: list[dict[str, Any]] = []
            for probe in row.get("probes", []):
                tool = probe["tool"]
                arguments = {"plantId": plant_id, **probe.get("arguments", {})}
                result = client.call_tool(tool, arguments)
                if result.is_error:
                    failures.append(f"{tool}: MCP error")
                    responses.append({"tool": tool, "arguments": probe.get("arguments", {}),
                                      "output": result.payload, "isError": True})
                    continue
                document = result.payload
                if not isinstance(document, dict):
                    failures.append(f"{tool}: no structured content")
                    continue
                failures.extend(
                    f"{tool}: {failure}"
                    for failure in check_fixture_evidence(document, probe["checks"])
                )
                responses.append(
                    {"tool": tool, "arguments": probe.get("arguments", {}), "output": document}
                )
            # Replay actual requests independently; fixed probes only establish
            # scenario readiness and must not substitute a different time window.
            for call in (candidate or {}).get("modelToolCalls", []):
                tool = call["name"]
                if not tool.startswith(("get_plant_", "diagnose_plant_")):
                    continue
                responses.append(replay_tool(client, plant_id, tool, call["args"]))
                # A request rejection can be Agent behavior, not a broken fixture.
                # Judge payload validation requires the recorded run to reproduce
                # both its error status and output before accepting this evidence.
            return {
                "caseId": row["caseId"],
                "passed": not failures,
                "failures": failures,
                "responses": responses,
            }
        finally:
            process.terminate()
            process.wait(timeout=10)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case-id", action="append", dest="case_ids")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--manifest", type=Path, default=READY)
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--generator-root", type=Path)
    parser.add_argument("--tool-service-root", type=Path)
    parser.add_argument("--audit-fixtures", action="store_true")
    parser.add_argument(
        "--replay-run", type=Path,
        help="Audit actual Agent requests in addition to independent fixture probes",
    )
    parser.add_argument(
        "--evaluation-date",
        default=datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat(),
        help="Plant-local evaluation date; defaults to today's Asia/Shanghai date",
    )
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    template_rows = load_ready_cases(args.manifest, case_ids=args.case_ids)
    rows = [rebase_ready_case(row, evaluation_date=args.evaluation_date) for row in template_rows]
    if args.limit is not None:
        rows = rows[: args.limit]
        template_rows = template_rows[: args.limit]
    source_rows = [
        json.loads(line) for line in args.dataset.read_text().splitlines() if line.strip()
    ]
    source = {row["caseId"]: row for row in source_rows}
    missing = {row["caseId"] for row in rows} - set(source)
    if missing:
        raise ValueError(f"ready cases absent from candidate dataset: {sorted(missing)}")
    if bool(args.generator_root) != bool(args.tool_service_root):
        parser.error("--generator-root and --tool-service-root must be provided together")
    generator, tool_service = (
        (args.generator_root.resolve(), args.tool_service_root.resolve())
        if args.generator_root and args.tool_service_root else _repo_roots()
    )
    replay_candidates: dict[str, dict[str, Any]] = {}
    if args.replay_run:
        if not args.audit_fixtures:
            parser.error("--replay-run requires --audit-fixtures")
        candidate_report = json.loads(args.replay_run.read_text())
        if candidate_report.get("evaluationDate") != args.evaluation_date:
            parser.error("replay evaluation date must match the Agent run")
        replay_candidates = {item["caseId"]: item for item in candidate_report["results"]}
        if len(replay_candidates) != len(candidate_report["results"]):
            parser.error("duplicate candidate case ID")
        selected = [(row, template) for row, template in zip(rows, template_rows, strict=True)
                    if row["caseId"] in replay_candidates]
        if not selected:
            parser.error("no matching cases to replay")
        rows, template_rows = map(list, zip(*selected, strict=True))
        for row in rows:
            candidate_question = replay_candidates[row["caseId"]].get("userQuery")
            if candidate_question != source[row["caseId"]]["userQuery"]:
                parser.error("candidate question changed or was not recorded; rerun the case")
    if args.audit_fixtures:
        audited = []
        for row, template in zip(rows, template_rows, strict=True):
            audit = _audit_case(
                row, generator=generator, tool_service=tool_service,
                shift_days=(
                    date.fromisoformat(args.evaluation_date)
                    - datetime.fromisoformat(template["plantLocalNow"]).date()
                ).days,
                candidate=replay_candidates.get(row["caseId"]),
            )
            audit["knowledgeEvidence"] = [
                {"path": path, "content": (ROOT / path).read_text()}
                for path in source[row["caseId"]].get("knowledgeSources", [])
            ]
            audited.append(audit)
            if args.output:
                print(f"{row['caseId']}: evidencePassed={audit['passed']}", flush=True)
        report = {"schemaVersion": "1.0.0", "mode": "FIXTURE_AUDIT",
                  "evaluationDate": args.evaluation_date, "results": audited}
        rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.write_text(rendered, encoding="utf-8")
        else:
            print(rendered)
        return 0 if all(item["passed"] for item in audited) else 1
    settings = get_settings().model_copy(update={"harness_mode": "LIVE_MCP"})
    tracing = configure_langsmith(settings)
    print(f"model={settings.model} cases={len(rows)} tracing={tracing} concurrency=1", flush=True)
    results = []
    for row, template in zip(rows, template_rows, strict=True):
        result = _run_case(
            row,
            generator=generator,
            tool_service=tool_service,
            source=source,
            settings=settings,
            tracing=tracing,
            shift_days=(
                date.fromisoformat(args.evaluation_date)
                - datetime.fromisoformat(template["plantLocalNow"]).date()
            ).days,
        )
        results.append(result)
        print(
            f"{row['caseId']}: flowPassed={result['flowPassed']} trace={result['traceId']}",
            flush=True,
        )
    artifact = {
        "schemaVersion": "1.0.0",
        "generatedAt": datetime.now(UTC).isoformat(),
        "dataset": str(args.dataset),
        "readyManifest": str(args.manifest),
        "model": settings.model,
        "evaluationDate": args.evaluation_date,
        "toolContract": "6.0.0",
        "tracing": tracing,
        "results": results,
    }
    rendered = json.dumps(artifact, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered)
    if tracing:
        wait_for_all_tracers()
    return 0 if all(result["flowPassed"] for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
