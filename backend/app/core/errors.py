import logging
from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

log = logging.getLogger("tabletap.errors")


class AppException(Exception):
    def __init__(self, status_code: int, code: str, message: str, details: dict | None = None):
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


def _payload(code: str, message: str, details: Any = None) -> dict:
    return {"code": code, "message": message, "details": details}


async def app_exception_handler(request: Request, exc: AppException):
    headers = {}
    if exc.status_code == 429 and exc.details and "retry_after_seconds" in exc.details:
        headers["Retry-After"] = str(exc.details["retry_after_seconds"])
    return JSONResponse(
        status_code=exc.status_code,
        content=_payload(exc.code, exc.message, exc.details),
        headers=headers,
    )


async def validation_exception_handler(request: Request, exc: RequestValidationError):
    fields = []
    for err in exc.errors():
        loc = err["loc"]
        path_parts = [str(p) for p in loc if p != "body"]
        fields.append({"field": ".".join(path_parts), "message": err["msg"]})
    return JSONResponse(
        status_code=422,
        content=_payload("VALIDATION_ERROR", "Invalid input", {"fields": fields}),
    )


async def integrity_exception_handler(request: Request, exc: IntegrityError):
    """Last line of defence: a DB constraint violation is a client conflict, not a crash."""
    log.warning("integrity error on %s %s: %s", request.method, request.url.path, exc.orig)
    return JSONResponse(status_code=409, content=_payload(
        "CONFLICT", "The request conflicts with existing data", None))


async def unhandled_exception_handler(request: Request, exc: Exception):
    log.exception("unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content=_payload("INTERNAL_ERROR", "Server error", None))
