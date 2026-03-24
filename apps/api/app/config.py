from pydantic_settings import BaseSettings
from pathlib import Path


class Settings(BaseSettings):
    llm_provider: str = "anthropic"
    anthropic_api_key: str | None = None
    openai_api_key: str | None = None
    gemini_api_key: str | None = None
    database_url: str
    upload_dir: str = "./uploads"
    environment: str = "development"
    frontend_url: str

    class Config:
        env_file = ".env"


settings = Settings()

# Ensure upload dir exists at import time
Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
