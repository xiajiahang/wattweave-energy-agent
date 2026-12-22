"""Chat server with the scripted FakeAgentRunner (e2e + manual UI dev).

Run: uv run uvicorn scripts.serve_fake:app --port 8000

Settings fields carry validation_alias, so constructor kwargs must use the
env names (field-name kwargs are silently dropped by pydantic-settings).
"""

from fakeredis import FakeRedis

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.server.app import create_app
from wattweave_energy_agent.server.fake_runner import FakeAgentRunner
from wattweave_energy_agent.usage_guard import UsageGuard, UsageLimits

settings = Settings(_env_file=None)  # type: ignore[call-arg]
app = create_app(
    runner=FakeAgentRunner(),
    usage_guard=UsageGuard(
        FakeRedis(),
        UsageLimits(monthly_requests=settings.usage_monthly_requests),
    ),
    settings=Settings(  # type: ignore[call-arg]
        _env_file=None,
        WATTWEAVE_AGENT_DEV_AUTH_TOKEN="dev-token",  # noqa: S106 - scripted demo only
        WATTWEAVE_AGENT_DEV_USER_ID="dev-user",
        WATTWEAVE_AGENT_PLANT_REGISTRY=(
            '[{"plant_id": "plant_demo", "name": "示例家庭电站 · 固定回复", '
            '"timezone": "Asia/Shanghai"}]'
        ),
    ),
)
