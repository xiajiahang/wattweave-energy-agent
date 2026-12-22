"""Single-origin local chat launcher. Never use the demo identity for public access."""

import os
from contextlib import AsyncExitStack, asynccontextmanager

from fakeredis import FakeRedis
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.staticfiles import StaticFiles

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.server.app import build_real_runner, create_app
from wattweave_energy_agent.usage_guard import UsageGuard, UsageLimits


def create():
    mode = os.getenv("WATTWEAVE_MODE", "mock")
    mcp = None
    if mode == "mock":
        from scripts.serve_fake import app as api
    elif mode in ("demo", "production"):
        if (
            os.getenv("LLM_API_KEY", "") in ("", "sk-...")
            or not os.getenv("MODEL_NAME")
            or not os.getenv("OPENAI_BASE_URL")
        ):
            raise RuntimeError("Set MODEL_NAME, OPENAI_BASE_URL and LLM_API_KEY first.")
        if mode == "production":
            if not os.getenv("WATTWEAVE_PLANT_MCP_ENDPOINT"):
                raise RuntimeError("Production requires an external MCP endpoint.")
            api = create_app(
                settings=Settings(_env_file=None, WATTWEAVE_AGENT_HARNESS_MODE="LIVE_MCP")
            )
        else:
            from .service import mcp_app

            mcp = mcp_app()
            settings = Settings(
                _env_file=None,
                WATTWEAVE_AGENT_HARNESS_MODE="LIVE_MCP",
                WATTWEAVE_PLANT_MCP_ENDPOINT="http://127.0.0.1:8080/mcp",
                WATTWEAVE_AGENT_DEV_AUTH_TOKEN="dev-token",  # noqa: S106 - fixed local user
                WATTWEAVE_AGENT_DEV_USER_ID="dev-user",
                WATTWEAVE_AGENT_PLANT_REGISTRY=(
                    '[{"plant_id":"plant_demo","name":"WattWeave · 合成数据",'
                    '"timezone":"Asia/Shanghai"}]'
                ),
                ENABLE_TRACING=False,
                LANGSMITH_TRACING=False,
                demo_model=True,
            )
            api = create_app(
                settings=settings,
                runner=build_real_runner(settings, InMemorySaver(), InMemoryStore()),
                usage_guard=UsageGuard(FakeRedis(), UsageLimits()),
            )
    else:
        raise RuntimeError("WATTWEAVE_MODE must be mock, demo or production")

    @asynccontextmanager
    async def lifespan(app):
        async with AsyncExitStack() as stack:
            for child in (mcp, api):
                if child is not None:
                    await stack.enter_async_context(child.router.lifespan_context(child))
            yield

    routes = [Mount("/api", app=api)]
    if mcp is not None:
        routes.extend(mcp.routes)
    routes.append(Mount("/", app=StaticFiles(directory="frontend/dist", html=True)))
    return Starlette(routes=routes, lifespan=lifespan)
