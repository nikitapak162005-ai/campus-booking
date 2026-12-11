"""Unit tests for the booking rules: pure functions, no database."""

from datetime import datetime, timedelta

import pytest

from app.config import Settings
from app.errors import DomainError, Forbidden
from app.rules import CAMPUS_TZ, overlaps, validate_attendees, validate_booking_time, validate_cancel

S = Settings()
NOW = datetime(2026, 12, 14, 9, 0, tzinfo=CAMPUS_TZ)  # Monday 09:00 campus time


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=CAMPUS_TZ)


def test_valid_booking_passes():
    validate_booking_time(at(15, 10), at(15, 11, 30), NOW, S)


def test_booking_may_end_exactly_at_closing_time():
    validate_booking_time(at(15, 20), at(15, 22), NOW, S)


@pytest.mark.parametrize("start,end,message", [
    (at(15, 11), at(15, 10), "after starts_at"),
    (at(14, 8), at(14, 9), "past"),
    (at(15, 10), at(15, 13, 15), "at most 180 minutes"),
    (at(15, 7, 45), at(15, 8, 45), "open 08:00-22:00"),
    (at(15, 21), at(15, 22, 15), "open 08:00-22:00"),
    (at(15, 10, 10), at(15, 11), "15-minute grid"),
    (NOW + timedelta(days=31), NOW + timedelta(days=31, hours=1), "days ahead"),
])
def test_invalid_times_are_rejected(start, end, message):
    with pytest.raises(DomainError, match=message):
        validate_booking_time(start, end, NOW, S)


def test_naive_datetime_is_rejected():
    with pytest.raises(DomainError, match="time zone"):
        validate_booking_time(datetime(2026, 12, 15, 10), datetime(2026, 12, 15, 11), NOW, S)


def test_utc_input_is_checked_in_campus_time():
    # 05:00 UTC is 10:00 on campus -> allowed; 02:00 UTC is 07:00 on campus -> before opening
    start = datetime.fromisoformat("2026-12-15T05:00:00+00:00")
    validate_booking_time(start, start + timedelta(hours=1), NOW, S)
    early = datetime.fromisoformat("2026-12-15T02:00:00+00:00")
    with pytest.raises(DomainError, match="open 08:00"):
        validate_booking_time(early, early + timedelta(hours=1), NOW, S)


def test_capacity_rule():
    validate_attendees(30, 30)
    with pytest.raises(DomainError, match="capacity is 30"):
        validate_attendees(31, 30)


@pytest.mark.parametrize("a,b,expected", [
    ((10, 11), (10, 11), True),    # same slot
    ((10, 12), (11, 13), True),    # partial overlap
    ((10, 13), (11, 12), True),    # contains
    ((10, 11), (11, 12), False),   # back to back: [10,11) and [11,12) do not overlap
    ((10, 11), (12, 13), False),   # apart
])
def test_overlap_uses_half_open_intervals(a, b, expected):
    assert overlaps(at(15, a[0]), at(15, a[1]), at(15, b[0]), at(15, b[1])) is expected


def test_owner_can_cancel_with_enough_notice():
    validate_cancel(at(14, 11), NOW, is_owner=True, is_admin=False, notice_minutes=60)


def test_owner_cannot_cancel_too_late():
    with pytest.raises(DomainError, match="60 minutes"):
        validate_cancel(at(14, 9, 30), NOW, is_owner=True, is_admin=False, notice_minutes=60)


def test_admin_can_cancel_late_but_not_after_start():
    validate_cancel(at(14, 9, 30), NOW, is_owner=False, is_admin=True, notice_minutes=60)
    with pytest.raises(DomainError, match="already started"):
        validate_cancel(at(14, 8, 30), NOW, is_owner=False, is_admin=True, notice_minutes=60)


def test_stranger_cannot_cancel():
    with pytest.raises(Forbidden):
        validate_cancel(at(15, 10), NOW, is_owner=False, is_admin=False, notice_minutes=60)
