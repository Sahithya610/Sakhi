"""App-scoped lifecycle for the optional GenAI extraction provider."""

from contextlib import asynccontextmanager
from dataclasses import dataclass
import asyncio
import logging
from pathlib import Path
from typing import Any, AsyncIterator, Callable

from dotenv import load_dotenv
from sakhi_genai.genai.activity_provider import FlatActivityExtractionProvider
from sakhi_genai.genai.config import Settings as GenAISettings
from sakhi_genai.genai.llm_client import LLMClient

logger = logging.getLogger("uvicorn.error.sakhi.genai")
BACKEND_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


@dataclass(frozen=True)
class GenAIRuntime:
    """A provider for this application lifespan, or an explicit disabled state."""

    provider: FlatActivityExtractionProvider | None
    status: str

    @property
    def initialized(self) -> bool:
        return self.provider is not None


async def close_llm_client(llm_client: Any) -> None:
    """Close both SDK transports, attempting sync cleanup even if async cleanup fails."""
    sdk_client = getattr(llm_client, "client", None)
    if sdk_client is None:
        return

    async_client = getattr(sdk_client, "aio", None)
    async_close = getattr(async_client, "aclose", None)
    cancelled: asyncio.CancelledError | None = None
    if callable(async_close):
        try:
            await async_close()
        except asyncio.CancelledError as exc:
            cancelled = exc
            logger.error("GenAI asynchronous SDK cleanup was cancelled")
        except Exception:
            # SDK exceptions may contain request details. Keep shutdown logs safe.
            logger.error("GenAI asynchronous SDK cleanup failed")

    sync_close = getattr(sdk_client, "close", None)
    if callable(sync_close):
        try:
            sync_close()
        except Exception:
            logger.error("GenAI synchronous SDK cleanup failed")
    if cancelled is not None:
        raise cancelled


@asynccontextmanager
async def genai_provider_pool(
    *,
    settings_factory: Callable[..., GenAISettings] = GenAISettings.from_env,
    client_factory: Callable[[GenAISettings], Any] = LLMClient,
    provider_factory: Callable[[Any], FlatActivityExtractionProvider] = FlatActivityExtractionProvider,
) -> AsyncIterator[GenAIRuntime]:
    """Create one provider for one lifespan; missing credentials disable it safely.

    Invalid non-credential configuration fails startup. No API request is made
    to validate credentials. Provider construction errors close any client that
    was already created before propagating the startup failure.
    """
    # The backend's BaseSettings loads backend/.env without exporting its
    # values. Load that same file into the process environment first so the
    # existing GenAI Settings implementation sees the backend configuration.
    # Process variables take precedence over file values.
    load_dotenv(BACKEND_ENV_FILE, override=False)
    settings = settings_factory(require_api_key=False)
    if not settings.gemini_api_key:
        yield GenAIRuntime(provider=None, status="disabled_missing_credentials")
        return

    llm_client = client_factory(settings)
    try:
        provider = provider_factory(llm_client)
    except BaseException:
        await close_llm_client(llm_client)
        raise

    runtime = GenAIRuntime(provider=provider, status="initialized_not_wired")
    try:
        yield runtime
    finally:
        await close_llm_client(llm_client)
