"""Advance accepted engineering stages; quality failures remain measurements, not blockers."""

from __future__ import annotations

import argparse
import json
import socket
import subprocess
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).parent.resolve()
PYTHON = ROOT.parents[3] / ".venv/bin/python"


def gate(plan, execution, metrics):
    issues = []
    if len(execution) != len(plan["tasks"]):
        issues.append("execution_count_mismatch")
    if {r["task_id"] for r in execution} != {r["task_id"] for r in plan["tasks"]}:
        issues.append("task_identity_mismatch")
    for r in execution:
        if r.get("session_status") not in (
            "resolved",
            "unresolved",
            "accepted_boundary",
            "interrupted",
        ):
            issues.append("incomplete_task:" + r["task_id"])
    for key in (
        "trace_coverage",
        "task_judge_response_coverage",
        "answer_judge_response_coverage",
        "cache_counter_coverage",
    ):
        if metrics[key]["value"] != 1:
            issues.append("incomplete:" + key)
    if metrics["business_model_cost_usd"] is None:
        issues.append("missing_business_cost")
    if metrics.get("simulation_invalid_task_ids"):
        issues.append("simulator_facts_require_review")
    return {
        "passed": not issues,
        "issues": issues,
        "note": "业务质量fail保留为测量结果，不要求全部pass才扩大样本。",
    }


def command(script, *args):
    subprocess.run([str(PYTHON), str(ROOT / script), *map(str, args)], check=True)  # noqa: S603


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--batch-id", default="outcomes-20261019-v2")
    p.add_argument("--start-stage", choices=["smoke", "pilot", "full"], default="smoke")
    p.add_argument("--mcp-endpoint", default="http://127.0.0.1:18001/mcp")
    a = p.parse_args()
    for offset, stage in enumerate(["smoke", "pilot", "full"]):
        if offset < ["smoke", "pilot", "full"].index(a.start_stage):
            continue
        plan_path = ROOT / "plans" / f"{stage}-v2.json"
        plan = json.loads(plan_path.read_text())
        if plan["batch_id"] != a.batch_id:
            raise ValueError("Batch identity does not match frozen plan")
        output = Path.home() / ".local/share/wattweave-user-simulation" / a.batch_id / stage
        private = Path.home() / ".local/state/wattweave-user-simulation" / a.batch_id / stage
        output.mkdir(parents=True, exist_ok=True)
        if stage != "smoke":
            previous = ["smoke", "pilot", "full"][offset - 1]
            receipt = output.parent / previous / "gate.json"
            if not receipt.exists() or not json.loads(receipt.read_text())["passed"]:
                raise RuntimeError("Previous engineering stage has not passed")
        port = 18011 + offset
        process = None
        with socket.socket() as sock:
            occupied = sock.connect_ex(("127.0.0.1", port)) == 0
        if not occupied:
            log = (output / "service.log").open("a")
            process = subprocess.Popen(  # noqa: S603 -- owned Python entry point, no shell
                [
                    str(PYTHON),
                    str(ROOT / "serve.py"),
                    "--plan",
                    str(plan_path),
                    "--private",
                    str(private),
                    "--port",
                    str(port),
                    "--mcp-endpoint",
                    a.mcp_endpoint,
                ],
                stdout=log,
                stderr=subprocess.STDOUT,
            )  # noqa: S603
        try:
            ready = False
            for _ in range(30):
                connections = sorted(private.glob("*.json")) if private.exists() else []
                if connections:
                    c = json.loads(connections[0].read_text())
                    try:
                        r = httpx.get(
                            c["base_url"] + "/plants",
                            headers={"Authorization": "Bearer " + c["token"]},
                            trust_env=False,
                            timeout=2,
                        )
                        if r.status_code == 200:
                            ready = True
                            break
                    except httpx.HTTPError:
                        pass
                time.sleep(1)
            if not ready:
                raise RuntimeError("Simulation service unavailable or occupied by another assembly")
            command(
                "run.py",
                "--plan",
                plan_path,
                "--private",
                private,
                "--output",
                output,
                "--workers",
                plan.get("workers", 2),
            )
            command(
                "collect.py",
                "--plan",
                plan_path,
                "--execution",
                output,
                "--output",
                output / "collected",
                "--judge",
            )
            metrics = json.loads((output / "collected/metrics.json").read_text())
            execution = json.loads((output / "execution-summary.json").read_text())
            receipt = gate(plan, execution, metrics)
            (output / "gate.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
            command("report.py", "--folder", output / "collected")
            command("publish.py", "--metrics", output / "collected/metrics.json")
            if not receipt["passed"]:
                raise RuntimeError("Stage needs review; see gate.json. Next stage not started.")
        finally:
            if process is not None:
                process.terminate()
                process.wait(timeout=30)


if __name__ == "__main__":
    main()
