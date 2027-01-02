from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Arca API"
    app_env: str = "dev"
    aws_region: str = "eu-north-1"
    table_name: str = "ArcaTable"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    cognito_user_pool_id: str = ""
    cognito_client_id: str = ""
    public_base_url: str = ""
    media_bucket_name: str = ""
    gemini_api_key: str = ""
    gemini_extract_model: str = "gemini-2.5-flash"


@lru_cache
def get_settings() -> Settings:
    return Settings()
