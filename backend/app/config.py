from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_env: Literal["local", "dev", "prod"] = "local"
    app_port: int = 8000

    admin_api_key: str = "change-me"

    database_url: str = "sqlite+aiosqlite:///./data/auris.db"

    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    deepgram_api_key: str = ""

    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = ""

    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_phone_number: str = ""
    twilio_websocket_url: str = ""

    telnyx_api_key: str = ""
    telnyx_connection_id: str = ""
    telnyx_phone_number: str = ""
    telnyx_websocket_url: str = ""

    moss_project_id: str = ""
    moss_project_key: str = ""
    moss_index_name: str = "auris-faqs"

    backend_url: str = "http://localhost:8000"


@lru_cache
def get_settings() -> Settings:
    return Settings()
