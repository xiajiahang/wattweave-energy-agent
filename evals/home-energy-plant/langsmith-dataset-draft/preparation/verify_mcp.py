"""Read selected golden probes through the actual MCP transport and Agent client."""

from __future__ import annotations

import argparse
import json
import socket
import subprocess
import time
from pathlib import Path

from wattweave_energy_agent.tools.mcp_adapter import StreamableHttpPlantMcpClient

SERVER_CODE = """
from pathlib import Path
from datetime import datetime
import sys,uvicorn
from wattweave_plant_tools.auth import RequestContext
from wattweave_plant_tools.main import configure_engine
from wattweave_plant_tools.contracts import ContractCatalog
from wattweave_plant_tools.repositories import SqlAlchemyPlantFixtureReader
from wattweave_plant_tools.service import PlantToolService
from wattweave_plant_tools.mcp import plant_tool_server
catalog=ContractCatalog.load();clock=datetime.fromisoformat(sys.argv[3])
service=PlantToolService(SqlAlchemyPlantFixtureReader(configure_engine(Path(sys.argv[1]))),catalog,clock=lambda:clock)
context=RequestContext(user_id='eval-preparation',current_plant_id=sys.argv[2],authorized_plant_ids=(sys.argv[2],))
server=plant_tool_server(service,catalog,context)
uvicorn.run(server.streamable_http_app(),host='127.0.0.1',port=int(sys.argv[4]),log_level='error')
"""


def verify(service_root: Path, root: Path, database: Path):
    profiles = (
        json.loads((root / "profiles.json").read_text())
        if (root / "profiles.json").exists()
        else {
            p.parent.name: json.loads(p.read_text())
            for p in (root / "profiles").glob("*/environment.json")
        }
    )
    for profile, env in profiles.items():
        evidence_path = root / "profiles" / profile / "tool-verification.json"
        if not evidence_path.exists():
            continue
        checks = json.loads(evidence_path.read_text())["checks"]
        index = {r["probe_id"]: r for r in checks}
        keys = [
            "get_plant_context",
            "get_plant_snapshot",
            "get_plant_configuration",
            "events_yesterday_DETAIL",
        ]
        if profile == "general":
            keys += [
                "yesterday_totals",
                "week_hour",
                "load_change_SUMMARY",
                "2026-10-04_PRICE_SERIES",
                "diagnosis_no_discharge",
                "diagnosis_export",
                "diagnosis_pv",
            ]
        if profile == "no_charge":
            keys += ["diagnosis_no_charge"]
        if profile == "grid_import":
            keys += ["diagnosis_import"]
        if profile == "warning":
            keys += ["events_current_DETAIL"]
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        with (root / "profiles" / profile / "mcp-service.log").open("w") as log:
            process = subprocess.Popen(  # noqa: S603 -- explicit sibling venv, no shell
                [
                    str(service_root / ".venv/bin/python"),
                    "-c",
                    SERVER_CODE,
                    env.get("database_path", str(database)),
                    env["plant_id"],
                    env["clock"],
                    str(port),
                ],
                cwd=service_root,
                stdout=log,
                stderr=log,
            )
            try:
                for _ in range(150):
                    if process.poll() is not None:
                        raise RuntimeError("MCP fixture process exited")
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                            break
                    except OSError:
                        time.sleep(0.1)
                else:
                    raise RuntimeError("MCP startup timeout")
                client = StreamableHttpPlantMcpClient(f"http://127.0.0.1:{port}/mcp")
                records = []
                for key in keys:
                    probe = index[key]
                    if probe["status"] != "verified":
                        continue
                    result = client.call_tool(
                        probe["tool_name"], {**probe["arguments"], "plantId": env["plant_id"]}
                    )
                    assert not result.is_error, (profile, key, result.payload)
                    payload = result.payload.get("data", result.payload)
                    # Event asOf is fixed; cursor tokens can differ across server instances.
                    if probe["tool_name"] != "get_plant_events":
                        assert payload == probe["result"], (profile, key)
                    else:
                        assert payload.get("events") == probe["result"].get("events"), (
                            profile,
                            key,
                        )
                    records.append(
                        {
                            "probe_id": key,
                            "tool_name": probe["tool_name"],
                            "arguments": probe["arguments"],
                            "status": "verified",
                            "result": payload,
                        }
                    )
                (root / "profiles" / profile / "mcp-verification.json").write_text(
                    json.dumps(
                        {"profile": profile, "checks": records}, ensure_ascii=False, indent=2
                    )
                    + "\n"
                )
                print("MCP verified", profile, len(records), flush=True)
            finally:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool-service-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    args = parser.parse_args()
    verify(args.tool_service_root.resolve(), args.out.resolve(), args.database.resolve())
