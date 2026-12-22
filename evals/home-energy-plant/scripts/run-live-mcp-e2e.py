#!/usr/bin/env python3
"""Run the traced Generator → MCP → Adapter → Agent smoke gate."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
from collections.abc import Callable
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path

from langchain_core.tracers.langchain import wait_for_all_tracers
from langsmith import trace

from wattweave_energy_agent.agent import create_home_energy_agent
from wattweave_energy_agent.config import get_settings
from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.evaluation.live_mcp import (
    LiveMcpCase,
    LiveMcpExchange,
    build_live_mcp_result,
    load_live_mcp_cases,
)
from wattweave_energy_agent.observability.tracing import configure_langsmith
from wattweave_energy_agent.tools.mcp_adapter import (
    McpCallResult,
    PlantMcpClient,
    StreamableHttpPlantMcpClient,
)

DEFAULT_DATASET = Path("evals/home-energy-plant/live-mcp-e2e/smoke-v1.jsonl")
DEFAULT_SCENARIO = Path("tests/fixtures/integration-scenario.yaml")


class RecordingMcpClient(PlantMcpClient):
    """Expose the trusted Adapter boundary as a child LangSmith span."""

    def __init__(self, inner: PlantMcpClient, *, tracing_enabled: bool) -> None:
        self.inner = inner
        self.tracing_enabled = tracing_enabled
        self.exchanges: list[LiveMcpExchange] = []

    def call_tool(self, name: str, arguments: dict[str, object]) -> McpCallResult:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.acall_tool(name, arguments))
        raise RuntimeError("Use acall_tool() from an active event loop.")

    async def acall_tool(
        self, name: str, arguments: dict[str, object]
    ) -> McpCallResult:
        span = (
            trace(
                "plant_mcp_service_call",
                run_type="tool",
                inputs={"tool": name, "arguments": arguments},
                tags=["live-mcp", "trusted-context-boundary"],
            )
            if self.tracing_enabled
            else nullcontext(None)
        )
        with span as run:
            result = await self.inner.acall_tool(name, arguments)
            exchange = LiveMcpExchange(
                tool=name,
                arguments=dict(arguments),
                payload=result.payload,
                isError=result.is_error,
            )
            self.exchanges.append(exchange)
            if run is not None:
                run.end(outputs=exchange.model_dump(by_alias=True))
            return result


def _select_cases(
    cases: list[LiveMcpCase], *, case_id: str | None, limit: int | None
) -> list[LiveMcpCase]:
    if case_id:
        selected = [case for case in cases if case.case_id == case_id]
        if not selected:
            raise ValueError(f"unknown case id: {case_id}")
        return selected
    return cases[:limit] if limit is not None else cases


def _sibling_repository(name: str) -> Path:
    """Locate a sibling of the primary Agent checkout from any worktree."""
    git = shutil.which("git")
    if git is None:
        raise RuntimeError("git is required to resolve sibling repositories")
    completed = subprocess.run(  # noqa: S603 -- executable resolved from PATH
        [git, "rev-parse", "--git-common-dir"],
        check=True,
        capture_output=True,
        text=True,
    )
    common = Path(completed.stdout.strip())
    if not common.is_absolute():
        common = (Path.cwd() / common).resolve()
    primary_repository = common.parent
    return primary_repository.parent / name


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _build_database(
    *, generator_root: Path, scenario: Path, database: Path
) -> str:
    executable = generator_root / ".venv/bin/python"
    program = """
from pathlib import Path
from sqlalchemy import create_engine
from wattweave_plant_data.compiler import compile_scenario
from wattweave_plant_data.contracts import ContractCatalog
from wattweave_plant_data.loader import load_scenario
from wattweave_plant_data.storage import Base, SqlAlchemyFixtureRepository

root, scenario_path, database = map(Path, __import__('sys').argv[1:])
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
            str(executable),
            "-c",
            program,
            str(generator_root),
            str(scenario),
            str(database),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip().splitlines()[-20:]
        raise RuntimeError("Generator fixture build failed:\n" + "\n".join(detail))
    return completed.stdout.strip().splitlines()[-1]


def _start_service(
    *, tool_service_root: Path, database: Path, plant_id: str, port: int
) -> subprocess.Popen[str]:
    executable = tool_service_root / ".venv/bin/wattweave-plant-tool-service"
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
        cwd=tool_service_root,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process.poll() is not None:
            stderr = process.stderr.read() if process.stderr else ""
            raise RuntimeError(f"Tool Service exited before readiness: {stderr}")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return process
        except OSError:
            time.sleep(0.1)
    process.terminate()
    raise RuntimeError("Tool Service did not become ready within 15 seconds")


