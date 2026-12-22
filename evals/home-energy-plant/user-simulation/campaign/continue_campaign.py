"""Wait for the first live dispatcher, then run gated stages with an owned MCP service."""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).parent.resolve()
PYTHON = ROOT.parents[3] / ".venv/bin/python"
TOOL_PYTHON = Path("/path/to/wattweave-plant-tool-service/.venv/bin/python")
STATE = Path.home() / ".local/share/wattweave-user-simulation/outcomes-20261019-v2"


def state(status, **kwargs):
    path = STATE / "pipeline-status.json"
    temp = path.with_suffix(".tmp")
    temp.write_text(
        json.dumps(
            {
                "status": status,
                "pid": os.getpid(),
                "updated_at": datetime.now(UTC).isoformat(),
                **kwargs,
            },
            indent=2,
        )
    )
    temp.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-stage", choices=["smoke", "pilot", "full"], default="smoke")
    args = parser.parse_args()
    STATE.mkdir(parents=True, exist_ok=True)
    state("waiting_for_smoke_dispatch")
    deadline = time.monotonic() + 7200
    while not (STATE / "smoke/execution-summary.json").exists():
        if time.monotonic() > deadline:
            state("stopped", reason="smoke_dispatch_not_completed_within_two_hours")
            return
        time.sleep(5)
    with socket.socket() as sock:
        if sock.connect_ex(("127.0.0.1", 18002)) == 0:
            state("stopped", reason="dedicated_mcp_port_occupied")
            return
    with (STATE / "mcp-service.log").open("a") as log:
        mcp = subprocess.Popen(  # noqa: S603 -- fixed owned Python entry point
            [str(TOOL_PYTHON), str(ROOT.parent / "scripts/serve.py"), "mcp", "--port", "18002"],
            stdout=log,
            stderr=subprocess.STDOUT,
        )  # noqa: S603
    try:
        ready = False
        for _ in range(30):
            if mcp.poll() is not None:
                break
            with socket.socket() as sock:
                if sock.connect_ex(("127.0.0.1", 18002)) == 0:
                    ready = True
                    break
            time.sleep(1)
        if not ready:
            state("stopped", reason="dedicated_mcp_start_failed")
            return
        state("gated_stages_running")
        result = subprocess.run(  # noqa: S603 -- fixed owned Python entry point
            [
                str(PYTHON), str(ROOT / "advance.py"),
                "--start-stage", args.start_stage,
                "--mcp-endpoint", "http://127.0.0.1:18002/mcp",
            ],
            check=False,
        )  # noqa: S603
        if result.returncode:
            state(
                "needs_review",
                reason="stage_execution_or_evidence_gate_failed",
                exit_code=result.returncode,
            )
        else:
            state("complete", full_report=str(STATE / "full/collected/report.md"))
    except Exception as exc:
        state("stopped", reason=type(exc).__name__)
        raise
    finally:
        mcp.terminate()
        mcp.wait(timeout=30)


if __name__ == "__main__":
    main()
