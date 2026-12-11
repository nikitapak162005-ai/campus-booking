from fastapi import Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel


class ErrorOut(BaseModel):
    error: str
    message: str
    details: dict = {}


IdempotencyKeyHeader = Header(
    default=None, alias="Idempotency-Key",
    description="Required. A unique client-generated key (8-80 chars, e.g. a UUID). Sending the same request "
                "again with the same key returns the first result instead of creating a second booking.")

ERRORS = {
    400: {"model": ErrorOut, "description": "Business rule violated"},
    401: {"model": ErrorOut, "description": "Missing or invalid token"},
    403: {"model": ErrorOut, "description": "Not allowed for this role"},
    404: {"model": ErrorOut, "description": "Not found"},
    409: {"model": ErrorOut, "description": "Conflict, e.g. the time slot is already booked"},
    422: {"model": ErrorOut, "description": "Invalid input, or idempotency key reused with a different body"},
    503: {"model": ErrorOut, "description": "Database unavailable - bookings are refused rather than risked (CP)"},
}


def idempotent_response(status: int, body: dict, replayed: bool) -> JSONResponse:
    return JSONResponse(body, status_code=status, headers={"Idempotent-Replayed": "true" if replayed else "false"})
