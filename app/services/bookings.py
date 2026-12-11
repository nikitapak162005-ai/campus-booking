"""Module 3 - bookings: the core of the system.

Race condition we must prevent: two students press "Book" for the same room and time at
the same moment. Both check "is the slot free?", both see "yes", both insert -> double booking.

Protection, in two layers:
1. Row locks. Inside the transaction we lock the student's row and then the room's row with
   SELECT ... FOR NO KEY UPDATE (always in this order: user, then room - a fixed order means two
   transactions can never wait for each other in a circle, so no deadlocks). The second
   request for the same room waits until the first one commits, then sees the new booking
   and gets 409 slot_taken. The user lock also makes the "max 3 upcoming bookings" rule safe.
2. Database constraint. The EXCLUDE constraint ex_bookings_no_overlap rejects overlapping
   ACTIVE bookings of one room even if the application code had a bug.
"""

import uuid
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.errors import DomainError, NotFound, SlotTaken
from app.models import Booking, Room, User
from app.rules import CAMPUS_TZ, validate_attendees, validate_booking_time, validate_cancel
from app.schemas import BookingCreateIn, BookingOut
from app.services.audit import audit


def booking_out(b: Booking) -> BookingOut:
    return BookingOut(id=b.id, room_id=b.room_id, room=f"{b.room.building.name} {b.room.name}", user_id=b.user_id,
                      title=b.title, attendees=b.attendees, starts_at=b.starts_at, ends_at=b.ends_at,
                      status=b.status, created_at=b.created_at, cancelled_at=b.cancelled_at)


def create(db: Session, user: User, data: BookingCreateIn, now: datetime | None = None) -> BookingOut:
    """Runs inside the caller's transaction (see idempotency.run_once)."""
    s = get_settings()
    now = now or datetime.now(timezone.utc)
    validate_booking_time(data.starts_at, data.ends_at, now, s)

    # Layer 1: lock the student, then the room.
    # FOR NO KEY UPDATE (key_share=True), not plain FOR UPDATE: inserting the idempotency key and
    # the booking takes FOR KEY SHARE locks on users/rooms through the foreign keys. FOR UPDATE
    # conflicts with those, so two requests of the same student deadlocked (found by
    # test_parallel_requests_cannot_bypass_the_three_booking_limit). FOR NO KEY UPDATE still
    # serialises bookings of one student / one room, but does not conflict with FK locks.
    db.execute(select(User.id).where(User.id == user.id).with_for_update(key_share=True))
    room = db.scalar(select(Room).where(Room.id == data.room_id).with_for_update(key_share=True))
    if room is None or not room.is_active:
        raise NotFound("room not found or out of service")
    validate_attendees(data.attendees, room.capacity)

    upcoming = db.scalar(select(func.count(Booking.id)).where(
        Booking.user_id == user.id, Booking.status == "ACTIVE", Booking.ends_at > now))
    if user.role != "admin" and upcoming >= s.max_active_bookings:
        raise DomainError(f"you already have {upcoming} upcoming bookings (maximum {s.max_active_bookings})")

    clash = db.scalar(select(Booking).where(
        Booking.room_id == room.id, Booking.status == "ACTIVE",
        Booking.starts_at < data.ends_at, Booking.ends_at > data.starts_at).limit(1))
    if clash is not None:
        raise SlotTaken("this room is already booked for part of that time",
                        busy_from=clash.starts_at.isoformat(), busy_to=clash.ends_at.isoformat())

    booking = Booking(room_id=room.id, user_id=user.id, title=data.title, attendees=data.attendees,
                      starts_at=data.starts_at, ends_at=data.ends_at)
    db.add(booking)
    db.flush()  # Layer 2: the EXCLUDE constraint is checked here
    db.refresh(booking)
    audit(db, user.id, "booking.create", booking.id, room=room.id)
    return booking_out(booking)


def _load(db: Session, booking_id: uuid.UUID, lock: bool = False) -> Booking:
    q = select(Booking).where(Booking.id == booking_id).options(selectinload(Booking.room).selectinload(Room.building))
    booking = db.scalar(q.with_for_update(of=Booking) if lock else q)
    if booking is None:
        raise NotFound("booking not found")
    return booking


def get(db: Session, user: User, booking_id: uuid.UUID) -> BookingOut:
    with db.begin():
        booking = _load(db, booking_id)
        if booking.user_id != user.id and user.role != "admin":
            raise NotFound("booking not found")  # do not reveal other people's bookings
        return booking_out(booking)


def cancel(db: Session, user: User, booking_id: uuid.UUID, now: datetime | None = None) -> BookingOut:
    """Idempotent by state: cancelling an already cancelled booking just returns it."""
    now = now or datetime.now(timezone.utc)
    with db.begin():
        booking = _load(db, booking_id, lock=True)
        is_owner, is_admin = booking.user_id == user.id, user.role == "admin"
        if not (is_owner or is_admin):
            raise NotFound("booking not found")
        if booking.status == "CANCELLED":
            return booking_out(booking)
        validate_cancel(booking.starts_at, now, is_owner, is_admin, get_settings().cancel_notice_minutes)
        booking.status, booking.cancelled_at = "CANCELLED", now
        audit(db, user.id, "booking.cancel", booking.id, by_admin=is_admin and not is_owner)
        db.flush()
        return booking_out(booking)


def list_for(db: Session, user_id: uuid.UUID | None, *, when: str, status: str | None, room_id: int | None,
             day: date | None, limit: int, offset: int, now: datetime | None = None) -> list[BookingOut]:
    """user_id=None lists everyone's bookings (admin)."""
    now = now or datetime.now(timezone.utc)
    q = select(Booking).options(selectinload(Booking.room).selectinload(Room.building))
    if user_id is not None:
        q = q.where(Booking.user_id == user_id)
    if when == "upcoming":
        q = q.where(Booking.ends_at > now)
    elif when == "past":
        q = q.where(Booking.ends_at <= now)
    if status:
        q = q.where(Booking.status == status)
    if room_id:
        q = q.where(Booking.room_id == room_id)
    if day:
        start = datetime.combine(day, time.min, tzinfo=CAMPUS_TZ)
        q = q.where(Booking.starts_at >= start, Booking.starts_at < start + timedelta(days=1))
    order = Booking.starts_at.desc() if when == "past" else Booking.starts_at
    with db.begin():
        return [booking_out(b) for b in db.scalars(q.order_by(order).limit(limit).offset(offset))]
