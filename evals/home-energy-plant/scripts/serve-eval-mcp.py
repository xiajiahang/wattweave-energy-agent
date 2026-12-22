#!/usr/bin/env python3
"""Serve the real read-only MCP stack with an evaluation-only fixed clock."""

from __future__ import annotations

import os
from datetime import datetime

import uvicorn
from wattweave_plant_tools.contracts import ContractCatalog
from wattweave_plant_tools.main import Settings, configure_engine
from wattweave_plant_tools.mcp import plant_tool_server
from wattweave_plant_tools.repositories import SqlAlchemyPlantFixtureReader
from wattweave_plant_tools.service import PlantToolService


def main() -> None:
    settings = Settings.from_environment(os.environ)
    now = datetime.fromisoformat(os.environ["WATTWEAVE_EVAL_NOW"])
    catalog = ContractCatalog.load()
    service = PlantToolService(
        SqlAlchemyPlantFixtureReader(configure_engine(settings.database_path)),
        catalog,
        clock=lambda: now,
    )
    server = plant_tool_server(service, catalog, settings.request_context)
    uvicorn.run(
        server.streamable_http_app(),
        host=settings.http_host,
        port=settings.http_port,
        log_level="warning",
    )


if __name__ == "__main__":
    main()
