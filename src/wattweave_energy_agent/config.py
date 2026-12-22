"""Runtime configuration loaded from environment variables.

All knobs that the user / operator may want to tune live here. Nothing in the
rest of the codebase should read ``os.environ`` directly — go through
``Settings`` so the agent is reproducible and testable.

Environment variables use bare names (no app prefix) so they can be shared
across services. See ``.env.example`` for the full list.
"""

from __future__ import annotations

import tempfile
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

HarnessMode = Literal["ANSWER_ONLY", "ROUTING_ONLY", "INTERCEPT_FIRST_TOOL_CALL", "LIVE_MCP"]


class Settings(BaseSettings):
    """Process-wide settings (single agent, evaluation and live MCP modes)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ------------------------------------------------------------------
    # Model — Usage Guard resolves pricing for the configured model.
    # ------------------------------------------------------------------
    model: str = Field(
        default="gpt-6-sol",
        validation_alias=AliasChoices("MODEL_NAME", "WATTWEAVE_AGENT_MODEL"),
    )
    demo_model: bool = False
    temperature: float = 0.0
    max_tokens: int = 8192
    max_tool_iterations: int = Field(default=8, gt=0)
    reasoning_effort: Literal["low", "medium", "high"] = Field(
        default="low", validation_alias="MODEL_REASONING_EFFORT"
    )
    openai_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("LLM_API_KEY", "OPENAI_API_KEY"),
    )
    openai_base_url: str = Field(
        default="http://127.0.0.1:8317/v1",
        validation_alias="OPENAI_BASE_URL",
    )

    model_observation_enabled: bool = Field(
        default=False, validation_alias="WATTWEAVE_AGENT_MODEL_OBSERVATION_ENABLED"
    )
    reasoning_summary: Literal["off", "auto", "detailed"] = Field(
        default="off", validation_alias="MODEL_REASONING_SUMMARY"
    )
    tokenizer_cache_dir: str = Field(
        default=str(Path(tempfile.gettempdir()) / "data-gym-cache"),
        validation_alias="TIKTOKEN_CACHE_DIR",
    )
    model_observation_input_snapshot_enabled: bool = Field(
        default=False, validation_alias="WATTWEAVE_AGENT_MODEL_OBSERVATION_INPUT_SNAPSHOT_ENABLED"
    )

    # ------------------------------------------------------------------
    # Phase A harness mode (see architecture doc §5 mode matrix).
    # ------------------------------------------------------------------
    harness_mode: HarnessMode = Field(
        default="ANSWER_ONLY",
        validation_alias=AliasChoices("WATTWEAVE_AGENT_HARNESS_MODE", "HARNESS_MODE"),
    )
    plant_mcp_endpoint: str = Field(
        default="http://127.0.0.1:8000/mcp",
        validation_alias="WATTWEAVE_PLANT_MCP_ENDPOINT",
    )

    # ------------------------------------------------------------------
    # Skill + system prompt + filesystem root
    # ------------------------------------------------------------------
    skills_dir: Path = Field(
        default=Path("/"),
        validation_alias=AliasChoices("WATTWEAVE_AGENT_SKILLS_DIR", "SKILLS_DIR"),
    )
    system_prompt_path: Path = Field(default=Path("./agents/home-energy-agent/system-prompt.md"))
    fs_root: Path = Field(
        default=Path("skills"),
        validation_alias=AliasChoices("WATTWEAVE_AGENT_FS_ROOT", "FS_ROOT"),
    )
    shared_root: Path = Field(
        default=Path("shared"),
        validation_alias="WATTWEAVE_AGENT_SHARED_ROOT",
    )

    # Conversation compaction; thresholds use the framework's approximate counts.
    tool_token_limit_before_evict: int = Field(
        default=10000, gt=0, validation_alias="WATTWEAVE_AGENT_TOOL_TOKEN_LIMIT_BEFORE_EVICT"
    )
    summary_trigger_tokens: int = Field(
        default=32000, gt=0, validation_alias="WATTWEAVE_AGENT_SUMMARY_TRIGGER_TOKENS"
    )
    summary_keep_messages: int = Field(
        default=6, ge=1, validation_alias="WATTWEAVE_AGENT_SUMMARY_KEEP_MESSAGES"
    )
    summary_input_token_limit: int | None = Field(
        default=None, gt=0, validation_alias="WATTWEAVE_AGENT_SUMMARY_INPUT_TOKEN_LIMIT"
    )
    summary_prompt_path: Path = Field(
        default=Path("./agents/home-energy-agent/summary-prompt.md"),
        validation_alias="WATTWEAVE_AGENT_SUMMARY_PROMPT_PATH",
    )

    @field_validator("summary_input_token_limit", mode="before")
    @classmethod
    def parse_summary_input_limit(cls, value: object) -> object:
        """An empty value or 'none' explicitly disables summary input trimming."""
        if isinstance(value, str) and value.strip().lower() in {"", "none", "null"}:
            return None
        return value

    # ------------------------------------------------------------------
    # Chat server (V1 standalone web frontend). See
    # docs/superpowers/specs/2026-09-19-agent-chat-frontend-design.md §4.5.
    # ------------------------------------------------------------------
    dev_auth_token: str = Field(
        default="dev-token",
        validation_alias="WATTWEAVE_AGENT_DEV_AUTH_TOKEN",
    )
    dev_user_id: str = Field(
        default="dev-user",
        validation_alias="WATTWEAVE_AGENT_DEV_USER_ID",
    )
    plant_registry_raw: str = Field(
        default=(
            '[{"plant_id": "plant_demo", "name": "示例家庭电站", "timezone": "Asia/Shanghai"}]'
        ),
        validation_alias="WATTWEAVE_AGENT_PLANT_REGISTRY",
    )
    usage_redis_url: str = Field(default="", validation_alias="WATTWEAVE_AGENT_USAGE_REDIS_URL")
    database_url: str = Field(default="", validation_alias="WATTWEAVE_AGENT_DATABASE_URL")
    usage_monthly_requests: int = Field(
        default=300, ge=1, validation_alias="WATTWEAVE_AGENT_MONTHLY_REQUESTS"
    )
    usage_requests_per_minute: int = Field(
        default=5, ge=1, validation_alias="WATTWEAVE_AGENT_REQUESTS_PER_MINUTE"
    )
    usage_monthly_usd: Decimal = Field(
        default=Decimal("20"), gt=0, validation_alias="WATTWEAVE_AGENT_MONTHLY_USD"
    )

    # ------------------------------------------------------------------
    # Observability (process-wide provider; restart to switch)
    # ------------------------------------------------------------------
    enable_tracing: bool = True
    trace_traffic_source: Literal["business", "internal", "evaluation"] = Field(
        default="internal", validation_alias="WATTWEAVE_TRACE_TRAFFIC_SOURCE"
    )
    tracing_provider: Literal["langsmith", "langfuse"] = Field(
        default="langsmith", validation_alias="TRACING_PROVIDER"
    )
    langfuse_public_key: str = Field(default="", validation_alias="LANGFUSE_PUBLIC_KEY")
    langfuse_secret_key: str = Field(default="", validation_alias="LANGFUSE_SECRET_KEY")
    langfuse_base_url: str = Field(default="", validation_alias="LANGFUSE_BASE_URL")
    langsmith_api_key: str = Field(
        default="",
        validation_alias="LANGSMITH_API_KEY",
    )
    langsmith_project: str = Field(
        default="wattweave-energy-agent",
        validation_alias="LANGSMITH_PROJECT",
    )
    langsmith_tracing: bool = Field(
        default=True,
        validation_alias="LANGSMITH_TRACING",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide ``Settings`` singleton."""
    return Settings()
