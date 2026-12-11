"""FastAPI application: routers, error handling, health checks."""

import logging
import time

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError

from app import cache, db
from app.config import get_settings
from app.errors import DomainError
from app.routers import admin, auth, bookings, rooms

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("campus-booking")

app = FastAPI(
    title="Campus Room Booking API",
    version="1.0.0",
    description=(
        "Book university rooms without double bookings. Runs as several API replicas behind nginx, "
        "with PostgreSQL as the single source of truth and Redis as a cache.\n\n"
        "Demo accounts (seeded): `admin@campus.example.com` / `Admin#2026`, `aigerim@campus.example.com` / `Student#2026`."
    ),
)
API = "/api/v1"
for module in (auth, rooms, bookings, admin):
    app.include_router(module.router, prefix=API)


def error(status: int, code: str, message: str, details: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": code, "message": message, "details": details or {}}, status_code=status)


@app.exception_handler(DomainError)
def domain_error(_: Request, e: DomainError):
    return error(e.status_code, e.code, e.message, e.details)


@app.exception_handler(RequestValidationError)
def validation_error(_: Request, e: RequestValidationError):
    problems = [{"field": ".".join(str(p) for p in err["loc"][1:]), "problem": err["msg"]} for err in e.errors()]
    return error(422, "validation_error", "request is invalid", {"problems": problems})


@app.exception_handler(IntegrityError)
def integrity_error(_: Request, e: IntegrityError):
    if "ex_bookings_no_overlap" in str(e.orig):  # the database caught an overlap (second layer)
        return error(409, "slot_taken", "this room is already booked for part of that time")
    log.warning("integrity error: %s", e.orig)
    return error(409, "conflict", "the request conflicts with existing data")


@app.exception_handler(OperationalError)
def database_down(_: Request, e: OperationalError):
    # CP choice: without the primary database we refuse the request instead of guessing.
    log.error("database unavailable: %s", e.orig)
    return error(503, "database_unavailable", "database is unavailable, please retry later")


@app.middleware("http")
async def instance_header(request: Request, call_next):
    started = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Instance"] = get_settings().instance_id  # shows which replica answered
    response.headers["X-Response-Time-ms"] = f"{(time.perf_counter() - started) * 1000:.1f}"
    return response


@app.get("/health/live", tags=["health"], summary="Process is up")
def live():
    return {"status": "ok", "instance": get_settings().instance_id}


@app.get("/health/ready", tags=["health"], summary="Dependencies reachable (database required, Redis optional)")
def ready():
    try:
        with db.SessionLocal() as s:
            s.execute(text("SELECT 1"))
        database = "ok"
    except OperationalError:
        database = "down"
    body = {"database": database, "redis": "ok" if cache.healthy() else "down (cache bypassed)",
            "instance": get_settings().instance_id}
    return JSONResponse(body, status_code=200 if database == "ok" else 503)
