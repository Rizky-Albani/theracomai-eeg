from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.config import settings
from app.models import (
    EEGBaselineProfile,
    EEGBaselineRequest,
    EEGProcessingResponse,
    EEGSessionRequest,
    EEGSessionSummary,
    EEGTurnRequest,
    ErrorDetail,
    ErrorResponse,
    HealthResponse,
)
from app.preprocessing import EEGProcessingError
from app.repositories import InMemoryRepository
from app.services import EEGService, ServiceError

logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger(__name__)

repository = InMemoryRepository()
service = EEGService(repository, settings)

app = FastAPI(
    title=settings.service_name,
    version="0.1.0",
    description=(
        "Converts turn-level EEG into compact, baseline-normalized heuristic "
        "features for the main TheraComAI backend. It performs no multimodal "
        "fusion or final scoring, and outputs are not medical diagnoses."
    ),
    docs_url=None,
    redoc_url=None,
)


def _error(
    status_code: int, code: str, message: str, details: object | None = None
) -> JSONResponse:
    payload = ErrorResponse(
        error=ErrorDetail(code=code, message=message, details=details)
    )
    return JSONResponse(status_code=status_code, content=payload.model_dump(mode="json"))


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    logger.warning("Request validation rejected: %s", exc)
    details = [
        {"location": error["loc"], "message": error["msg"], "type": error["type"]}
        for error in exc.errors()
    ]
    return _error(422, "validation_error", "Request validation failed", details)


@app.exception_handler(EEGProcessingError)
async def processing_error_handler(
    _request: Request, exc: EEGProcessingError
) -> JSONResponse:
    logger.warning("EEG preprocessing rejected: %s", exc)
    return _error(422, exc.code, str(exc))


@app.exception_handler(ServiceError)
async def service_error_handler(
    _request: Request, exc: ServiceError
) -> JSONResponse:
    return _error(exc.status_code, exc.code, str(exc))


@app.exception_handler(HTTPException)
async def http_error_handler(
    _request: Request, exc: HTTPException
) -> JSONResponse:
    return _error(exc.status_code, "http_error", str(exc.detail))


@app.exception_handler(Exception)
async def unexpected_error_handler(
    _request: Request, exc: Exception
) -> JSONResponse:
    logger.exception("Unhandled request failure", exc_info=exc)
    return _error(500, "internal_error", "An unexpected error occurred")


@app.get(
    "/health",
    response_model=HealthResponse,
    summary="Check service health",
)
def health() -> HealthResponse:
    return HealthResponse(service=settings.service_name)


@app.post(
    "/baseline",
    response_model=EEGBaselineProfile,
    status_code=201,
    summary="Create a new versioned EEG baseline",
    responses={422: {"model": ErrorResponse}},
)
def create_baseline(request: EEGBaselineRequest) -> EEGBaselineProfile:
    logger.info("Creating EEG baseline for user=%s", request.user_id)
    return service.create_baseline(request)


@app.get(
    "/baseline/{user_id}",
    response_model=EEGBaselineProfile,
    summary="Fetch the latest or a specific EEG baseline",
    responses={404: {"model": ErrorResponse}},
)
def get_baseline(
    user_id: str,
    version: int | None = Query(default=None, ge=1),
) -> EEGBaselineProfile:
    baseline = repository.get_baseline(user_id, version)
    if baseline is None:
        raise ServiceError(
            404,
            "baseline_not_found",
            f"Baseline not found for user '{user_id}'"
            + (f" at version {version}" if version else ""),
        )
    return baseline


@app.post(
    "/turn/process",
    response_model=EEGProcessingResponse,
    summary="Preprocess and compare a turn against its user's baseline",
    responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def process_turn(request: EEGTurnRequest) -> EEGProcessingResponse:
    logger.info(
        "Processing EEG user=%s session=%s turn=%s",
        request.user_id,
        request.session_id,
        request.turn_id,
    )
    return service.process_turn(request)


@app.post(
    "/session/aggregate",
    response_model=EEGSessionSummary,
    summary="Aggregate processed EEG turns into a session summary",
    responses={404: {"model": ErrorResponse}},
)
def aggregate_session(request: EEGSessionRequest) -> EEGSessionSummary:
    return service.aggregate_session(request)


@app.get(
    "/turn/{turn_id}",
    response_model=EEGProcessingResponse,
    summary="Fetch a processed turn",
    responses={404: {"model": ErrorResponse}},
)
def get_turn(turn_id: str) -> EEGProcessingResponse:
    result = repository.get_turn(turn_id)
    if result is None:
        raise ServiceError(404, "turn_not_found", f"Turn '{turn_id}' was not found")
    return result


@app.get(
    "/session/{session_id}",
    response_model=EEGSessionSummary,
    summary="Fetch an aggregated session",
    responses={404: {"model": ErrorResponse}},
)
def get_session(session_id: str) -> EEGSessionSummary:
    result = repository.get_session(session_id)
    if result is None:
        raise ServiceError(
            404, "session_not_found", f"Session '{session_id}' was not found"
        )
    return result
