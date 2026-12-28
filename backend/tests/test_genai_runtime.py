import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from pydantic import ValidationError

from app import main as main_module
from app.services.genai_runtime import (
    BACKEND_ENV_FILE,
    GenAIRuntime,
    close_llm_client,
    genai_provider_pool,
)
from app.core.config import Settings as BackendSettings
from sakhi_genai.genai.activity_provider import FlatActivityExtractionProvider
from sakhi_genai.genai.config import Settings
from sakhi_genai.genai.llm_client import LLMClient


def run(coro):
    return asyncio.run(coro)


class FakeAsyncClient:
    def __init__(self, calls):
        self.calls = calls
        self.models = SimpleNamespace(generate_content=self.no_request)

    async def no_request(self, **kwargs):
        raise AssertionError("mocked startup must not call Gemini")

    async def aclose(self):
        self.calls.append("async_close")


class FakeSdkClient:
    def __init__(self, calls):
        self.calls = calls
        self.aio = FakeAsyncClient(calls)

    def close(self):
        self.calls.append("sync_close")


def fake_client(settings, calls):
    return LLMClient(settings, client=FakeSdkClient(calls))


def test_provider_initializes_once_with_real_flat_provider_and_closes_both_transports():
    calls = []
    clients = []

    def client_factory(settings):
        clients.append(settings)
        return fake_client(settings, calls)

    async def check():
        async with genai_provider_pool(
            settings_factory=lambda **kwargs: Settings("mock-key"),
            client_factory=client_factory,
        ) as runtime:
            assert isinstance(runtime.provider, FlatActivityExtractionProvider)
            assert runtime.initialized is True
            assert runtime.status == "initialized_not_wired"
            assert len(clients) == 1
            assert calls == []
        assert calls == ["async_close", "sync_close"]

    run(check())


def test_missing_credentials_explicitly_disables_without_constructing_client():
    async def check():
        async with genai_provider_pool(
            settings_factory=lambda **kwargs: Settings(""),
            client_factory=lambda settings: pytest.fail("client must not be created"),
            provider_factory=lambda client: pytest.fail("provider must not be created"),
        ) as runtime:
            assert runtime.provider is None
            assert runtime.initialized is False
            assert runtime.status == "disabled_missing_credentials"

    run(check())


def test_invalid_configuration_fails_startup_before_client_initialization(monkeypatch):
    monkeypatch.setenv("LLM_TEMPERATURE", "2.1")

    async def check():
        with pytest.raises(ValueError, match="LLM_TEMPERATURE"):
            async with genai_provider_pool(
                settings_factory=Settings.from_env,
                client_factory=lambda settings: pytest.fail("client must not be created"),
            ):
                pass

    run(check())


def test_provider_construction_failure_closes_client_and_propagates():
    calls = []
    llm = fake_client(Settings("mock-key"), calls)

    async def check():
        with pytest.raises(RuntimeError, match="provider construction failed"):
            async with genai_provider_pool(
                settings_factory=lambda **kwargs: Settings("mock-key"),
                client_factory=lambda settings: llm,
                provider_factory=lambda client: (_ for _ in ()).throw(
                    RuntimeError("provider construction failed")
                ),
            ):
                pass

    run(check())
    assert calls == ["async_close", "sync_close"]


def test_async_cleanup_cancellation_still_attempts_sync_close():
    calls = []

    class CancelledAsyncClient(FakeAsyncClient):
        async def aclose(self):
            calls.append("async_close")
            raise asyncio.CancelledError()

    sdk_client = FakeSdkClient(calls)
    sdk_client.aio = CancelledAsyncClient(calls)
    llm = LLMClient(Settings("mock-key"), client=sdk_client)

    with pytest.raises(asyncio.CancelledError):
        run(close_llm_client(llm))
    assert calls == ["async_close", "sync_close"]


def test_main_lifespan_preserves_speech_and_transcription_pools(monkeypatch):
    events = []
    provider = object()

    @asynccontextmanager
    async def fake_genai():
        events.append("genai_enter")
        try:
            yield GenAIRuntime(None, "disabled_missing_credentials")
        finally:
            events.append("genai_exit")

    @asynccontextmanager
    async def fake_speech(config):
        events.append("speech_enter")
        try:
            yield "speech_pool"
        finally:
            events.append("speech_exit")

    @asynccontextmanager
    async def fake_transcription(config):
        events.append("transcription_enter")
        try:
            yield "transcription_pool"
        finally:
            events.append("transcription_exit")

    monkeypatch.setattr(main_module, "genai_provider_pool", fake_genai)
    monkeypatch.setattr(main_module, "speech_pool", fake_speech)
    monkeypatch.setattr(main_module, "transcription_pool", fake_transcription)
    app = FastAPI(lifespan=main_module.lifespan)
    app.state.settings = main_module.settings
    app.get("/health")(lambda: {"status": "ok"})

    with TestClient(app) as client:
        assert app.state.genai_provider is None
        assert app.state.genai_initialized is False
        assert app.state.genai_status == "disabled_missing_credentials"
        assert client.get("/health").json() == {"status": "ok"}
        assert events == ["genai_enter", "speech_enter", "transcription_enter"]

    assert events == [
        "genai_enter", "speech_enter", "transcription_enter",
        "transcription_exit", "speech_exit", "genai_exit",
    ]
    assert app.state.genai_status == "stopped"


