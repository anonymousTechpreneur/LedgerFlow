"""Application configuration loaded from environment variables via pydantic-settings.

All settings have safe defaults so the application boots without any .env file or secret keys.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed 12-factor configuration for LedgerFlow."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Core
    APP_ENV: Literal["local", "test", "production"] = "local"
    APP_VERSION: str = "0.1.0"
    APP_TIMEZONE: str = "Asia/Kolkata"
    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: Literal["json", "console"] = "json"
    LOG_INCLUDE_TEXT: bool = True
    DATABASE_URL: str = "postgresql+psycopg://ledgerflow:ledgerflow@db:5432/ledgerflow"
    DATA_DIR: Path = Path("/data")
    COOKIE_SECURE: bool = False
    AUTH_SESSION_TTL_HOURS: int = 720
    ALLOW_SETUP: bool = True
    SEED_DEMO: bool = True
    DEMO_USERNAME: str = "demo"
    DEMO_PASSWORD: str = "demo1234"  # noqa: S105
    DEBUG_ENDPOINTS_ENABLED: bool = True
    RATE_LIMIT_LOGIN_PER_MIN: int = 5
    RATE_LIMIT_UTTERANCES_PER_MIN: int = 30
    ALLOW_NEGATIVE_STOCK_WITH_ACK: bool = True

    # LLM and Agents
    LLM_RUNTIME: Literal["auto", "pydantic_ai", "fake", "disabled"] = "auto"
    LLM_INTENT_MODEL: str = ""
    LLM_SQL_MODEL: str = ""
    LLM_TIMEOUT_S: float = 10.0
    LLM_SCHEMA_RETRIES: int = 1
    LLM_MAX_CALLS_PER_UTTERANCE: int = 3
    LLM_MAX_CALLS_PER_MINUTE: int = 60
    LLM_CONTEXT_POLICY: Literal["standard", "minimal"] = "standard"
    LLM_PRICES_JSON: str = "{}"
    LLM_FAKE_FIXTURES: Path = Path("tests/fixtures/fake_llm.yaml")
    SQL_AGENT_ENABLED: bool = True
    SQL_AGENT_MAX_ROWS: int = 200
    SQL_AGENT_TIMEOUT_MS: int = 3000
    SQL_AGENT_SUMMARIZE: bool = False

    # Matching
    MATCH_UNIQUE_MIN: float = 88.0
    MATCH_MARGIN_MIN: float = 6.0
    MATCH_OPTION_MIN: float = 60.0
    SHORTLIST_PRODUCTS: int = 30
    SHORTLIST_PARTIES: int = 10

    # Speech
    SPEECH_INPUTS: str = "wispr_dictation,google_stt"
    SPEECH_DEFAULT: str = "wispr_dictation"
    STT_MIN_CONFIDENCE: float = 0.80
    STT_MAX_AUDIO_SECONDS: int = 30
    STT_MAX_AUDIO_BYTES: int = 2_000_000
    GOOGLE_STT_PROJECT_ID: str = ""
    GOOGLE_STT_LOCATION: str = "global"
    GOOGLE_STT_MODEL: str = "chirp_2"
    GOOGLE_STT_LANGUAGES: str = "hi-IN,en-IN"
    GOOGLE_APPLICATION_CREDENTIALS: str = ""
    SPEAKER_VERIFIER: Literal["none"] = "none"

    # Web / Deploy
    TRUSTED_PROXIES: str = "*"

    @field_validator("DATA_DIR", "LLM_FAKE_FIXTURES", mode="before")
    @classmethod
    def _coerce_path(cls, v: Any) -> Path:
        return Path(v)

    @property
    def effective_sql_model(self) -> str:
        """Return LLM_SQL_MODEL or fall back to LLM_INTENT_MODEL."""
        return self.LLM_SQL_MODEL.strip() or self.LLM_INTENT_MODEL.strip()

    @property
    def llm_prices(self) -> dict[str, dict[str, float]]:
        """Parse LLM_PRICES_JSON into a model-to-rates mapping."""
        try:
            data = json.loads(self.LLM_PRICES_JSON or "{}")
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}

    @property
    def speech_input_list(self) -> list[str]:
        """Return configured speech input identifiers."""
        return [item.strip() for item in self.SPEECH_INPUTS.split(",") if item.strip()]

    @property
    def google_stt_language_list(self) -> list[str]:
        """Return configured Google STT language codes."""
        return [item.strip() for item in self.GOOGLE_STT_LANGUAGES.split(",") if item.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
