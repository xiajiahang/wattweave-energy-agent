"""One process per trial: real graph, isolated files/checkpoint and switchable MCP."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path
from time import monotonic, sleep
from typing import Any
from unittest.mock import patch
from uuid import uuid4

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.store.memory import InMemoryStore

from wattweave_energy_agent.agent import create_home_energy_agent
from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.context import AgentRuntimeContext, artifact_namespace, thread_id_for
from wattweave_energy_agent.evaluation.metrics import EvaluationMetrics
from wattweave_energy_agent.evaluation.suite.assets import (
    asset_path,
    case_conditions,
    digest,
    fingerprint,
    implementation_fingerprint,
    load_plan,
    read_json,
    service_fingerprint,
    tree_hashes,
    write_json,
)
from wattweave_energy_agent.evaluation.suite.grading import View, grade_code
from wattweave_energy_agent.evaluation.suite.legacy import runner_module
from wattweave_energy_agent.evaluation.suite.models import (
    Case,
    Environment,
    Expected,
    Outcome,
    Scope,
    SuiteConfig,
    Turn,
    TurnResult,
)
from wattweave_energy_agent.evaluation.suite.recording import (
    ObservationCallbacks,
    ObservationMiddleware,
    Recorder,
    RecordingMcpClient,
    encode,
)
from wattweave_energy_agent.evaluation.suite.snapshots import (
    export_snapshot,
    restore_checkpoint,
    restore_store,
)
from wattweave_energy_agent.tools.mcp_adapter import StreamableHttpPlantMcpClient


class Cancelled(BaseException):
    pass


class ScriptedModel(GenericFakeChatModel):
    """Engineering test driver, never reported as a language model benchmark."""

    delay_seconds: float = 0

    def _generate(self, *args: Any, **kwargs: Any) -> Any:
        if self.delay_seconds:
            sleep(self.delay_seconds)
        return super()._generate(*args, **kwargs)

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self


def progress(directory: Path, phase: str, turn_id: str | None = None) -> None:
    temporary = directory / "progress.tmp"
    temporary.write_text(
        json.dumps({"phase": phase, "turnId": turn_id, "at": monotonic()}),
        encoding="utf-8",
    )
    temporary.replace(directory / "progress.json")


def save_outcome(directory: Path, outcome: Outcome) -> None:
    files = {
        key: value
        for key, value in tree_hashes(directory).items()
        if not key.startswith("work-") and key not in {"progress.json", "started.json"}
    }
    outcome.files = files
    write_json(directory / "outcome.json", outcome.wire())
    write_json(directory / "outcome.receipt.json", {"hash": digest(directory / "outcome.json")})


class TrialEnvironment:
    def __init__(
        self,
        run: Path,
        plan: dict[str, Any],
        cfg: SuiteConfig,
        case: Case,
        work: Path,
        recorder: Recorder,
    ) -> None:
        self.run, self.plan, self.cfg, self.case, self.work = run, plan, cfg, case, work
        self.recorder = recorder
        self.binding = Environment.model_validate(
            read_json(asset_path(run, plan, case.state.environment_ref))
        )
        self.context = AgentRuntimeContext(
            user_id=self.binding.user_id,
            plant_id=self.binding.plant_id,
            timezone=self.binding.timezone,
            conversation_id=str(uuid4()),
        )
        self.clock = case.turns[0].clock
        self.saver = MemorySaver()
        self.store = InMemoryStore()
        self.thread_id_prefix = (
            f"eval:{plan['runId']}:{case.case_id}:{work.parent.name}:{uuid4()}"
        )
        self.source_thread_id: str | None = None
        self.service: subprocess.Popen[str] | None = None
        self.client = RecordingMcpClient(recorder)
        self.fixture_ref: str | None = None
        self.database: Path | None = None
        self.skills, self.shared = work / "skills", work / "shared"
        self.history: dict[str, Any] = {"turns": []}
        self.snapshot = (
            asset_path(run, plan, case.state.snapshot_ref) if case.state.snapshot_ref else None
        )
        for ref, target, name in (
            (cfg.skills_ref, self.skills, "skills"),
            (cfg.shared_ref, self.shared, "shared"),
        ):
            source = self.snapshot / name if self.snapshot else asset_path(run, plan, ref)
            shutil.copytree(source, target)
        if self.snapshot:
            self.history = read_json(self.snapshot / "history.json")
            metadata = read_json(self.snapshot / "snapshot.json")
            self.source_thread_id = metadata.get("threadId")
            self.fixture_ref = metadata["activeFixtureRef"]
            if metadata["hasDatabase"]:
                self.database = work / "plant.db"
                shutil.copy2(self.snapshot / "plant.db", self.database)
        settings = Settings(
            harness_mode=cfg.harness_mode,
            model=cfg.agent.model,
            temperature=cfg.agent.temperature if cfg.agent.temperature is not None else 0,
            max_tokens=cfg.agent.max_tokens,
            reasoning_effort=cfg.agent.reasoning_effort or "low",
            openai_api_key=os.environ.get("LLM_API_KEY", os.environ.get("OPENAI_API_KEY", "")),
            openai_base_url=cfg.agent.base_url,
            system_prompt_path=asset_path(run, plan, cfg.system_prompt_ref),
            fs_root=self.skills,
            shared_root=self.shared,
            skills_dir=Path("/"),
            enable_tracing=cfg.driver == "live" and cfg.langsmith_tracing,
            tracing_provider="langsmith",
            langsmith_tracing=cfg.driver == "live" and cfg.langsmith_tracing,
        )
        settings = settings.model_copy(
            update={
                "temperature": cfg.agent.temperature,
                "reasoning_effort": cfg.agent.reasoning_effort,
                "langsmith_project": cfg.langsmith_project or settings.langsmith_project,
            }
        )
        self.tracer: Any | None = None
        self.trace_project = settings.langsmith_project
        if settings.enable_tracing:
            if not settings.langsmith_api_key:
                raise ValueError("LANGSMITH_API_KEY is required for live Suite tracing")
            from langchain_core.tracers.langchain import LangChainTracer
            from langsmith import Client

            self.tracer = LangChainTracer(
                client=Client(api_key=settings.langsmith_api_key),
                project_name=self.trace_project,
            )
        script = read_json(asset_path(run, plan, cfg.script_ref)) if cfg.script_ref else None
        if script is not None:
            responses = [
                AIMessage(**message)
                for turn in case.turns
                for message in script[case.case_id][turn.turn_id]
            ]
            model = ScriptedModel(
                messages=iter(responses), delay_seconds=script.get("__delaySeconds", 0)
            )
            with patch("wattweave_energy_agent.agent._build_model", return_value=model):
                self.handle = create_home_energy_agent(
                    settings=settings,
                    plant_mcp_client=self.client,
                    clock=lambda: self.clock,
                    checkpointer=self.saver,
                    store=self.store,
                    observation_middleware=ObservationMiddleware(recorder),
                    plant_tool_assets_directory=self.shared / "home-energy/assets",
                    thread_id_prefix=self.thread_id_prefix,
                )
        else:
            self.handle = create_home_energy_agent(
                settings=settings,
                plant_mcp_client=self.client,
                clock=lambda: self.clock,
                checkpointer=self.saver,
                store=self.store,
                observation_middleware=ObservationMiddleware(recorder),
                plant_tool_assets_directory=self.shared / "home-energy/assets",
                thread_id_prefix=self.thread_id_prefix,
            )
        self.thread_id = f"{self.thread_id_prefix}:{thread_id_for(self.context)}"
        self.graph_config = {"configurable": {"thread_id": self.thread_id}}
        if self.snapshot:
            restore_store(self.snapshot, self.store, artifact_namespace(self.context))
            restore_checkpoint(
                self.snapshot, graph=self.handle.agent, saver=self.saver, config=self.graph_config
            )

    def close(self) -> None:
        if self.service:
            self.service.terminate()
            try:
                self.service.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.service.kill()
                self.service.wait()
            self.service = None

    def prepare(self, turn: Turn) -> None:
        self.close()
        self.clock = turn.clock
        fixture_ref = turn.fixture_ref or self.fixture_ref or self.binding.fixture_ref
        if fixture_ref != self.fixture_ref:
            self.database = self.work / "plant.db" if fixture_ref else None
            if self.database:
                shutil.copy2(asset_path(self.run, self.plan, fixture_ref or ""), self.database)
            self.fixture_ref = fixture_ref
        if self.cfg.harness_mode == "LIVE_MCP":
            if not self.database or not self.cfg.tool_service_root:
                raise ValueError("LIVE_MCP needs fixture and explicit Tool Service")
            helpers = runner_module()
            port = helpers._free_port()
            self.service = helpers._start_service(
                self.cfg.tool_service_root,
                self.database,
                self.binding.plant_id,
                self.clock.isoformat(),
                port,
            )
            self.client.inner = StreamableHttpPlantMcpClient(f"http://127.0.0.1:{port}/mcp")

    def state(self) -> Any:
        return self.handle.agent.get_state(self.graph_config)


def make_view(directory: Path, outcome: Outcome, recorder: Recorder) -> View:
    # Stream is flushed per event; no model work can run while grading preconditions.
    return View(directory, outcome, sealed=False)


def run_trial(run: Path, case_id: str, trial_id: str) -> None:
    plan = load_plan(run)
    cfg = SuiteConfig.model_validate(plan["config"])
    if implementation_fingerprint() != plan["implementation"]:
        raise ValueError("Runtime changed after freeze")
    if (
        cfg.tool_service_root
        and service_fingerprint(cfg.tool_service_root) != plan["serviceImplementation"]
    ):
        raise ValueError("Tool Service changed after freeze")
    case = Case.model_validate(plan["cases"][case_id])
    directory = run / "trials" / case_id / trial_id
    recorder = Recorder(directory, run_id=plan["runId"], case_id=case_id, trial_id=trial_id)
    outcome = Outcome(
        run_id=plan["runId"],
        case_id=case_id,
        trial_id=trial_id,
        execution_mode=case.execution_mode,
        driver=cfg.driver,
        case_fingerprint=fingerprint(case.wire()),
        conditions_fingerprint=case_conditions(run, plan, case),
        turns=[],
        observation="PARTIAL",
    )
    from wattweave_energy_agent.observability.tracing import add_red_line_sink

    def red_line(event: dict[str, Any]) -> None:
        recorder.guard(event)

    add_red_line_sink(red_line)
    environment: TrialEnvironment | None = None
    current: TurnResult | None = None
    phase = "environment"
    try:
        with tempfile.TemporaryDirectory(prefix="work-", dir=directory) as temporary:
            try:
                for attempt in range(1, cfg.environment_attempts + 1):
                    try:
                        environment = TrialEnvironment(
                            run, plan, cfg, case, Path(temporary), recorder
                        )
                        break
                    except Exception as error:
                        recorder.emit(
                            "environment.error",
                            {"attempt": attempt, "errorType": type(error).__name__},
                            source="runner",
                        )
                        if attempt == cfg.environment_attempts:
                            raise
                        # No model has run; remove partial copies before retry.
                        for partial_path in Path(temporary).iterdir():
                            if partial_path.is_dir():
                                shutil.rmtree(partial_path)
                            else:
                                partial_path.unlink()
                assert environment is not None
                if environment.snapshot:
                    write_json(directory / "history.json", environment.history)
                    outcome.history_ref = "history.json"
                for turn in case.turns:
                    recorder.turn_id = turn.turn_id
                    current = TurnResult(
                        turn_id=turn.turn_id,
                        input={"userMessage": turn.user_message},
                        environment={
                            "evaluationTime": turn.clock.isoformat(),
                            "fixtureRef": turn.fixture_ref
                            or environment.fixture_ref
                            or environment.binding.fixture_ref,
                        },
                        execution={"status": "UNKNOWN", "reason": None, "errorStage": None},
                        recording={"threadId": environment.thread_id},
                        observation={"complete": False, "missing": ["turn.finished"]},
                    )
                    outcome.turns.append(current)
                    if environment.source_thread_id:
                        current.recording["sourceThreadId"] = environment.source_thread_id
                    phase = "prepare"
                    progress(directory, "PREPARING", turn.turn_id)
                    environment.prepare(turn)
                    current.environment["fixtureRef"] = environment.fixture_ref
                    current.environment["fingerprint"] = fingerprint(
                        {
                            "clock": turn.clock.isoformat(),
                            "binding": environment.binding.wire(),
                            "fixture": tree_hashes(environment.database)
                            if environment.database
                            else None,
                        }
                    )
                    conditions = []
                    for requirement in turn.requires:
                        if requirement.kind == "SEMANTIC":
                            continue
                        if requirement.checker == "fixture_loaded":
                            passed = bool(environment.fixture_ref)
                        elif requirement.checker == "snapshot_restored":
                            passed = environment.snapshot is not None
                        else:
                            rule = Expected(
                                assertion_id="precondition",
                                scope=Scope(turn_id=requirement.source_turn_id),
                                grader="tool_result",
                                params=requirement.params,
                            )
                            score = grade_code(rule, make_view(directory, outcome, recorder))
                            passed = score.status == "PASS"
                        conditions.append(
                            {
                                "conditionId": requirement.condition_id,
                                "status": "PASS" if passed else "UNMET",
                            }
                        )
                    current.precondition_results = conditions
                    if any(c["status"] != "PASS" for c in conditions):
                        current.execution = {"status": "SKIPPED", "reason": "PRECONDITION_NOT_MET"}
                        recorder.emit("turn.finished", current.execution, source="runner")
                        continue
                    phase = "agent"
                    recorder.emit(
                        "turn.started", {"clock": turn.clock.isoformat()}, source="runner"
                    )
                    progress(directory, "RUNNING", turn.turn_id)
                    start = monotonic()
                    metrics = EvaluationMetrics()
                    trace_id = uuid4()
                    invoke_config: dict[str, Any] = {
                        "callbacks": [ObservationCallbacks(recorder), metrics],
                    }
                    current.recording["langsmith"] = {"enabled": False}
                    if environment.tracer:
                        trace_name = f"wattweave-eval/{case_id}/{trial_id}/{turn.turn_id}"
                        invoke_config.update(
                            run_id=trace_id,
                            run_name=trace_name,
                            tags=["wattweave-eval-suite", case_id, trial_id, turn.turn_id],
                            metadata={
                                "suite_run_id": plan["runId"],
                                "suite_run_path": str(run),
                                "suite_case_id": case_id,
                                "suite_trial_id": trial_id,
                                "suite_turn_id": turn.turn_id,
                                "suite_execution_mode": case.execution_mode,
                                "suite_source_thread_id": environment.source_thread_id,
                            },
                        )
                        invoke_config["callbacks"].append(environment.tracer)
                        current.recording["langsmith"] = {
                            "enabled": True, "runId": str(trace_id),
                            "runName": trace_name, "project": environment.trace_project,
                        }
                    try:
                        with metrics:
                            response = environment.handle.invoke(
                                {"messages": [{"role": "user", "content": turn.user_message}]},
                                environment.context,
                                invoke_config,
                            )
                    finally:
                        current.resources = metrics.snapshot()
                        current.resources["elapsedMs"] = (monotonic() - start) * 1000
                    state = environment.state()
                    reply_ref = f"turns/{turn.turn_id}/reply.json"
                    state_ref = f"turns/{turn.turn_id}/state.json"
                    write_json(directory / reply_ref, {"text": response.message})
                    write_json(directory / state_ref, encode(state.values))
                    current.recording.update(replyRef=reply_ref, endStateRef=state_ref)
                    if state.next or state.tasks:
                        raise ValueError("Agent returned with pending graph tasks")
                    current.execution = {"status": "COMPLETED", "reason": None, "errorStage": None}
                    current.observation = {"complete": True, "missing": []}
                    recorder.emit("turn.finished", current.execution, source="runner")
                    phase = "snapshot"
                    history = {"turns": list(environment.history["turns"])}
                    for item in outcome.turns:
                        if item.execution["status"] != "COMPLETED":
                            continue
                        history["turns"].append(
                            {
                                **item.wire(),
                                "reply": read_json(directory / item.recording["replyRef"]),
                                "state": read_json(directory / item.recording["endStateRef"]),
                                "events": [
                                    {**e, "payload": read_json(directory / e["payloadRef"])}
                                    for e in recorder.events
                                    if e["turnId"] == item.turn_id
                                ],
                            }
                        )
                    snapshot = directory / "snapshots" / turn.turn_id
                    export_snapshot(
                        directory=snapshot,
                        graph=environment.handle.agent,
                        saver=environment.saver,
                        config=environment.graph_config,
                        binding=environment.binding.wire(),
                        clock=turn.clock,
                        turn_ids=[t["turnId"] for t in history["turns"]],
                        compatibility=plan["implementation"],
                        skills=environment.skills,
                        shared=environment.shared,
                        database=environment.database,
                        history=history,
                        active_fixture_ref=environment.fixture_ref,
                        store=environment.store,
                        namespace=artifact_namespace(environment.context),
                    )
                    current.recording["resumeSnapshotRef"] = snapshot.relative_to(
                        directory
                    ).as_posix()
                outcome.observation = (
                    "COMPLETE"
                    if all(t.observation["complete"] for t in outcome.turns)
                    else "PARTIAL"
                )
            finally:
                if environment:
                    environment.close()
                    if environment.tracer:
                        environment.tracer.client.flush(timeout=10)
    except BaseException as error:
        status = "CANCELLED" if isinstance(error, Cancelled) else "ERROR"
        if current:
            current.execution = {
                "status": status,
                "reason": type(error).__name__,
                "errorStage": phase,
            }
            current.observation = {"complete": False, "missing": ["normal_turn_completion"]}
        recorder.emit(
            "trial.error",
            {"status": status, "errorType": type(error).__name__, "stage": phase},
            source="runner",
        )
        outcome.observation = "PARTIAL"
    finally:
        known = {t.turn_id for t in outcome.turns}
        for turn in case.turns:
            if turn.turn_id not in known:
                outcome.turns.append(
                    TurnResult(
                        turn_id=turn.turn_id,
                        input={"userMessage": turn.user_message},
                        environment={"evaluationTime": turn.clock.isoformat()},
                        execution={"status": "SKIPPED", "reason": "TRIAL_STOPPED"},
                        recording={},
                        observation={"complete": False, "missing": ["not_executed"]},
                    )
                )
        recorder.close()
        save_outcome(directory, outcome)
        progress(directory, "FINISHED")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument("--trial", required=True)
    args = parser.parse_args()

    def cancel(signum: int, frame: Any) -> None:
        raise Cancelled()

    signal.signal(signal.SIGTERM, cancel)
    run_trial(args.run.resolve(), args.case, args.trial)


if __name__ == "__main__":
    main()
