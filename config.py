"""Configuration and environment settings for the voice agent."""

from typing import List, Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # LLM (Standard OpenAI or Azure AI Foundry / Azure OpenAI)
    OPENAI_API_KEY: Optional[str] = None
    OPENAI_MODEL_NAME: str = "gpt-4o"

    # Azure AI Foundry / Azure OpenAI Configuration
    AZURE_OPENAI_API_KEY: Optional[str] = None
    AZURE_OPENAI_ENDPOINT: Optional[str] = None
    AZURE_OPENAI_DEPLOYMENT_NAME: Optional[str] = "gpt-4o"
    AZURE_OPENAI_API_VERSION: str = "2024-08-01-preview"

    # Vapi Telephony & Agent
    VAPI_API_KEY: Optional[str] = None
    VAPI_PHONE_NUMBER_ID: Optional[str] = None
    VAPI_ASSISTANT_ID: Optional[str] = None

    # Twilio / WhatsApp
    TWILIO_ACCOUNT_SID: Optional[str] = None
    TWILIO_AUTH_TOKEN: Optional[str] = None
    TWILIO_WA_FROM: str = "whatsapp:+14155238886"

    # Voice & Audio (ElevenLabs Indian Multilingual Voice)
    # Default: 'pFZP5JQG7iQjIQuC4Bku' (Lily) / 'nPczCjzI2devNBz1zQrb' (Brian) or custom cloned voice
    ELEVENLABS_VOICE_ID: str = "pFZP5JQG7iQjIQuC4Bku"

    # Contact & Portfolio (Configured strictly via .env)
    PILOT_PHONE_NUMBER: str = "+910000000000"
    MY_CONTACT_NUMBER: str = "+910000000000"
    PORTFOLIO_URL: str = ""

    # Persistence
    DB_PATH: str = "sessions.db"

    # Security & API Protection
    API_SECRET_KEY: Optional[str] = None
    VAPI_WEBHOOK_SECRET: Optional[str] = None
    ALLOWED_HOSTS: List[str] = []  # extra CORS origins

    # Abuse and cost limits (each request to the model costs money)
    RATE_LIMIT_PER_MINUTE: int = 30
    MAX_MESSAGE_CHARS: int = 1000
    MAX_TURNS_PER_CALL: int = 50
    MAX_LIVE_CALLS: int = 200
    CALL_IDLE_SECONDS: int = 3600
    LLM_TIMEOUT_SECONDS: float = 30.0

    # Operation Mode
    DRY_RUN: bool = False

    # Server Network
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    SERVER_BASE_URL: Optional[str] = None

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
