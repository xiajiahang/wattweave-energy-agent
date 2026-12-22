"""Run each simulated user target in a fresh Claude Code process, sequentially."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--actor", type=Path, required=True)
    parser.add_argument("--prefix", required=True, help="New session/log prefix; never overwritten")
    parser.add_argument(
        "--tasks",
        nargs="+",
        default=[f"U{i:02}" for i in range(1, 13)],
        choices=[f"U{i:02}" for i in range(1, 13)],
    )
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.prefix):
        parser.error("prefix must contain only letters, digits, underscore or hyphen")
    claude = shutil.which("claude")
    if claude is None:
        raise RuntimeError("Claude Code executable not installed")
    actor = args.actor.resolve()
    python = Path(__file__).resolve().parents[4] / ".venv/bin/python"
    for task in args.tasks:
        session = actor / "sessions" / f"{args.prefix}-{task}.json"
        log = actor / f"executor-{args.prefix}-{task}.log"
        if session.exists() or log.exists():
            raise RuntimeError(f"{task}: existing session/log; use a new prefix, no retry")
        prompt = (
            f"本次只执行{task}单个目标。读取skills/wattweave-user-simulator/SKILL.md、"
            f"persona.json、README.md和tasks/{task}.json。使用{python}调用http_client.py，"
            f"创建sessions/{session.name}。根据真实回答自然追问，最多8轮，可提前结束并finish。"
            "只可读取上述资料及本次session，不可读取其他任务、其他session、日志、包外材料"
            "或连接凭证。不评分，不改代码或配置。客户端自行读取认证。请求失败停止，不重发。"
            "最后汇总状态、轮数、未解决疑问。"
        )
        print(json.dumps({"task": task, "event": "started"}), flush=True)
        with log.open("x") as output:
            # Trusted local CLI; argument list, bounded task IDs, no shell interpolation.
            result = subprocess.run(  # noqa: S603
                [
                    claude,
                    "-p",
                    "--allowedTools",
                    "Read,Bash",
                    "--tools",
                    "Read,Bash",
                    "--strict-mcp-config",
                    "--mcp-config",
                    '{"mcpServers":{}}',
                    "--",
                    prompt,
                ],
                cwd=actor,
                stdout=output,
                stderr=subprocess.STDOUT,
                timeout=1800,
            )
        if result.returncode or not session.exists():
            raise RuntimeError(f"{task}: executor failed or session absent; no retry")
        record = json.loads(session.read_text())
        if record["status"] in ("running", "request_in_flight"):
            raise RuntimeError(
                f"{task}: executor left an unfinished session; inspect, do not resend"
            )
        print(
            json.dumps({"task": task, "status": record["status"], "turns": len(record["turns"])}),
            flush=True,
        )


if __name__ == "__main__":
    main()
