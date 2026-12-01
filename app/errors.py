"""Domain exceptions, and handlers that render every error in one JSON shape:

{"status": 422, "error": "Unprocessable Entity", "message": "...",
 "details": [{"field": "model_year", "message": "..."}]}
"""

import logging
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.schemas import ErrorDetail, ErrorResponse

logger = logging.getLogger(__name__)


# --- Domain exceptions -------------------------------------------------------


class ServiceError(Exception):
    """Base class for errors that map directly to an HTTP response."""

    status_code = HTTPStatus.INTERNAL_SERVER_ERROR

    def __init__(self, message: str, details: list[ErrorDetail] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or []


class VehicleNotFoundError(ServiceError):
    status_code = HTTPStatus.NOT_FOUND

    def __init__(self, vin: str) -> None:
        super().__init__(f"No vehicle with VIN '{vin}' exists.")


class DuplicateVinError(ServiceError):
    status_code = HTTPStatus.CONFLICT

    def __init__(self, vin: str) -> None:
        super().__init__(
            f"A vehicle with VIN '{vin}' already exists (VINs are case-insensitive).",
            [ErrorDetail(field="vin", message="VIN must be unique.")],
        )


class VinMismatchError(ServiceError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY

    def __init__(self, path_vin: str, body_vin: str) -> None:
        message = (
            f"VIN in body ('{body_vin}') does not match VIN in URL ('{path_vin}'). "
            "A vehicle's VIN cannot be changed."
        )
        super().__init__(
            "The request entity failed validation.", [ErrorDetail(field="vin", message=message)]
        )


# --- Handlers ----------------------------------------------------------------


def error_response(
    status_code: int, message: str, details: list[ErrorDetail] | None = None
) -> JSONResponse:
    body = ErrorResponse(
        status=status_code,
        error=HTTPStatus(status_code).phrase,
        message=message,
        details=details or [],
    )
    return JSONResponse(status_code=status_code, content=body.model_dump())


def _is_unparseable(error: dict[str, Any]) -> bool:
    """True if the error means the body is not a JSON object, so there is no vehicle at all.

    FastAPI reports malformed JSON as type "json_invalid". It reports a missing
    body, or valid JSON that isn't an object (array, string, null, or a
    non-JSON content type), at loc ("body",). Field errors are at ("body", "<field>").
    """
    return error["type"] == "json_invalid" or tuple(error["loc"]) == ("body",)


def _to_detail(error: dict[str, Any]) -> ErrorDetail:
    # The raw "input" is deliberately not echoed back: it may be large,
    # sensitive, or not even JSON-serializable (raw bytes).
    field = None if _is_unparseable(error) else ".".join(str(p) for p in error["loc"][1:])
    message = error["msg"]
    if error["type"] == "json_invalid":
        message = f"{message}: {error['ctx']['error']}"
    # Pydantic prefixes messages raised by our own validators with "Value error, ".
    return ErrorDetail(field=field, message=message.removeprefix("Value error, "))


async def handle_request_validation_error(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Map FastAPI's validation errors to 400 (not a JSON object) or 422 (invalid vehicle)."""
    errors = exc.errors()
    details = [_to_detail(e) for e in errors]
    if any(_is_unparseable(e) for e in errors):
        return error_response(
            HTTPStatus.BAD_REQUEST,
            "The request body could not be parsed as a JSON vehicle object.",
            details,
        )
    return error_response(
        HTTPStatus.UNPROCESSABLE_ENTITY, "The request entity failed validation.", details
    )


async def handle_service_error(request: Request, exc: ServiceError) -> JSONResponse:
    return error_response(exc.status_code, exc.message, exc.details)


async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    # Framework errors (unknown route -> 404, wrong method -> 405) get the same shape.
    response = error_response(exc.status_code, str(exc.detail))
    if exc.headers:
        response.headers.update(exc.headers)
    return response


async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error processing %s %s", request.method, request.url.path)
    return error_response(HTTPStatus.INTERNAL_SERVER_ERROR, "An unexpected error occurred.")


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, handle_request_validation_error)
    app.add_exception_handler(ServiceError, handle_service_error)
    app.add_exception_handler(StarletteHTTPException, handle_http_exception)
    app.add_exception_handler(Exception, handle_unexpected_error)
