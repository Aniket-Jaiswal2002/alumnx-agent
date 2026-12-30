from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=Path(__file__).resolve().parents[2] / ".env", extra="ignore")

    database_url: str
    cookie_secret: str = Field(min_length=8)
    cookie_secure: bool = True

    gemini_api_key: str = ""
    groq_api_key: str = ""
    alumnx_mcp_url: str = ""
    dashboard_passcode: str = ""

    primary_provider: str = "gemini"
    fallback_provider: str = "groq"
    model_limits: dict[str, dict] = {}
