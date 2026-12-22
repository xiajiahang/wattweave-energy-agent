"""Isolated multi-user simulation assembly; production authentication is unchanged."""

from __future__ import annotations

import argparse
import json
import os
import secrets
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import uvicorn
from fastapi import HTTPException, Request
from redis import Redis

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.server.app import create_app
from wattweave_energy_agent.server.auth import Principal
from wattweave_energy_agent.usage_guard import UsageGuard, UsageLimits


class HouseholdUsageGuard(UsageGuard):
    """Give each simulated household its own quota while sharing one data template."""

    @staticmethod
    def scoped(context):
        return replace(context, plant_id=f"{context.plant_id}:{context.user_id}")

    def admit(self, context, request_id):
        return super().admit(self.scoped(context), request_id)

    def status(self, context):
        result = super().status(self.scoped(context))
        result["plantId"] = context.plant_id
        return result

    def record_title_usage(self, context, thread_id, usage, *, attempt_id=None):
        return super().record_title_usage(
            self.scoped(context), thread_id, usage, attempt_id=attempt_id
        )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--plan", type=Path, required=True)
    p.add_argument("--private", type=Path, required=True)
    p.add_argument("--port", type=int, default=18010)
    p.add_argument("--mcp-endpoint", default="http://127.0.0.1:18001/mcp")
    a = p.parse_args()
    plan = json.loads(a.plan.read_text())
    old = json.loads(
        (
            Path.home() / ".local/state/wattweave-user-simulation/six-month-v1/connection.json"
        ).read_text()
    )
    a.private.mkdir(parents=True, exist_ok=True, mode=0o700)
    identities = {}
    for u in plan["users"]:
        target = a.private / (u["household_id"] + ".json")
        if target.exists():
            connection = json.loads(target.read_text())
        else:
            connection = {
                "user_id": u["household_id"],
                "token": secrets.token_urlsafe(32),
                "plant_id": old["plant_id"],
                "base_url": f"http://127.0.0.1:{a.port}",
            }
            with os.fdopen(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as f:
                json.dump(connection, f)
        identities[connection["token"]] = Principal(user_id=u["household_id"])
    settings = Settings().model_copy(
        update={
            "database_url": old["database_url"],
            "dev_auth_token": secrets.token_urlsafe(32),
            "plant_registry_raw": json.dumps(
                [
                    {
                        "plant_id": old["plant_id"],
                        "name": "六个月家庭电站",
                        "timezone": "Asia/Shanghai",
                    }
                ]
            ),
            "harness_mode": "LIVE_MCP",
            "plant_mcp_endpoint": a.mcp_endpoint,
            "enable_tracing": True,
            "langsmith_tracing": True,
            "tracing_provider": "langsmith",
            "langsmith_project": "wattweave-energy-agent",
            "trace_traffic_source": "business",
        }
    )
    redis_url = urlsplit(settings.usage_redis_url)
    settings = settings.model_copy(
        update={"usage_redis_url": urlunsplit(redis_url._replace(path="/14"))}
    )
    clock = datetime.fromisoformat(plan["clock"])
    guard = HouseholdUsageGuard(
        Redis.from_url(settings.usage_redis_url),
        UsageLimits.for_model(
            settings.model,
            monthly_requests=settings.usage_monthly_requests,
            requests_per_minute=settings.usage_requests_per_minute,
            monthly_usd=settings.usage_monthly_usd,
        ),
    )
    app = create_app(
        settings=settings,
        usage_guard=guard,
        clock=lambda: clock,
        trace_metadata={
            "verification": "user_simulation",
            "simulation_campaign": plan["batch_id"],
            "simulation_stage": plan["stage"],
            "simulation_clock": plan["clock"],
        },
    )

    def authenticate(request: Request) -> Principal:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or token not in identities:
            raise HTTPException(status_code=401, detail="unauthorized")
        return identities[token]

    # Override the local assembly dependency, without changing the production auth module.
    for route in app.routes:
        dependent = getattr(route, "dependant", None)
        for dependency in getattr(dependent, "dependencies", []):
            if getattr(dependency.call, "__name__", "") == "get_principal":
                app.dependency_overrides[dependency.call] = authenticate
    uvicorn.run(app, host="127.0.0.1", port=a.port)


if __name__ == "__main__":
    main()
