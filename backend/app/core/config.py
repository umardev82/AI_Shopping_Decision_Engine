"""Environment configuration. Runtime-tunable values live in app/core/runtime.py."""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+asyncpg://shopping@127.0.0.1:5433/shopping"
    redis_url: str = "redis://127.0.0.1:6380/0"
    secret_key: str = "dev-only-secret"
    admin_token: str = "dev-admin"
    cors_origins: str = "http://localhost:5173"
    data_mode: Literal["demo", "live"] = "demo"

    tavily_api_key: str = ""
    serpapi_api_key: str = ""
    serpapi_max_products: int = 5  # each search costs this many SerpApi calls plus one
    storefront_enabled: bool = True
    firecrawl_api_key: str = ""

    openai_api_key: str = ""
    model_intent: str = "gpt-6.2-sol"
    model_extract: str = "gpt-6-luna"
    model_explain: str = "gpt-6.2-sol"
    llm_timeout_s: float = 25

    tryon_provider: Literal["mock", "google"] = "mock"
    google_cloud_project: str = ""
    google_cloud_region: str = "us-central1"
    private_storage_dir: Path = BACKEND_DIR / "private_storage"

    user_agent: str = "ShoppingDecisionEngineBot/0.1"
    fetch_interval_s: float = 1.5  # gap between retailer requests, per platform group
    # Set only when a reverse proxy you control sets X-Forwarded-For.
    trust_proxy: bool = False

    @model_validator(mode="after")
    def _safe_production(self):
        if self.environment == "production":
            for name in ("secret_key", "admin_token"):
                v = getattr(self, name)
                if len(v) < 24 or v.startswith(("dev-", "change-me")):
                    raise ValueError(f"{name.upper()} must be a random value of 24+ characters in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