def _context(case: LiveMcpCase, plant_id: str) -> AgentRuntimeContext:
    return AgentRuntimeContext(
        user_id=str(case.input.app_context["user_id"]),
        plant_id=plant_id,
        timezone=str(case.input.app_context["timezone"]),
    )


def _clock(case: LiveMcpCase) -> Callable[[], datetime]:
    """Return the evaluation-only fixed Agent clock for a live fixture."""
    now = datetime.fromisoformat(str(case.input.app_context["now"]))
    return lambda: now


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", nargs="?", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--case-id")
    parser.add_argument("--limit", type=int)
    parser.add_argument(
        "--generator-root",
        type=Path,
        default=_sibling_repository("wattweave-plant-data-generator"),
    )
    parser.add_argument(
        "--tool-service-root",
        type=Path,
        default=_sibling_repository("wattweave-plant-tool-service"),
    )
    parser.add_argument("--scenario", type=Path)
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    if args.case_id and args.limit is not None:
        parser.error("--case-id and --limit cannot be combined")

    cases = _select_cases(
        load_live_mcp_cases(args.dataset), case_id=args.case_id, limit=args.limit
    )
    scenario = args.scenario or args.tool_service_root / DEFAULT_SCENARIO
    settings = get_settings().model_copy(update={"harness_mode": "LIVE_MCP"})
    tracing_enabled = configure_langsmith(settings)
    print(
        f"LangSmith tracing: {'enabled' if tracing_enabled else 'disabled'} "
        f"(project={settings.langsmith_project})"
    )
    print(f"Model: {settings.model}; cases: {len(cases)}; concurrency: 1")

    with tempfile.TemporaryDirectory(prefix="wattweave-live-mcp-") as directory:
        database = Path(directory) / "plant.db"
        plant_id = _build_database(
            generator_root=args.generator_root,
            scenario=scenario,
            database=database,
        )
        port = _free_port()
        process = _start_service(
            tool_service_root=args.tool_service_root,
            database=database,
            plant_id=plant_id,
            port=port,
        )
        results = []
        try:
            for case in cases:
                root = (
                    trace(
                        "live_mcp_e2e_case",
                        inputs={"caseId": case.case_id, "message": case.input.message},
                        project_name=settings.langsmith_project,
                        tags=["live-mcp-e2e", *case.tags],
                        metadata={
                            "case_id": case.case_id,
                            "model": settings.model,
                            "harness_mode": "LIVE_MCP",
                            "contract_version": "3.1.0",
                        },
                    )
                    if tracing_enabled
                    else nullcontext(None)
                )
                with root as root_run:
                    trace_id = str(root_run.trace_id) if root_run is not None else None
                    context = _context(case, plant_id)
                    client = RecordingMcpClient(
                        StreamableHttpPlantMcpClient(
                            f"http://127.0.0.1:{port}/mcp"
                        ),
                        tracing_enabled=tracing_enabled,
                    )
                    handle = create_home_energy_agent(
                        settings=settings,
                        plant_mcp_client=client,
                        clock=_clock(case),
                    )
                    config = {
                        "run_name": "live_mcp_agent",
                        "tags": ["candidate-answer", case.case_id],
                        "metadata": {"case_id": case.case_id},
                    }
                    response = handle.invoke(
                        {"messages": [{"role": "user", "content": case.input.message}]},
                        context,
                        config,
                    )
                    result = build_live_mcp_result(
                        case,
                        answer=response.message,
                        tool_calls=response.tool_calls,
                        exchanges=client.exchanges,
                        red_lines=response.red_lines,
                        authorized_plant_id=plant_id,
                        trace_id=trace_id,
                    )
                    if root_run is not None:
                        root_run.end(
                            outputs={
                                "deterministicPassed": result.deterministic_passed,
                                "violations": result.deterministic_violations,
                                "answer": result.answer,
                            }
                        )
                results.append(result)
                print(
                    f"{case.case_id}: "
                    f"{'PASS' if result.deterministic_passed else 'FAIL'} "
                    f"trace={result.trace_id}",
                    flush=True,
                )
        finally:
            process.terminate()
            process.wait(timeout=10)

    artifact = {
        "schemaVersion": "1.0.0",
        "generatedAt": datetime.now(UTC).isoformat(),
        "dataset": str(args.dataset),
        "model": settings.model,
        "contractVersion": "3.1.0",
        "transport": "Streamable HTTP",
        "database": "SQLite",
        "langSmith": {
            "enabled": tracing_enabled,
            "project": settings.langsmith_project,
        },
        "deterministicPassRate": (
            sum(result.deterministic_passed for result in results) / len(results)
        ),
        "results": [result.model_dump(by_alias=True) for result in results],
    }
    rendered = json.dumps(artifact, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    if tracing_enabled:
        wait_for_all_tracers()
    return 0 if all(result.deterministic_passed for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
