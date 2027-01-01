import logging
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException

from app.api import auth, business, conversation, events, operations, speech
from app.api.common import ERRORS
from app.core.config import Settings
from app.core.temporal import DEFAULT_ZONE, device_zone, zone_for
from app.schemas.common import Health, Root
from app.services.ledger import LedgerError
from app.services.speech import speech_pool
from app.services.transcription import transcription_pool
from app.services.genai_runtime import genai_provider_pool

settings = Settings()
logger = logging.getLogger("uvicorn.error.sakhi")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting Sakhi in %s", settings.environment)
    app.state.genai_provider = None
    app.state.genai_initialized = False
    app.state.genai_status = "starting"
    try:
        async with AsyncExitStack() as stack:
            genai_runtime = await stack.enter_async_context(genai_provider_pool())
            pool = await stack.enter_async_context(speech_pool(app.state.settings))
            stt = await stack.enter_async_context(transcription_pool(app.state.settings))
            app.state.genai_provider = genai_runtime.provider
            app.state.genai_initialized = genai_runtime.initialized
            app.state.genai_status = genai_runtime.status
            yield {"speech": pool, "transcription": stt}
    finally:
        app.state.genai_provider = None
        app.state.genai_initialized = False
        app.state.genai_status = "stopped"
    logger.info("Stopping Sakhi")


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    debug=False,  # Never expose tracebacks in HTTP responses
    lifespan=lifespan,
)
app.state.settings = settings
app.state.genai_provider = None
app.state.genai_initialized = False
app.state.genai_status = "not_started"


class PrivateResponses:
    """Forward ASGI frames directly so interrupted speech never gets a clean EOF."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        names = Headers(scope=scope).getlist("X-Timezone")
        try:
            if len(names) > 1:
                raise ValueError("Duplicate timezone")
            zone = zone_for(names[0] if names else DEFAULT_ZONE)
        except ValueError:
            response = error_response(422, headers={"Cache-Control": "no-store"}, details=[{
                "location": ["header", "X-Timezone"], "code": "invalid_timezone",
                "message": "Supply one valid IANA timezone",
            }])
            return await response(scope, receive, send)

        async def private_send(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        token = device_zone.set(zone.key)
        try:
            private = scope["path"].startswith(settings.api_prefix + "/")
            await self.app(scope, receive, private_send if private else send)
        finally:
            device_zone.reset(token)


app.add_middleware(PrivateResponses)

# CORS wraps validation failures as well as successful requests.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[str(origin).rstrip("/") for origin in settings.cors_origins],
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_credentials=True,
    allow_headers=["Content-Type", "Authorization", "X-Timezone", settings.csrf_header],
    expose_headers=["X-Error-Code", "Retry-After"],
)


def error_response(status: int, headers=None, details=None) -> JSONResponse:
    code, message = ERRORS.get(status, ("http_error", "Request failed"))
    error = {"status": status, "message": message}
    # Keep the Phase 1 unknown-route body unchanged.
    if status != 404:
        error["code"] = code
    if details:
        error["details"] = details
    return JSONResponse(
        {"error": error}, status_code=status,
        headers={**(headers or {}), "X-Error-Code": code},
    )


@app.exception_handler(LedgerError)
async def ledger_error(request: Request, exc: LedgerError):
    return JSONResponse(
        {"error": {"status": exc.status, "code": exc.code, "message": str(exc)}},
        status_code=exc.status, headers={"X-Error-Code": exc.code},
    )


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return error_response(exc.status_code, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    if request.url.path.endswith(("/speech/tts", "/understand", "/auth/login", "/auth/register")):
        # Even extra-field names may contain private text.
        return error_response(422)
    messages = {
        "missing": "Required field",
        "extra_forbidden": "Unexpected field",
        "uuid_parsing": "Expected a UUID",
        "decimal_max_places": "Too many decimal places",
        "json_invalid": "Malformed JSON",
        "greater_than": "Must exceed the minimum",
        "greater_than_equal": "Below the minimum",
    }
    details = [
        {
            "location": list(issue["loc"]),
            "code": issue["type"],
            "message": messages.get(issue["type"], "Invalid value"),
        }
        for issue in exc.errors()
    ]
    return error_response(422, details=details)


@app.exception_handler(Exception)
async def server_error(request: Request, exc: Exception):
    logger.error("Unhandled application error")
    return error_response(500, headers={"Cache-Control": "no-store"})


@app.get("/", response_model=Root)
async def root():
    return {"name": settings.app_name, "version": settings.app_version}


router = APIRouter()


@app.get("/health", response_model=Health)
@router.get("/health", response_model=Health)
async def health():
    return {"status": "ok"}


router.include_router(auth.router)
router.include_router(business.router)
router.include_router(conversation.router)
router.include_router(events.router)
router.include_router(operations.router)
router.include_router(speech.router)
router.include_router(speech.stt_router)
app.include_router(router, prefix=settings.api_prefix)
