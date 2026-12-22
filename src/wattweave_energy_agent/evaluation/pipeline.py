"""Local, resumable evaluation stages; check/report never invoke models."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from importlib.metadata import version
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from wattweave_energy_agent.evaluation.comparison import (
    compare_results,
    fingerprint,
    render_comparison,
)
from wattweave_energy_agent.evaluation.reporting import render_markdown, summarize

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "evals/home-energy-plant/scripts"


class PipelineConfig(BaseModel):
    """Non-secret configuration. Relative paths resolve against the config file."""

    model_config = ConfigDict(extra="forbid")
    dataset: Path
    manifest: Path
    judge_prompt: Path
    system_prompt_path: Path = ROOT / "agents/home-energy-agent/system-prompt.md"
    generator_root: Path
    tool_service_root: Path
    evaluation_date: date
    case_ids: list[str] = Field(min_length=1)
    repeat_case_ids: list[str] = Field(default_factory=list)
    concurrency: int = Field(default=2, ge=1, le=2)
    stage_timeout_seconds: int = Field(default=1800, ge=1)
    agent_model: str = "gpt-6-sol"
    agent_base_url: str = "http://127.0.0.1:8317/v1"
    reasoning_effort: str = Field(default="low", pattern="^(low|medium|high)$")
    judge_model: str = "MiniMax-M3"
    judge_base_url: str = "https://api.minimax.cn/v1"
    temperature: float = 0
    max_tokens: int = Field(default=8192, ge=1)
    langsmith_project: str = "wattweave-energy-agent"

    @model_validator(mode="after")
    def repeat_subset(self) -> "PipelineConfig":
        if len(self.repeat_case_ids) != len(set(self.repeat_case_ids)) or (
            set(self.repeat_case_ids) - set(self.case_ids)
        ):
            raise ValueError("repeat_case_ids must be a unique subset of case_ids")
        return self

    @field_validator("agent_base_url", "judge_base_url")
    @classmethod
    def no_url_credentials(cls, value: str) -> str:
        url = urlsplit(value)
        if url.scheme not in {"http", "https"} or not url.hostname or (
            url.username or url.password or url.query or url.fragment
        ):
            raise ValueError("Provider URL must not contain credentials/query/fragment")
        return value

    @field_validator("case_ids")
    @classmethod
    def safe_ids(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)) or any(
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", item) for item in value
        ):
            raise ValueError("case_ids must be unique safe path components")
        return value


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: Any) -> None:
    # Exclusive create: original stage outputs and receipts are never overwritten.
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def read_rows(path: Path) -> dict[str, dict[str, Any]]:
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    indexed = {row["caseId"]: row for row in rows}
    if len(indexed) != len(rows):
        raise ValueError(f"Duplicate case IDs: {path}")
    return indexed


class Pipeline:
    def __init__(
        self, config: PipelineConfig, directory: Path,
        *, executor: Callable[[list[str], Path], int] | None = None,
    ) -> None:
        self.config = config
        self.directory = directory
        self.executor = executor or self._execute

    def run_all(self, *, retry_judge_errors: bool = False) -> list[dict[str, Any]]:
        jobs = [(case, index) for case in self.config.case_ids
                for index in range(1, 4 if case in self.config.repeat_case_ids else 2)]

        def run(job: tuple[str, int]) -> dict[str, Any]:
            case, index = job
            worker = self if index == 1 else Pipeline(
                self.config, self.directory / "repetitions" / f"{index:03d}",
                executor=self.executor,
            )
            return {**worker.run_case(case, retry_judge_errors=retry_judge_errors),
                    "repeatIndex": index}

        with ThreadPoolExecutor(max_workers=self.config.concurrency) as pool:
            return list(pool.map(run, jobs))

    def freeze(self, inputs: dict[str, str]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / "experiment.json"
        expected = {"config": self.config.model_dump(mode="json"), "inputs": inputs}
        if path.exists():
            if json.loads(path.read_text()) != expected:
                raise ValueError("Experiment configuration or inputs changed; create a new run")
        else:
            write_json(path, expected)

    def _execute(self, command: list[str], output: Path) -> int:
        env = os.environ.copy()
        cfg = self.config
        # Do not persist environment or provider output; credentials stay in process env/.env.
        env.update({
            "MODEL_NAME": cfg.agent_model, "OPENAI_BASE_URL": cfg.agent_base_url,
            "MODEL_REASONING_EFFORT": cfg.reasoning_effort,
            "JUDGE_MODEL_NAME": cfg.judge_model, "JUDGE_OPENAI_BASE_URL": cfg.judge_base_url,
            "TEMPERATURE": str(cfg.temperature), "MAX_TOKENS": str(cfg.max_tokens),
            "LANGSMITH_PROJECT": cfg.langsmith_project, "LANGSMITH_TRACING": "true",
            "ENABLE_TRACING": "true", "TRACING_PROVIDER": "langsmith",
            "WATTWEAVE_AGENT_SKILLS_DIR": "/",
            "WATTWEAVE_AGENT_FS_ROOT": str(ROOT / "skills"),
            "WATTWEAVE_AGENT_SHARED_ROOT": str(ROOT / "shared"),
            "SYSTEM_PROMPT_PATH": str(cfg.system_prompt_path),
        })
        process = subprocess.Popen(  # noqa: S603 -- internally constructed script arguments
            command, cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            return process.wait(timeout=cfg.stage_timeout_seconds)
        except BaseException:
            # Kill the isolated process group, including its temporary MCP service.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            raise

    def command(self, case_id: str, stage: str, output: Path) -> list[str]:
        cfg = self.config
        case_dir = self.directory / case_id
        if stage.startswith("judge"):
            return [sys.executable, str(SCRIPTS / "judge-tool-use-core.py"),
                    "--run", str(case_dir / "agent/result.json"),
                    "--evidence", str(case_dir / "evidence/result.json"),
                    "--dataset", str(cfg.dataset), "--prompt", str(cfg.judge_prompt),
                    "--case-id", case_id, "--output", str(output)]
        command = [sys.executable, str(SCRIPTS / "run-tool-use-core.py"),
                   "--dataset", str(cfg.dataset), "--manifest", str(cfg.manifest),
                   "--evaluation-date", cfg.evaluation_date.isoformat(), "--case-id", case_id,
                   "--generator-root", str(cfg.generator_root),
                   "--tool-service-root", str(cfg.tool_service_root), "--output", str(output)]
        if stage != "agent":
            command.append("--audit-fixtures")
        if stage == "evidence":
            command += ["--replay-run", str(case_dir / "agent/result.json")]
        return command

    def stage(self, case_id: str, name: str) -> dict[str, Any]:
        directory = self.directory / case_id / name
        output = directory / "result.json"
        receipt = directory / "receipt.json"
        if directory.exists():
            if not receipt.exists():
                raise ValueError(f"Incomplete stage {case_id}/{name}; inspect before rerunning")
            saved = json.loads(receipt.read_text())
            if saved["sha256"] is None:
                return dict(saved["error"])
            if not output.exists() or digest(output) != saved["sha256"]:
                raise ValueError(f"Stage artifact changed: {case_id}/{name}")
        else:
            directory.mkdir(parents=True)
            command = self.command(case_id, name, output)
            write_json(directory / "started.json", {"command": command})
            try:
                code = self.executor(command, output)
                if not output.exists():
                    raise RuntimeError("Stage produced no result")
                rows = json.loads(output.read_text())["results"]
                if len(rows) != 1 or rows[0].get("caseId") != case_id or code not in (0, 1):
                    raise ValueError("Invalid stage result")
                item = rows[0]
                required = "flowPassed" if name == "agent" else "passed"
                if not isinstance(item.get(required), bool) and not (
                    name.startswith("judge")
                    and item.get("evaluationStatus") == "INVALID_EVAL_EVIDENCE"
                ):
                    raise ValueError("Stage result missing verdict")
            except Exception as error:
                failure = {"caseId": case_id, "evaluationStatus": "STAGE_ERROR",
                           "errorType": type(error).__name__, "stage": name}
                write_json(receipt, {"sha256": None, "error": failure})
                return failure
            write_json(receipt, {"sha256": digest(output), "exitCode": code})
        row: dict[str, Any] = json.loads(output.read_text())["results"][0]
        return row

    def run_case(self, case_id: str, *, retry_judge_errors: bool = False) -> dict[str, Any]:
        if case_id not in self.config.case_ids:
            raise ValueError("Unknown selected case")
        preflight = self.stage(case_id, "preflight")
        if preflight.get("passed") is not True:
            return {**preflight, "evaluationStatus": "PREFLIGHT_ERROR", "passed": None,
                    "judgeRunAttempts": []}
        agent = self.stage(case_id, "agent")
        if agent.get("evaluationStatus") in {"AGENT_ERROR", "STAGE_ERROR"}:
            return {**agent, "passed": None, "judgeRunAttempts": []}
        evidence = self.stage(case_id, "evidence")
        if evidence.get("passed") is not True:
            return {**agent, "evaluationStatus": "EVIDENCE_ERROR", "passed": None,
                    "judgeRunAttempts": []}
        attempts = sorted((self.directory / case_id).glob("judge-*"))
        name = attempts[-1].name if attempts else "judge-001"
        judgment = self.stage(case_id, name)
        if attempts and retry_judge_errors and judgment.get("evaluationStatus") in {
            "JUDGE_ERROR", "STAGE_ERROR",
        }:
            name = f"judge-{len(attempts) + 1:03d}"
            judgment = self.stage(case_id, name)
        judge_attempts = [self.stage(case_id, path.name)
                          for path in sorted((self.directory / case_id).glob("judge-*"))]
        return {**agent, **judgment, "preflightPassed": True, "evidencePassed": True,
                "judgeRunAttempts": judge_attempts}


def check(config: PipelineConfig) -> dict[str, str]:
    """Read-only validation and effective source hashes; no credentials or model calls."""
    cases, manifest = read_rows(config.dataset), read_rows(config.manifest)
    if set(config.case_ids) - (set(cases) & set(manifest)):
        raise ValueError("Selected cases missing from dataset/manifest")
    files = {config.dataset, config.manifest, config.judge_prompt,
             config.system_prompt_path, config.system_prompt_path.parent / "knowledge-index.md"}
    for case_id in config.case_ids:
        row = manifest[case_id]
        scenario_root = {"agent": ROOT, "generator": config.generator_root,
                         "tool-service": config.tool_service_root}[row["scenarioRepository"]]
        files.add((scenario_root / row["scenario"]).resolve())
        if not row.get("probes"):
            raise ValueError(f"Missing evidence probes: {case_id}")
        for path in cases[case_id].get("knowledgeSources", []):
            files.add(ROOT / path)
    for root, directories in [
        (ROOT, ["src", "agents", "skills", "shared", "evals/home-energy-plant/scripts"]),
        (config.generator_root, ["src", "contracts", "scenarios"]),
        (config.tool_service_root, ["src", "contracts", "scenarios"]),
    ]:
        if not (root / "src").is_dir():
            raise ValueError(f"Missing source root: {root}")
        for folder in directories:
            files.update(path for path in (root / folder).rglob("*")
                         if path.is_file() and path.suffix in {".py", ".json", ".yaml", ".md"})
        for name in ("pyproject.toml", "uv.lock"):
            if (root / name).exists():
                files.add(root / name)
    for root in (config.generator_root, config.tool_service_root):
        if not (root / ".venv/bin/python").is_file():
            raise ValueError(f"Missing Python runtime: {root}")
    fingerprints = {str(path.resolve()): digest(path) for path in sorted(files)}
    fingerprints["runtime:python"] = sys.version
    for package in ("deepagents", "langchain", "langchain-core", "langchain-openai",
                    "langgraph", "langsmith", "mcp", "pydantic"):
        fingerprints[f"runtime:{package}"] = version(package)
    return fingerprints


def comparison_context(config: PipelineConfig, inputs: dict[str, str]) -> dict[str, Any]:
    """Separate treatment (Agent) changes from shared grading/evidence controls."""
    platform, agent_files = {}, {}
    for filename, value in inputs.items():
        path = Path(filename)
        for label, root in (("generator", config.generator_root),
                            ("tool-service", config.tool_service_root)):
            if path.is_relative_to(root):
                relative = path.relative_to(root).as_posix()
                if relative.startswith(("src/", "contracts/", "scenarios/templates/")) or (
                    relative in {"pyproject.toml", "uv.lock"}
                ):
                    platform[f"{label}/{relative}"] = value
        if path.is_relative_to(ROOT):
            relative = path.relative_to(ROOT).as_posix()
            if relative.startswith(("agents/", "skills/", "shared/", "src/")) and (
                not relative.startswith("src/wattweave_energy_agent/evaluation/")
            ):
                agent_files[relative] = value
    cases, manifest = read_rows(config.dataset), read_rows(config.manifest)
    case_hashes = {}
    for case_id in config.case_ids:
        row = manifest[case_id]
        scenario_root = {"agent": ROOT, "generator": config.generator_root,
                         "tool-service": config.tool_service_root}[row["scenarioRepository"]]
        case_hashes[case_id] = fingerprint({
            "gold": {key: value for key, value in cases[case_id].items()
                     if key not in {"executionStatus", "reviewStatus", "fixtureStatus"}},
            "manifest": {key: value for key, value in row.items()
                         if key not in {"scenarioRepository", "scenario"}},
            "fixture": digest(scenario_root / row["scenario"]),
            "knowledge": {path: digest(ROOT / path)
                          for path in cases[case_id].get("knowledgeSources", [])},
        })
    grading = [SCRIPTS / "run-tool-use-core.py", SCRIPTS / "judge-tool-use-core.py",
               ROOT / "src/wattweave_energy_agent/evaluation/tool_core_judge.py",
               ROOT / "src/wattweave_energy_agent/evaluation/reference_calls.py",
               ROOT / "src/wattweave_energy_agent/evaluation/metrics.py"]
    return {
        "conditions": {
            "evaluationDate": config.evaluation_date.isoformat(), "concurrency": config.concurrency,
            "stageTimeoutSeconds": config.stage_timeout_seconds,
            "judgeModel": config.judge_model, "judgeEndpoint": config.judge_base_url,
            "judgePrompt": digest(config.judge_prompt), "platform": fingerprint(platform),
            "grader": fingerprint({path.name: digest(path) for path in grading}),
            "runtime": {key: value for key, value in inputs.items() if key.startswith("runtime:")},
        },
        "cases": case_hashes,
        "agent": {"model": config.agent_model, "endpoint": config.agent_base_url,
                  "reasoningEffort": config.reasoning_effort, "temperature": config.temperature,
                  "maxTokens": config.max_tokens, "runtimeAssets": fingerprint(agent_files),
                  "systemPromptPath": str(config.system_prompt_path),
                  "systemPromptSha256": digest(config.system_prompt_path)},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["check", "run", "report"])
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--run-dir", type=Path)
    parser.add_argument("--retry-judge-errors", action="store_true")
    parser.add_argument("--baseline", type=Path, help="Prior results.json; offline comparison only")
    args = parser.parse_args()
    if args.retry_judge_errors and args.mode != "run":
        parser.error("--retry-judge-errors is only valid with run")
    if args.baseline and args.mode == "check":
        parser.error("--baseline is only valid with run/report")
    baseline = json.loads(args.baseline.read_text()) if args.baseline else None
    if baseline is not None:
        summarize(baseline)
    raw = json.loads(args.config.read_text())
    for name in ("dataset", "manifest", "judge_prompt", "generator_root", "tool_service_root",
                 "system_prompt_path"):
        if name not in raw:
            continue
        raw[name] = (args.config.resolve().parent / raw[name]).resolve()
    cfg = PipelineConfig(**raw)
    if args.mode == "check":
        inputs = check(cfg)
        print(f"Local check passed: {len(cfg.case_ids)} cases; "
              f"{len(cfg.case_ids) + 2 * len(cfg.repeat_case_ids)} planned Agent runs; "
              f"{len(inputs)} fingerprints")
        return 0
    if args.run_dir is None:
        parser.error("--run-dir required")
    directory = args.run_dir.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    pipeline = Pipeline(cfg, directory)
    with (directory / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.mode == "run":
            from wattweave_energy_agent.config import Settings
            from wattweave_energy_agent.evaluation.judge_config import JudgeSettings

            settings = Settings(_env_file=ROOT / ".env")  # type: ignore[call-arg]
            if not settings.openai_api_key or not settings.langsmith_api_key:
                raise ValueError("Agent and LangSmith credentials required")
            JudgeSettings(_env_file=ROOT / ".env").require_key()  # type: ignore[call-arg]
            inputs = check(cfg)
            pipeline.freeze(inputs)
            context = comparison_context(cfg, inputs)
            results = pipeline.run_all(retry_judge_errors=args.retry_judge_errors)
            pipeline.freeze(check(cfg))
            cases = read_rows(cfg.dataset)
            for result in results:
                result["classification"] = cases[result["caseId"]].get("classification", {})
        else:
            # Report mode must not start missing stages or query services.
            frozen = json.loads((directory / "experiment.json").read_text())
            if frozen["config"] != cfg.model_dump(mode="json"):
                raise ValueError("Report configuration changed; use the original config")
            summaries = sorted((directory / "summaries").glob("*/results.json"))
            if not summaries:
                raise ValueError("No completed summary; resume run first")
            saved = json.loads(summaries[-1].read_text())
            results = saved["results"]
            context = saved.get("comparisonContext")
        repeat_plan = {case: 3 if case in cfg.repeat_case_ids else 1 for case in cfg.case_ids}
        envelope = {"results": results, "repeatPlan": repeat_plan, "comparisonContext": context}
        report = summarize(envelope)
        report["provenance"] = {
            "experimentSha256": digest(directory / "experiment.json"),
            "runDirectory": str(directory),
        }
        from datetime import UTC, datetime

        destination = directory / "summaries" / (
            datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f") + "-" + uuid4().hex[:8]
        )
        destination.mkdir(parents=True)
        write_json(destination / "results.json", envelope)
        report["provenance"]["resultsSha256"] = digest(destination / "results.json")
        write_json(destination / "report.json", report)
        (destination / "REPORT.md").write_text(render_markdown(report), encoding="utf-8")
        if baseline is not None:
            comparison = compare_results(baseline, envelope)
            comparison["baselineSha256"] = digest(args.baseline)
            comparison["currentSha256"] = digest(destination / "results.json")
            write_json(destination / "comparison.json", comparison)
            (destination / "COMPARISON.md").write_text(
                render_comparison(comparison), encoding="utf-8"
            )
        print(destination)
    return 0 if all(row.get("passed") is True for row in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
