"""Replay deterministic probes through the actual MCP HTTP transport."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from wattweave_energy_agent.tools.mcp_adapter import StreamableHttpPlantMcpClient


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verification", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError("Output already exists")
    client = StreamableHttpPlantMcpClient("http://127.0.0.1:18001/mcp", read_timeout_seconds=30)
    plant = "plant-user-simulation-six-month-v1"
    results = []
    for key in (
        "context",
        "snapshot",
        "configuration",
        "yesterday",
        "month_comparison",
        "minute_1",
        "change_DETAIL",
        "events_DETAIL",
        "PRICE_SERIES",
        "current_charge",
        "historical_charge",
    ):
        item = json.loads((args.verification / f"{key}.json").read_text())
        started = time.perf_counter()
        response = client.call_tool(item["tool_name"], {**item["arguments"], "plantId": plant})
        if response.is_error or response.payload.get("data", response.payload) != item["result"]:
            raise ValueError(f"{key}: MCP and verified implementation differ")
        results.append(
            dict(probe_id=key, verified=True, elapsed_seconds=time.perf_counter() - started)
        )
        print(f"{key}: MCP verified", flush=True)
    args.output.write_text(
        json.dumps(dict(status="passed", probes=results, llm_calls=0), ensure_ascii=False, indent=2)
        + "\n"
    )


if __name__ == "__main__":
    main()
