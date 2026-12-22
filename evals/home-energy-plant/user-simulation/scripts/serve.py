"""Run the dedicated fixed-clock HTTP or MCP process; does not modify .env."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from datetime import datetime
from pathlib import Path

CLOCK = datetime.fromisoformat("2026-10-17T14:00:00+08:00")
PLANT = "plant-user-simulation-six-month-v1"
CAMPAIGN = "six-month-v1"
CONNECTION = Path.home() / ".local/state/wattweave-user-simulation/six-month-v1/connection.json"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("service", choices=["http", "mcp"])
    parser.add_argument("--port", type=int)
    parser.add_argument(
        "--generator-root",
        type=Path,
        default=Path("/path/to/wattweave-plant-data-generator"),
    )
    parser.add_argument(
        "--tool-service-root",
        type=Path,
        default=Path("/path/to/wattweave-plant-tool-service"),
    )
    parser.add_argument(
        "--data",
        type=Path,
        default=Path("/tmp/wattweave-user-simulation-six-month-v1-20261017"),  # noqa: S108 -- isolated TEST fixture
    )
    args = parser.parse_args()
    facts = json.loads((args.data / "facts.json").read_text())
    if (
        facts["clock"] != CLOCK.isoformat()
        or facts["plant_id"] != PLANT
        or facts["generator_validation"] != "passed"
    ):
        raise ValueError("Unexpected or unvalidated simulation world")
    if args.service == "mcp":
        sys.path.insert(0, str(args.tool_service_root / "src"))
        import uvicorn
        from wattweave_plant_tools.auth import RequestContext
        from wattweave_plant_tools.contracts import ContractCatalog
        from wattweave_plant_tools.main import configure_engine
        from wattweave_plant_tools.mcp import plant_tool_server
        from wattweave_plant_tools.repositories import SqlAlchemyPlantFixtureReader
        from wattweave_plant_tools.service import PlantToolService

        catalog = ContractCatalog.load()
        service = PlantToolService(
            SqlAlchemyPlantFixtureReader(configure_engine(args.data / "plant.sqlite3")),
            catalog,
            clock=lambda: CLOCK,
        )
        server = plant_tool_server(
            service,
            catalog,
            RequestContext(
                user_id="user-simulation-six-month-v1",
                current_plant_id=PLANT,
                authorized_plant_ids=(PLANT,),
            ),
        )
        uvicorn.run(server.streamable_http_app(), host="127.0.0.1", port=args.port or 18001)
    else:
        import uvicorn

        from wattweave_energy_agent.config import Settings
        from wattweave_energy_agent.server.app import create_app

        if CONNECTION.exists():
            connection = json.loads(CONNECTION.read_text())
            if connection.get("campaign") != CAMPAIGN:
                raise ValueError("Unexpected existing connection file")
        else:
            connection = dict(
                base_url="http://127.0.0.1:18000",
                token=secrets.token_urlsafe(32),
                plant_id=PLANT,
                user_id="user-simulation-six-month-v1",
                campaign=CAMPAIGN,
            )
            CONNECTION.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd = os.open(CONNECTION, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(connection, f)
        # Reuse configured model/DB/Redis credentials, never publish or rewrite them.
        settings = Settings().model_copy(
            update=dict(
                database_url=connection.get("database_url", Settings().database_url),
                dev_auth_token=connection["token"],
                dev_user_id=connection["user_id"],
                plant_registry_raw=json.dumps(
                    [dict(plant_id=PLANT, name="六个月模拟家庭电站", timezone="Asia/Shanghai")],
                    ensure_ascii=False,
                ),
                harness_mode="LIVE_MCP",
                plant_mcp_endpoint="http://127.0.0.1:18001/mcp",
                enable_tracing=True,
                langsmith_tracing=True,
                tracing_provider="langsmith",
                langsmith_project="wattweave-energy-agent",
                trace_traffic_source="business",
            )
        )
        app = create_app(
            settings=settings,
            clock=lambda: CLOCK,
            trace_metadata={
                "verification": "user_simulation",
                "simulation_campaign": CAMPAIGN,
                "simulation_clock": CLOCK.isoformat(),
            },
        )
        uvicorn.run(app, host="127.0.0.1", port=args.port or 18000)


if __name__ == "__main__":
    main()
