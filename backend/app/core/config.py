import re
from pathlib import Path
from typing import Literal

from pydantic import Field, HttpUrl, SecretStr, field_validator, model_validator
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
            if "*" in str(url) or url.path != "/" or any(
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

    otp_provider: Literal["disabled", "simulated"] = "disabled"
    otp_digest_secret: SecretStr = Field(default=SecretStr(""), repr=False)
    otp_length: int = Field(6, ge=6, le=8)
    otp_ttl_seconds: int = Field(300, ge=60, le=600)
    otp_cooldown_seconds: int = Field(60, ge=1, le=600)
    otp_max_attempts: int = Field(5, ge=1, le=10)
    auth_window_seconds: int = Field(900, ge=60, le=86400)
    otp_request_phone_limit: int = Field(5, ge=1, le=100)
    otp_request_ip_limit: int = Field(25, ge=1, le=1000)
    otp_verify_phone_limit: int = Field(15, ge=1, le=100)
    otp_verify_ip_limit: int = Field(75, ge=1, le=1000)
    session_days: int = Field(30, ge=1, le=90)
    cookie_secure: bool = True
    cookie_samesite: Literal["strict", "lax", "none"] = "lax"
    csrf_header: str = Field("X-CSRF-Token", pattern=r"^X-CSRF-[A-Za-z0-9-]+$")

    @model_validator(mode="after")
    def auth_safety(self):
        local = self.environment in {"development", "test"}
        if not self.cookie_secure and (not local or self.cookie_samesite == "none"):
            raise ValueError("Secure cookies are required for this configuration")
        if not local and (self.debug or any(url.scheme != "https" for url in self.cors_origins)):
            raise ValueError("Deployment requires HTTPS origins and debug disabled")
        if self.otp_provider == "simulated":
            if not local or any(url.host not in {"localhost", "127.0.0.1", "[::1]"}
                                for url in self.cors_origins):
                raise ValueError("Simulation is restricted to local development and tests")
            secret = self.otp_digest_secret.get_secret_value()
            if not re.fullmatch(r"[a-fA-F0-9]{64}", secret) or len(set(secret)) < 8:
                raise ValueError("Generate a random 32-byte OTP_DIGEST_SECRET encoded as hex")
        return self
