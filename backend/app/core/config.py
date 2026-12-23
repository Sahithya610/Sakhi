from pathlib import Path
from typing import Literal

from pydantic import Field, HttpUrl, SecretStr, field_validator
from sqlalchemy import URL
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        str_strip_whitespace=True,
        hide_input_in_errors=True,
    )

    app_name: str = Field("Sakhi", min_length=1)
    app_version: str = Field("0.1.0", min_length=1)
    environment: Literal["development", "test", "staging", "production"] = "development"
    debug: bool = False
    api_prefix: str = Field("/api/v1", pattern=r"^(/[a-zA-Z0-9_-]+)+$")
    cors_origins: list[HttpUrl] = [HttpUrl("http://localhost:5173")]

    @field_validator("cors_origins")
    @classmethod
    def validate_origins(cls, origins: list[HttpUrl]) -> list[HttpUrl]:
        for url in origins:
            if url.path != "/" or any(
                part is not None
                for part in (url.username, url.password, url.query, url.fragment)
            ):
                raise ValueError("CORS origins must contain only scheme, host and optional port")
        return origins

    db_host: str = Field("localhost", min_length=1)
    db_port: int = Field(5432, ge=1, le=65535)
    db_name: str = Field("sakhi_db", min_length=1)
    db_user: str = Field("sakhi_user", min_length=1)
    db_password: SecretStr = Field(default=SecretStr(""), repr=False)
    test_db_name: str | None = None

    def database_url(self, *, testing: bool = False) -> URL:
        name = self.db_name
        if testing:
            if self.test_db_name != "sakhi_test" or self.db_name == "sakhi_test":
                raise ValueError("Require a separate TEST_DB_NAME=sakhi_test")
            name = self.test_db_name
        if not self.db_password:
            raise ValueError("Set DB_PASSWORD before using PostgreSQL")
        return URL.create(
            "postgresql+psycopg", username=self.db_user,
            password=self.db_password.get_secret_value(), host=self.db_host,
            port=self.db_port, database=name,
        )
