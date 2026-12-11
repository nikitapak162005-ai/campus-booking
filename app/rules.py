"""Booking business rules as pure functions (no database), so they are easy to unit-test.

Times are stored in UTC; opening hours are checked in campus local time (Kazakhstan, UTC+5).
"""

from datetime import datetime, timedelta, timezone

from app.config import Settings
from app.errors import DomainError, Forbidden

CAMPUS_TZ = timezone(timedelta(hours=5))
SLOT_MINUTES = 15


def validate_booking_time(starts_at: datetime, ends_at: datetime, now: datetime, s: Settings) -> None:
    """Raise DomainError if the requested time slot breaks a rule."""
    if starts_at.tzinfo is None or ends_at.tzinfo is None:
        raise DomainError("times must include a time zone, e.g. 2026-12-15T10:00:00+05:00")
    if ends_at <= starts_at:
        raise DomainError("ends_at must be after starts_at")
    if starts_at < now:
        raise DomainError("cannot book in the past")
    if starts_at > now + timedelta(days=s.max_days_ahead):
        raise DomainError(f"cannot book more than {s.max_days_ahead} days ahead")

    for t in (starts_at, ends_at):
        if t.second or t.microsecond or t.minute % SLOT_MINUTES:
            raise DomainError(f"times must be on a {SLOT_MINUTES}-minute grid (e.g. 10:00, 10:15)")

    minutes = (ends_at - starts_at).total_seconds() / 60
    if minutes > s.max_booking_minutes:
        raise DomainError(f"a booking can last at most {s.max_booking_minutes} minutes")

    start_local, end_local = starts_at.astimezone(CAMPUS_TZ), ends_at.astimezone(CAMPUS_TZ)
    closing = start_local.replace(hour=s.closing_hour, minute=0)
    if start_local.hour < s.opening_hour or end_local > closing:
        raise DomainError(f"rooms are open {s.opening_hour:02d}:00-{s.closing_hour:02d}:00 campus time")


def validate_attendees(attendees: int, capacity: int) -> None:
    if attendees > capacity:
        raise DomainError(f"room capacity is {capacity}, requested {attendees}")


def validate_cancel(starts_at: datetime, now: datetime, is_owner: bool, is_admin: bool, notice_minutes: int) -> None:
    """Students may cancel their own booking until 1 hour before it starts; admins may cancel any time
    before the start. (Cancelling an already cancelled booking is handled by the caller as a no-op.)"""
    if not (is_owner or is_admin):
        raise Forbidden("you can only cancel your own bookings")
    if starts_at <= now:
        raise DomainError("booking has already started")
    if not is_admin and starts_at - now < timedelta(minutes=notice_minutes):
        raise DomainError(f"bookings can be cancelled at most {notice_minutes} minutes before the start")


def overlaps(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> bool:
    """Half-open intervals [start, end): 10:00-11:00 and 11:00-12:00 do NOT overlap."""
    return a_start < b_end and b_start < a_end
