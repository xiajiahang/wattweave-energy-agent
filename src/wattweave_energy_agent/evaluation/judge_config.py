"""Independent LLM-as-judge connection settings for evaluation scripts."""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class JudgeSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    model: str = Field(default="MiniMax-M3", validation_alias="JUDGE_MODEL_NAME")
    base_url: str = Field(
        default="https://api.minimax.cn/v1", validation_alias="JUDGE_OPENAI_BASE_URL"
    )
    api_key: str = Field(default="", validation_alias="JUDGE_LLM_API_KEY")

    def require_key(self) -> str:
        if not self.api_key:
            raise RuntimeError("JUDGE_LLM_API_KEY is required for LLM-as-judge runs")
        return self.api_key
