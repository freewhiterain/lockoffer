from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPOSITORY_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["development", "test", "production"] = "development"
    demo_mode: bool = False
    secret_key: SecretStr = SecretStr("development-only-secret-do-not-use-in-production-123456")
    internal_render_token: SecretStr = SecretStr("development-render-token-change-before-deploy")
    database_url: str = "postgresql+asyncpg://lockoffer:lockoffer_pass@localhost:5432/lockoffer"
    database_url_test: str | None = None
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    frontend_internal_url: str = "http://localhost:3000"
    question_search_url: str = ""

    llm_provider: Literal["openai_compatible", "mock"] = "mock"
    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_api_key: SecretStr = SecretStr("")
    llm_model_fast: str = "qwen-plus"
    llm_model_strong: str = "qwen-max"

    embedding_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    embedding_api_key: SecretStr = SecretStr("")
    embedding_model: str = "text-embedding-v3"
    embedding_dim: int = 1024

    speech_provider: Literal["dashscope", "mock"] = "mock"
    dashscope_api_key: SecretStr = SecretStr("")
    qwen_realtime_user_ids: frozenset[UUID] = frozenset()
    dashscope_asr_base_url: str = "https://dashscope.aliyuncs.com/api/v1"
    asr_model: str = "paraformer-realtime-v2"
    asr_file_model: str = "paraformer-v2"
    tts_model: str = "cosyvoice-v1"
    tts_voice: str = "longxiaochun"

    storage_provider: Literal["local", "s3"] = "local"
    local_storage_dir: Path = REPOSITORY_ROOT / "uploads"
    s3_bucket: str | None = None
    s3_region: str | None = None
    s3_endpoint_url: str | None = None

    def qwen_available(self, user_id: UUID) -> bool:
        return user_id in self.qwen_realtime_user_ids and bool(
            self.dashscope_api_key.get_secret_value().strip()
        )

    @model_validator(mode="after")
    def reject_development_secrets_in_production(self) -> "Settings":
        if self.app_env == "production":
            secret_key = self.secret_key.get_secret_value().strip()
            if len(secret_key) < 32 or secret_key.lower().startswith(
                ("development-", "replace-with", "change-me", "changeme")
            ):
                raise ValueError("SECRET_KEY must be replaced before production use")
            render_token = self.internal_render_token.get_secret_value().strip()
            if len(render_token) < 32 or render_token.lower().startswith(
                ("development-", "replace-with", "change-me", "changeme")
            ):
                raise ValueError("INTERNAL_RENDER_TOKEN must be replaced before production use")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
