import re
from pathlib import Path
from typing import Literal

from pydantic import Field, HttpUrl, SecretStr, field_validator, model_validator
from sqlalchemy import URL
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict


# These settings belong to sakhi_genai.genai.config.Settings. The backend dotenv
# file is shared with the app-scoped GenAI runtime, so keep these documented
# names out of backend model validation while continuing to reject every other
# unknown dotenv key.
_GENAI_DOTENV_KEYS = frozenset({
    "gemini_api_key",
    "gemini_model",
    "llm_temperature",
    "llm_max_output_tokens",
    "llm_timeout_seconds",
    "llm_max_retries",
})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        extra="forbid",
        str_strip_whitespace=True,
        hide_input_in_errors=True,
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        def backend_dotenv_only() -> dict[str, object]:
            values = dotenv_settings()
            return {
                key: value
                for key, value in values.items()
                if key.casefold() not in _GENAI_DOTENV_KEYS
            }

        # Filter only explicitly GenAI-owned dotenv keys. Unknown backend keys
        # remain visible to Pydantic and fail because extra="forbid".
        return init_settings, env_settings, backend_dotenv_only, file_secret_settings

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
            # Pin the demo connection even if libpq inherits a hostaddr override.
            query={"hostaddr": "::1" if self.db_host == "::1" else "127.0.0.1"}
            if self.demo_account_enabled else {},
        )

    tts_provider: Literal["disabled", "sarvam"] = "disabled"
    sarvam_api_key: SecretStr = Field(default=SecretStr(""), repr=False, exclude=True)
    sarvam_tts_model: Literal["bulbul:v4-flash"] = "bulbul:v4-flash"
    sarvam_tts_speaker: str = Field("aarti_hi_customer", max_length=128, pattern=r"^[a-z0-9_]*$")
    sarvam_tts_pace: float = Field(1.05, ge=0.5, le=2)
    sarvam_tts_loudness: float = Field(1.0, ge=0.1, le=2.5)
    sarvam_tts_pitch: float = Field(0.0, ge=-0.5, le=0.5)
    sarvam_tts_sample_rate: int = Field(24000, ge=8000, le=24000)
    sarvam_tts_codec: Literal["mp3"] = "mp3"
    tts_max_chars: int = Field(1000, ge=1, le=3500)
    tts_connect_seconds: float = Field(3, gt=0, le=15)
    tts_read_seconds: float = Field(10, gt=0, le=60)
    tts_total_seconds: float = Field(30, gt=0, le=120)
    tts_requests_per_minute: int = Field(6, ge=1, le=60)
    tts_max_streams: int = Field(4, ge=1, le=32)

    stt_provider: Literal["disabled", "sarvam"] = "disabled"
    sarvam_stt_model: Literal["saaras:v4"] = "saaras:v4"
    sarvam_stt_mode: Literal["codemix"] = "codemix"
    stt_max_audio_bytes: int = Field(5242880, ge=1, le=5242880)
    stt_max_audio_seconds: int = Field(30, ge=1, le=30)
    stt_connect_seconds: float = Field(3, gt=0, le=15)
    stt_read_seconds: float = Field(20, gt=0, le=60)
    stt_total_seconds: float = Field(30, gt=0, le=120)
    stt_requests_per_minute: int = Field(6, ge=1, le=60)
    stt_max_streams: int = Field(4, ge=1, le=32)

    @field_validator("sarvam_tts_sample_rate")
    @classmethod
    def streaming_rate(cls, rate):
        if rate not in {8000, 16000, 22050, 24000}:
            raise ValueError("Unsupported streaming sample rate")
        return rate

    local_password_auth: bool = False
    demo_account_enabled: bool = False
    register_ip_limit: int = Field(5, ge=1, le=100)
    login_ip_limit: int = Field(30, ge=1, le=1000)
    login_username_limit: int = Field(10, ge=1, le=100)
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

    @property
    def demo_account_allowed(self) -> bool:
        return (self.demo_account_enabled and self.environment == "development"
                and self.local_password_auth and self.db_host in {"localhost", "127.0.0.1", "::1"})

    @model_validator(mode="after")
    def auth_safety(self):
        if self.demo_account_enabled and not self.demo_account_allowed:
            raise ValueError("Demo account requires local development, password auth and loopback PostgreSQL")
        local = self.environment in {"development", "test"}
        if not self.cookie_secure and (not local or self.cookie_samesite == "none"):
            raise ValueError("Secure cookies are required for this configuration")
        if not local and (self.debug or any(url.scheme != "https" for url in self.cors_origins)):
            raise ValueError("Deployment requires HTTPS origins and debug disabled")
        if self.otp_provider == "simulated" or self.local_password_auth:
            if not local or any(url.host not in {"localhost", "127.0.0.1", "[::1]"}
                                for url in self.cors_origins):
                raise ValueError("Demo authentication is restricted to local development and tests")
            secret = self.otp_digest_secret.get_secret_value()
            if not re.fullmatch(r"[a-fA-F0-9]{64}", secret) or len(set(secret)) < 8:
                raise ValueError("Generate a random 32-byte OTP_DIGEST_SECRET encoded as hex")
        return self
