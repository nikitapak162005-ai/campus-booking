from datetime import datetime, timedelta, timezone

from app import db
from app.models import Booking, User
from app.services import bookings
from tests.integration.conftest import book, booking_body, key, room_by_name


def test_create_booking(client, student, room_id):
    r = book(client, student, booking_body(room_id, attendees=12))
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "ACTIVE" and body["room"] == "Main Building 101" and body["attendees"] == 12
    assert r.headers["Idempotent-Replayed"] == "false"


def test_overlapping_booking_is_rejected(client, student, other_student, room_id):
    assert book(client, student, booking_body(room_id, hour=10, minutes=90)).status_code == 201
    r = book(client, other_student, booking_body(room_id, hour=11, minutes=60))  # 11:00-12:00 hits 10:00-11:30
    assert r.status_code == 409 and r.json()["error"] == "slot_taken"
    assert "busy_from" in r.json()["details"]


def test_back_to_back_bookings_are_allowed(client, student, other_student, room_id):
    assert book(client, student, booking_body(room_id, hour=10, minutes=60)).status_code == 201
    assert book(client, other_student, booking_body(room_id, hour=11, minutes=60)).status_code == 201


def test_same_time_in_another_room_is_fine(client, student, other_student, room_id):
    assert book(client, student, booking_body(room_id)).status_code == 201
    assert book(client, other_student, booking_body(room_by_name("102"))).status_code == 201


def test_capacity_and_time_rules_return_400(client, student, room_id):
    assert book(client, student, booking_body(room_id, attendees=31)).status_code == 400
    assert book(client, student, booking_body(room_id, hour=21, minutes=90)).status_code == 400  # past closing
    assert book(client, student, booking_body(room_id, minutes=240)).status_code == 400  # > 3 hours
    assert book(client, student, booking_body(room_id, minute=10)).status_code == 400   # off the grid
    assert book(client, student, booking_body(room_id, days=-1)).status_code == 400     # in the past


def test_at_most_three_upcoming_bookings(client, student):
    for i, name in enumerate(["101", "102", "B201"]):
        assert book(client, student, booking_body(room_by_name(name), hour=10 + i)).status_code == 201
    r = book(client, student, booking_body(room_by_name("B202"), hour=14))
    assert r.status_code == 400 and "maximum 3" in r.json()["message"]


def test_idempotency_key_is_required(client, student, room_id):
    r = client.post("/api/v1/bookings", json=booking_body(room_id), headers=student)
    assert r.status_code == 400 and "Idempotency-Key" in r.json()["message"]


def test_retry_with_same_key_returns_first_result(client, student, room_id):
    idem = key()
    first = book(client, student, booking_body(room_id), idem)
    retry = book(client, student, booking_body(room_id), idem)
    assert first.status_code == retry.status_code == 201
    assert retry.json()["id"] == first.json()["id"]
    assert retry.headers["Idempotent-Replayed"] == "true"
    with db.SessionLocal() as s:
        assert s.query(Booking).count() == 1


def test_same_key_with_different_body_is_rejected(client, student, room_id):
    idem = key()
    book(client, student, booking_body(room_id, hour=10), idem)
    r = book(client, student, booking_body(room_id, hour=15), idem)
    assert r.status_code == 422 and r.json()["error"] == "idempotency_key_reused"


def test_failed_request_does_not_burn_the_key(client, student, other_student, room_id):
    book(client, other_student, booking_body(room_id, hour=10))
    idem = key()
    assert book(client, student, booking_body(room_id, hour=10), idem).status_code == 409
    # the other booking is cancelled, the same key can now succeed
    other = client.get("/api/v1/bookings", headers=other_student).json()[0]
    client.post(f"/api/v1/bookings/{other['id']}/cancel", headers=other_student)
    assert book(client, student, booking_body(room_id, hour=10), idem).status_code == 201


def test_my_bookings_and_privacy(client, student, other_student, room_id):
    mine = book(client, student, booking_body(room_id)).json()
    book(client, other_student, booking_body(room_by_name("102"))).json()
    listed = client.get("/api/v1/bookings", headers=student).json()
    assert [b["id"] for b in listed] == [mine["id"]]
    assert client.get(f"/api/v1/bookings/{mine['id']}", headers=other_student).status_code == 404
    assert client.get("/api/v1/bookings", params={"when": "past"}, headers=student).json() == []


def test_cancel_own_booking_is_idempotent(client, student, room_id):
    b = book(client, student, booking_body(room_id)).json()
    first = client.post(f"/api/v1/bookings/{b['id']}/cancel", headers=student)
    second = client.post(f"/api/v1/bookings/{b['id']}/cancel", headers=student)
    assert first.status_code == second.status_code == 200
    assert first.json()["status"] == second.json()["status"] == "CANCELLED"
    assert first.json()["cancelled_at"] == second.json()["cancelled_at"]
    # the slot is free again
    assert book(client, student, booking_body(room_id)).status_code == 201


def test_cannot_cancel_someone_elses_booking(client, student, other_student, room_id):
    b = book(client, student, booking_body(room_id)).json()
    assert client.post(f"/api/v1/bookings/{b['id']}/cancel", headers=other_student).status_code == 404


def test_late_cancel_rules(client, student, admin, room_id):
    b = book(client, student, booking_body(room_id, hour=10)).json()
    starts = datetime.fromisoformat(b["starts_at"])
    almost_start = starts - timedelta(minutes=30)
    with db.SessionLocal() as s:
        user = s.query(User).filter_by(email="aigerim@campus.example.com").one()
        admin_user = s.query(User).filter_by(email="admin@campus.example.com").one()
        s.expunge_all()
    import pytest

    from app.errors import DomainError
    with db.SessionLocal() as s, pytest.raises(DomainError, match="60 minutes"):
        bookings.cancel(s, user, b["id"], now=almost_start)
    with db.SessionLocal() as s:
        assert bookings.cancel(s, admin_user, b["id"], now=almost_start).status == "CANCELLED"


def test_admin_lists_all_bookings_with_filters(client, admin, student, other_student, room_id):
    book(client, student, booking_body(room_id))
    book(client, other_student, booking_body(room_by_name("102")))
    everything = client.get("/api/v1/admin/bookings", headers=admin).json()
    only_101 = client.get("/api/v1/admin/bookings", params={"room_id": room_id}, headers=admin).json()
    assert len(everything) == 2 and len(only_101) == 1
    day = (datetime.now(timezone.utc) + timedelta(days=1)).astimezone().date().isoformat()
    assert client.get("/api/v1/admin/bookings", params={"date": day}, headers=admin).status_code == 200
    assert client.get("/api/v1/admin/bookings", headers=student).status_code == 403
