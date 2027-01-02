"""Keep backend TestClient lifespans offline, independent of local settings."""
from contextlib import asynccontextmanager

import pytest


@asynccontextmanager
async def offline_genai():
    from app.services.genai_runtime import GenAIRuntime

    yield GenAIRuntime(None, "disabled_missing_credentials")


@asynccontextmanager
async def offline_audio(config):
    yield None


@pytest.fixture(autouse=True)
def offline_provider_pools(monkeypatch):
    # Patch the lifespan's imports before TestClient enters. Route overrides
    # alone happen too late to prevent SDK initialization. Leave dependency
    # overrides and app.state available for tests injecting their own fakes.
    from app import main

    monkeypatch.setattr(main, "genai_provider_pool", offline_genai)
    monkeypatch.setattr(main, "speech_pool", offline_audio)
    monkeypatch.setattr(main, "transcription_pool", offline_audio)
