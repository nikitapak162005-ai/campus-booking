import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_session
from app.idempotency import run_once
from app.models import User
from app.routers.common import ERRORS, IdempotencyKeyHeader, idempotent_response
from app.schemas import BookingCreateIn, BookingOut
from app.security import get_current_user, require_admin
from app.services import bookings

router = APIRouter(tags=["bookings"], responses=ERRORS)

When = Literal["upcoming", "past", "all"]
Status = Literal["ACTIVE", "CANCELLED"]


@router.post("/bookings", response_model=BookingOut, status_code=201,
             summary="FR5: book a room (idempotent; no double booking)")
def create_booking(body: BookingCreateIn, idempotency_key: str | None = IdempotencyKeyHeader,
                   user: User = Depends(get_current_user), db: Session = Depends(get_session)):
    status, out, replayed = run_once(
        db, user.id, idempotency_key, body.model_dump(mode="json"),
        lambda s: (201, bookings.create(s, user, body).model_dump(mode="json")))
    return idempotent_response(status, out, replayed)


@router.get("/bookings", response_model=list[BookingOut], summary="FR6: my bookings")
def my_bookings(when: When = "upcoming", status: Status | None = None,
                limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                user: User = Depends(get_current_user), db: Session = Depends(get_session)):
    return bookings.list_for(db, user.id, when=when, status=status, room_id=None, day=None, limit=limit, offset=offset)


@router.get("/bookings/{booking_id}", response_model=BookingOut, summary="One booking (owner or admin)")
def get_booking(booking_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_session)):
    return bookings.get(db, user, booking_id)


@router.post("/bookings/{booking_id}/cancel", response_model=BookingOut,
             summary="FR7: cancel a booking (owner >= 1 h before start, or admin)")
def cancel_booking(booking_id: uuid.UUID, user: User = Depends(get_current_user),
                   db: Session = Depends(get_session)):
    return bookings.cancel(db, user, booking_id)


@router.get("/admin/bookings", response_model=list[BookingOut], summary="FR10 (admin): all bookings with filters")
def all_bookings(when: When = "all", status: Status | None = None, room_id: int | None = Query(None, gt=0),
                 day: date | None = Query(None, alias="date"),
                 limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
                 _: User = Depends(require_admin), db: Session = Depends(get_session)):
    return bookings.list_for(db, None, when=when, status=status, room_id=room_id, day=day, limit=limit, offset=offset)