def test_later_pool_startup_failure_closes_previously_entered_genai(monkeypatch):
    events = []

    @asynccontextmanager
    async def fake_genai():
        events.append("genai_enter")
        try:
            yield GenAIRuntime(None, "disabled_missing_credentials")
        finally:
            events.append("genai_exit")

    @asynccontextmanager
    async def failed_speech(config):
        events.append("speech_enter")
        raise RuntimeError("speech pool startup failed")
        yield None

    monkeypatch.setattr(main_module, "genai_provider_pool", fake_genai)
    monkeypatch.setattr(main_module, "speech_pool", failed_speech)
    app = FastAPI(lifespan=main_module.lifespan)
    app.state.settings = main_module.settings

    with pytest.raises(RuntimeError, match="speech pool startup failed"):
        with TestClient(app):
            pass
    assert events == ["genai_enter", "speech_enter", "genai_exit"]
    assert app.state.genai_provider is None
    assert app.state.genai_initialized is False


def test_backend_env_file_is_loaded_before_existing_genai_settings():
    assert BACKEND_ENV_FILE.name == ".env"
    assert BACKEND_ENV_FILE.parent.name == "backend"


def test_combined_dotenv_loads_backend_and_genai_settings_without_relaxing_backend_validation(
    tmp_path, monkeypatch
):
    for name in (
        "GEMINI_API_KEY", "GEMINI_MODEL", "LLM_TEMPERATURE",
        "LLM_MAX_OUTPUT_TOKENS", "LLM_TIMEOUT_SECONDS", "LLM_MAX_RETRIES",
    ):
        monkeypatch.delenv(name, raising=False)
    # genai_provider_pool loads the explicit backend dotenv file. Prevent the
    # GenAI settings helper's conventional cwd lookup from loading the real
    # developer dotenv file into this isolated test.
    monkeypatch.setattr("sakhi_genai.genai.config.load_dotenv", lambda *args, **kwargs: False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "DB_HOST=localhost\nDB_PORT=5433\nDB_NAME=sakhi_db\nDB_USER=sakhi_user\n"
        "DB_PASSWORD=test-only-secret\nTEST_DB_NAME=sakhi_test\n"
        "GEMINI_API_KEY=mock-key\nGEMINI_MODEL=gemini-test\n"
        "LLM_TEMPERATURE=0.25\nLLM_MAX_OUTPUT_TOKENS=512\n"
        "LLM_TIMEOUT_SECONDS=13\nLLM_MAX_RETRIES=2\n",
        encoding="utf-8",
    )

    backend = BackendSettings(_env_file=env_file)
    assert (backend.db_host, backend.db_port, backend.db_name, backend.db_user) == (
        "localhost", 5433, "sakhi_db", "sakhi_user"
    )
    assert backend.test_db_name == "sakhi_test"
    assert backend.database_url(testing=True).database == "sakhi_test"

    monkeypatch.setattr("app.services.genai_runtime.BACKEND_ENV_FILE", Path(env_file))
    captured = []

    async def check():
        async with genai_provider_pool(
            settings_factory=Settings.from_env,
            client_factory=lambda settings: captured.append(settings) or object(),
            provider_factory=lambda client: object(),
        ) as runtime:
            assert runtime.initialized is True

    run(check())
    assert len(captured) == 1
    assert captured[0] == Settings(
        "mock-key", "gemini-test", 0.25, 512, 13, 2
    )


def test_backend_still_rejects_genuinely_unknown_dotenv_fields(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "DB_HOST=localhost\nUNRECOGNIZED_BACKEND_SETTING=unexpected\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError) as error:
        main_module.Settings(_env_file=env_file)
    assert "extra_forbidden" in str(error.value)


def test_missing_credentials_and_invalid_genai_settings_from_combined_dotenv(
    tmp_path, monkeypatch
):
    for name in (
        "GEMINI_API_KEY", "GEMINI_MODEL", "LLM_TEMPERATURE",
        "LLM_MAX_OUTPUT_TOKENS", "LLM_TIMEOUT_SECONDS", "LLM_MAX_RETRIES",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("sakhi_genai.genai.config.load_dotenv", lambda *args, **kwargs: False)
    env_file = tmp_path / ".env"
    env_file.write_text("LLM_TEMPERATURE=0.1\n", encoding="utf-8")
    monkeypatch.setattr("app.services.genai_runtime.BACKEND_ENV_FILE", Path(env_file))

    async def check_missing():
        async with genai_provider_pool(
            settings_factory=Settings.from_env,
            client_factory=lambda settings: pytest.fail("missing key must disable provider"),
        ) as runtime:
            assert runtime.status == "disabled_missing_credentials"

    run(check_missing())

    for name in (
        "GEMINI_API_KEY", "GEMINI_MODEL", "LLM_TEMPERATURE",
        "LLM_MAX_OUTPUT_TOKENS", "LLM_TIMEOUT_SECONDS", "LLM_MAX_RETRIES",
    ):
        monkeypatch.delenv(name, raising=False)
    env_file.write_text(
        "GEMINI_API_KEY=mock-key\nLLM_TEMPERATURE=2.5\n", encoding="utf-8"
    )

    async def check_invalid():
        with pytest.raises(ValueError, match="LLM_TEMPERATURE"):
            async with genai_provider_pool(
                settings_factory=Settings.from_env,
                client_factory=lambda settings: pytest.fail("invalid config must fail first"),
            ):
                pass

    run(check_invalid())


def test_installed_sdk_exposes_supported_sync_and_async_close_methods():
    from google import genai
    from google.genai.client import AsyncClient

    assert callable(genai.Client.close)
    assert callable(AsyncClient.aclose)
    assert not hasattr(AsyncClient, "close")


def test_backend_and_genai_packages_coexist_with_expected_import_roots():
    import app
    import sakhi_genai

    assert "backend" in str(app.__file__).replace("\\", "/").split("/")
    assert "sakhi_genai" in str(sakhi_genai.__file__).replace("\\", "/")
