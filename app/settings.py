"""Application settings for the Level 2 API and persistence layer."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    """Runtime configuration loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "PyExchange Simulator API"
    environment: str = "development"
    database_url: str = Field(
        default="postgresql+psycopg://pyexchange:pyexchange@localhost:5432/pyexchange",
        alias="DATABASE_URL",
    )
    sql_echo: bool = False
    default_list_limit: int = 100
    max_list_limit: int = 500
