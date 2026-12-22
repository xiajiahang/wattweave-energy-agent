"""Frozen trial dispatch, bounded cancellation and conservative interruption recovery."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from time import monotonic
from typing import Any

from wattweave_energy_agent.evaluation.suite.assets import (
    digest,
    fingerprint,
    freeze,
    read_json,
    write_json,
)
from wattweave_energy_agent.evaluation.suite.grading import load_outcome
from wattweave_energy_agent.evaluation.suite.models import Case, Outcome, SuiteConfig, TurnResult


def stop_group(process: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()


def interrupted(run: Path, plan: dict[str, Any], case_id: str, trial_id: str, status: str) -> None:
    from wattweave_energy_agent.evaluation.suite.worker import save_outcome

    directory = run / "trials" / case_id / trial_id
    if (directory / "outcome.receipt.json").exists():
        outcome = load_outcome(directory)
        # The worker handles SIGTERM as cancellation; the supervisor knows timeout vs cancel.
        if status == "TIMEOUT":
            for turn in outcome.turns:
                if turn.execution["status"] == "CANCELLED":
                    turn.execution["status"] = "TIMEOUT"
            # Do not rewrite original worker facts; publish a separate supervisor record.
            write_json(directory / "supervisor.json", {"status": status})
            write_json(
                directory / "supervisor.receipt.json",
                {"hash": digest(directory / "supervisor.json")},
            )
        return
    if (directory / "outcome.json").exists():
        # Marker absent means completion cannot be trusted, never overwrite this artifact.
        write_json(
            directory / "supervisor.json", {"status": "UNKNOWN", "reason": "UNSEALED_OUTCOME"}
        )
        return
    case = Case.model_validate(plan["cases"][case_id])
    phase = read_json(directory / "progress.json") if (directory / "progress.json").exists() else {}
    current = phase.get("turnId")
    turns = [
        TurnResult(
            turn_id=t.turn_id,
            input={"userMessage": t.user_message},
            environment={"evaluationTime": t.clock.isoformat()},
            execution={
                "status": status if t.turn_id == current else "SKIPPED",
                "reason": "SUPERVISOR_INTERRUPTION",
                "remoteExecution": "UNKNOWN",
            },
            recording={},
            observation={"complete": False, "missing": ["worker_completion"]},
        )
        for t in case.turns
    ]
    invalid = False
    event_path = directory / "events.jsonl"
    if event_path.exists():
        try:
            for line in event_path.read_text().splitlines():
                json.loads(line)
        except (ValueError, UnicodeError):
            invalid = True
    save_outcome(
        directory,
        Outcome(
            run_id=plan["runId"],
            case_id=case_id,
            trial_id=trial_id,
            execution_mode=case.execution_mode,
            driver=plan["config"]["driver"],
            case_fingerprint=fingerprint(case.wire()),
            conditions_fingerprint="UNKNOWN",
            turns=turns,
            observation="INVALID" if invalid else "PARTIAL",
        ),
    )


def execute_trial(
    run: Path, plan: dict[str, Any], case_id: str, index: int, cancelled: Event
) -> dict[str, Any]:
    cfg = SuiteConfig.model_validate(plan["config"])
    trial_id = f"trial-{index:03d}"
    directory = run / "trials" / case_id / trial_id
    receipt = directory / "outcome.receipt.json"
    if receipt.exists():
        outcome = load_outcome(directory)
        return {
            "caseId": case_id,
            "trialId": trial_id,
            "observation": outcome.observation,
            "reused": True,
        }
    if (directory / "started.json").exists():
        # A model may already have run. Resumption never guesses or repeats this trial.
        return {
            "caseId": case_id,
            "trialId": trial_id,
            "status": "UNKNOWN",
            "reason": "UNFINISHED_STARTED_TRIAL",
        }
    if cancelled.is_set():
        return {"caseId": case_id, "trialId": trial_id, "status": "CANCELLED"}
    directory.mkdir(parents=True, exist_ok=True)
    write_json(directory / "started.json", {"caseId": case_id, "trialId": trial_id})
    process = subprocess.Popen(  # noqa: S603 -- fixed module and validated IDs
        [
            sys.executable,
            "-m",
            "wattweave_energy_agent.evaluation.suite.worker",
            "--run",
            str(run.resolve()),
            "--case",
            case_id,
            "--trial",
            trial_id,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    start = monotonic()
    status = None
    try:
        while process.poll() is None:
            progress = directory / "progress.json"
            state = read_json(progress) if progress.exists() else {}
            deadline = cfg.turn_timeout_seconds if state.get("phase") == "RUNNING" else 75.0
            if cancelled.is_set():
                status = "CANCELLED"
            elif monotonic() - state.get("at", start) > deadline:
                status = "TIMEOUT"
            if status:
                stop_group(process)
                break
            try:
                process.wait(timeout=0.1)
            except subprocess.TimeoutExpired:
                continue
        if not receipt.exists() or status:
            interrupted(run, plan, case_id, trial_id, status or "UNKNOWN")
    finally:
        if process.poll() is None:
            stop_group(process)
        for work in directory.glob("work-*"):
            if work.is_dir():
                shutil.rmtree(work)
    if receipt.exists():
        outcome = load_outcome(directory)
        return {
            "caseId": case_id,
            "trialId": trial_id,
            "observation": outcome.observation,
            "interruption": status,
        }
    return {"caseId": case_id, "trialId": trial_id, "status": "UNKNOWN"}


def run_suite(cfg: SuiteConfig, output: Path, *, cancelled: Event | None = None) -> dict[str, Any]:
    import fcntl

    plan = freeze(cfg, output)
    cancelled = cancelled or Event()
    # A process-level flock prevents two CLI invocations racing on a started marker.
    with (output / ".lock").open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("Run is already executing") from error
        jobs = [
            (case_id, i)
            for case_id, count in plan["plannedTrials"].items()
            for i in range(1, count + 1)
        ]
        with ThreadPoolExecutor(max_workers=cfg.concurrency) as pool:
            futures = [
                pool.submit(execute_trial, output, plan, case, index, cancelled)
                for case, index in jobs
            ]
            try:
                results = [future.result() for future in futures]
            except KeyboardInterrupt:
                cancelled.set()
                results = [future.result() for future in futures]
        return {"runId": plan["runId"], "trials": results}


def resume_case(run: Path, *, case_id: str, trial_id: str, output: Path) -> dict[str, Any]:
    """Explicit new snapshot trial, only for turns proven never to have started."""
    from wattweave_energy_agent.evaluation.suite.assets import asset_path, load_plan
    from wattweave_energy_agent.evaluation.suite.snapshots import validate_snapshot

    plan = load_plan(run)
    case = Case.model_validate(plan["cases"][case_id])
    if trial_id not in {f"trial-{i:03d}" for i in range(1, plan["plannedTrials"][case_id] + 1)}:
        raise ValueError("Unknown trial ID")
    directory = run / "trials" / case_id / trial_id
    completed = []
    snapshot = None
    for turn in case.turns:
        candidate = directory / "snapshots" / turn.turn_id
        if not (candidate / "snapshot.receipt.json").exists():
            break
        metadata = validate_snapshot(candidate)
        if turn.turn_id not in metadata["turnIds"]:
            raise ValueError("Snapshot does not contain its completed turn")
        completed.append(turn.turn_id)
        snapshot = candidate
    if not snapshot or len(completed) == len(case.turns):
        raise ValueError("Need a complete snapshot and remaining turns")
    remaining = case.turns[len(completed) :]
    if (directory / "outcome.receipt.json").exists():
        source_outcome = load_outcome(directory)
        future_ids = {t.turn_id for t in remaining}
        if any(
            t.turn_id in future_ids and t.execution["status"] not in {"SKIPPED"}
            for t in source_outcome.turns
        ):
            raise ValueError("A remaining turn may have executed; cannot resume")
    events = directory / "events.jsonl"
    future_ids = {t.turn_id for t in remaining}
    if events.exists():
        observed = [json.loads(line) for line in events.read_text().splitlines()]
        if any(
            e["turnId"] in future_ids
            and e["kind"] in {"turn.started", "model.started", "tool.started", "backend.requested"}
            for e in observed
        ):
            raise ValueError("A remaining turn may have executed; cannot resume or replay it")
    progress_path = directory / "progress.json"
    if progress_path.exists():
        progress = read_json(progress_path)
        if progress.get("phase") == "RUNNING" and progress.get("turnId") in future_ids:
            raise ValueError("A remaining turn has an ambiguous start; cannot resume")
    cfg = SuiteConfig.model_validate(plan["config"])
    case.execution_mode = "SNAPSHOT_RESUME"
    case.state.snapshot_ref = "continuation-snapshot"
    case.turns = remaining
    case.case_revision += "-continuation"
    cfg.assets = {ref: asset_path(run, plan, ref) for ref in plan["assetPaths"]}
    cfg.assets["continuation-snapshot"] = snapshot
    cfg.case_ids, cfg.repetitions = [case_id], {case_id: 1}
    cfg.gate_policy.required_case_ids = [case_id]
    cfg.gate_policy.allowed_business_failures = [
        v for v in cfg.gate_policy.allowed_business_failures if v.startswith(case_id + "/")
    ]
    cfg.dataset = output.parent / f"{output.name}.continuation-cases.json"
    write_json(cfg.dataset, [case.wire()])
    return run_suite(cfg, output)
