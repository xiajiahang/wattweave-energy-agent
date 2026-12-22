"""Default local entry for a human trial on the prepared synthetic household."""

from __future__ import annotations

import argparse
import json
import os
import shutil
from datetime import datetime
from pathlib import Path

from wattweave_energy_agent.config import Settings

CONNECTION = Path.home() / ".local/state/wattweave-user-simulation/six-month-v1/connection.json"
CLOCK = datetime.fromisoformat("2026-10-17T14:00:00+08:00")
PLANT = "plant-user-simulation-six-month-v1"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("service", choices=["http", "frontend"])
    args = parser.parse_args()
    settings = Settings()
    if args.service == "frontend":
        frontend = Path(__file__).resolve().parents[4] / "frontend"
        env = {**os.environ, "VITE_DEV_TOKEN": settings.dev_auth_token, "VITE_API_BASE": "/api"}
        os.chdir(frontend)
        npm = shutil.which("npm")
        if npm is None:
            raise RuntimeError("npm is required for the local frontend")
        os.execvpe(  # noqa: S606 -- fixed local npm command, no shell or user arguments
            npm,
            ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", "5173", "--strictPort"],
            env,
        )
    import uvicorn

    from wattweave_energy_agent.server.app import create_app

    connection = json.loads(CONNECTION.read_text())
    assert connection["campaign"] == "six-month-v1" and connection["plant_id"] == PLANT
    configured = settings.model_copy(
        update={
            "database_url": connection["database_url"],
            "dev_user_id": "user-household-human-trial-v1",
            "plant_registry_raw": json.dumps(
                [{"plant_id": PLANT, "name": "我的家庭电站", "timezone": "Asia/Shanghai"}],
                ensure_ascii=False,
            ),
            "harness_mode": "LIVE_MCP",
            "plant_mcp_endpoint": "http://127.0.0.1:18001/mcp",
            "enable_tracing": True,
            "langsmith_tracing": True,
            "tracing_provider": "langsmith",
            "langsmith_project": "wattweave-energy-agent",
            "trace_traffic_source": "business",
        }
    )
    app = create_app(
        settings=configured,
        clock=lambda: CLOCK,
        trace_metadata={
            "verification": "human_dogfood",
            "human_actor": True,
            "data_origin": "synthetic_six_month_household",
            "simulation_clock": CLOCK.isoformat(),
        },
    )
    uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
