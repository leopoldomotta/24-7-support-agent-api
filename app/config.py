from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "24/7 Customer Support API"
    environment: str = "development"
    response_language: Literal["auto", "en", "pt-BR"] = "auto"
    llm_model: str = "openai/gpt-4o-mini"
    llm_api_key: str | None = None
    llm_api_base: str | None = None
    llm_temperature: float = Field(default=0.2, ge=0, le=2)
    llm_timeout_seconds: float = Field(default=30, gt=0)
    knowledge_dir: Path = Path("knowledge_base")
    max_knowledge_chars: int = Field(default=20_000, gt=0)
    meta_verify_token: str | None = None
    meta_access_token: str | None = None
    meta_app_secret: str | None = None
    meta_graph_version: str = "v21.0"
    whatsapp_phone_number_id: str | None = None
    meta_auto_reply: bool = False
    session_ttl_seconds: int = Field(default=3600, gt=0)
    max_session_history_messages: int = Field(default=20, gt=0, le=20)
    max_sessions: int = Field(default=10_000, gt=0)


@lru_cache
def get_settings() -> Settings:
    return Settings()
