from typing import NoReturn

from fastapi import HTTPException

from app.schemas.common import ErrorResponse

ERRORS = {
    400: ("bad_request", "Invalid request"),
    401: ("unauthorized", "Authentication required"),
    403: ("forbidden", "Access denied"),
    404: ("not_found", "Not Found"),
    405: ("method_not_allowed", "Method Not Allowed"),
    409: ("conflict", "State conflict or duplicate request"),
    422: ("validation_error", "Invalid request"),
    429: ("rate_limited", "Please wait before trying again"),
    503: ("auth_unavailable", "Authentication unavailable"),
    500: ("internal_error", "Internal server error"),
    501: ("not_implemented", "This operation is not implemented"),
    502: ("speech_failed", "Speech synthesis failed"),
    504: ("speech_timeout", "Speech synthesis timed out"),
}

RESPONSES = {
    status: {"model": ErrorResponse, "description": message}
    for status, (_, message) in ERRORS.items() if status not in {405, 502, 504}
}


def unavailable() -> NoReturn:
    raise HTTPException(status_code=501, detail=ERRORS[501][1])
