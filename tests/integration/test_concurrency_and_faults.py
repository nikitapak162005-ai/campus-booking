"""Concurrency and failure-injection tests against the real PostgreSQL and Redis.

Each thread uses its own database session, exactly like separate API replicas would,
so these tests exercise the real row locks and constraints.
"""

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app import cache, db
from app.errors import DomainError
from app.idempotency import run_once
from app.models import Booking, User
from app.schemas import BookingCreateIn
from app.security import hash_password
from app.services import bookings
from tests.integration.conftest import book, booking_body, room_by_name


def make_students(n: int) -> list[User]:
    with db.SessionLocal() as s, s.begin():
        users = [User(email=f"load{i}@campus.example.com", password_hash=hash_password("x1x1x1x1"),
                      full_name=f"Load {i}") for i in range(n)]
        s.add_all(users)
    return users


def attempt(user: User, body: dict, idem_key: str) -> str:
    """One booking request, as an API replica would run it. Returns the outcome."""
    data = BookingCreateIn(**body)
    with db.SessionLocal() as s:
        try:
            status, out, replayed = run_once(s, user.id, idem_key, data.model_dump(mode="json"),
                                             lambda tx: (201, bookings.create(tx, user, data).model_dump(mode="json")))
            return f"replayed:{out['id']}" if replayed else f"created:{out['id']}"
        except DomainError as e:
            return e.code
        except IntegrityError:
            return "integrity"


def run_parallel(jobs):
    start = threading.Barrier(len(jobs))

    def go(job):
        start.wait()  # release all threads at the same moment
        return job()

    with ThreadPoolExecutor(len(jobs)) as pool:
        return list(pool.map(go, jobs))


def booking_count() -> int:
    with db.SessionLocal() as s:
        return s.scalar(select(func.count(Booking.id)).where(Booking.status == "ACTIVE"))


def test_twenty_students_race_for_one_slot(room_id):
    students = make_students(20)
    body = booking_body(room_id, hour=12)
    results = run_parallel([lambda u=u: attempt(u, body, f"race-{u.id}") for u in students])
    assert sum(r.startswith("created") for r in results) == 1
    assert results.count("slot_taken") == 19
    assert booking_count() == 1


def test_ten_retries_with_the_same_key_create_one_booking(room_id):
    [student] = make_students(1)
    body = booking_body(room_id, hour=13)
    results = run_parallel([lambda: attempt(student, body, "same-key-0001")] * 10)
    ids = {r.split(":")[1] for r in results}
    assert len(ids) == 1, results  # everyone got the SAME booking back
    assert sum(r.startswith("created") for r in results) == 1
    assert booking_count() == 1


def test_parallel_requests_cannot_bypass_the_three_booking_limit():
    [student] = make_students(1)
    rooms = ["101", "102", "Aula", "B201", "B202", "Meeting Room"]
    jobs = [lambda n=n: attempt(student, booking_body(room_by_name(n), hour=15, attendees=4), f"lim-{n}0000")
            for n in rooms]
    results = run_parallel(jobs)
    assert sum(r.startswith("created") for r in results) == 3, results
    assert booking_count() == 3


def test_database_constraint_blocks_overlap_even_without_app_checks(room_id):
    """Second layer: insert overlapping rows directly with SQL, bypassing all Python code."""
    [student] = make_students(1)
    insert = text("INSERT INTO bookings (id, room_id, user_id, title, attendees, starts_at, ends_at) "
                  "VALUES (:id, :room, :user, 't', 1, :s, :e)")
    params = dict(room=room_id, user=student.id, s="2027-01-10 10:00+05", e="2027-01-10 11:00+05")
    with db.engine.begin() as conn:
        conn.execute(insert, {**params, "id": uuid.uuid4()})
    with pytest.raises(IntegrityError, match="ex_bookings_no_overlap"), db.engine.begin() as conn:
        conn.execute(insert, {**params, "id": uuid.uuid4(), "s": "2027-01-10 10:30+05", "e": "2027-01-10 11:30+05"})
    with db.engine.begin() as conn:  # a CANCELLED booking does not block the slot
        conn.execute(text("UPDATE bookings SET status='CANCELLED', cancelled_at=now()"))
        conn.execute(insert, {**params, "id": uuid.uuid4()})


def test_database_down_returns_503(client, student, room_id, monkeypatch):
    """CP behaviour: without the database the API refuses bookings instead of guessing."""
    from sqlalchemy import create_engine
    dead = create_engine("postgresql+psycopg://booking:booking@127.0.0.1:1/none", connect_args={"connect_timeout": 1})
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(dead))
    r = book(client, student, booking_body(room_id))
    assert r.status_code == 503 and r.json()["error"] == "database_unavailable"
    assert client.get("/health/ready").status_code == 503


def test_redis_down_service_keeps_working(client, student, room_id, monkeypatch):
    """Redis is only a cache: if it is gone, rooms come from PostgreSQL and logins still work."""
    import redis
    monkeypatch.setattr(cache, "_client", redis.Redis(host="127.0.0.1", port=1, socket_connect_timeout=0.2))
    r = client.get("/api/v1/rooms", headers=student)
    assert r.status_code == 200 and r.headers["X-Cache"] == "MISS" and len(r.json()) == 6
    ok = client.post("/api/v1/auth/login", json={"email": "daniyar@campus.example.com", "password": "Student#2026"})
    assert ok.status_code == 200
    assert book(client, student, booking_body(room_id)).status_code == 201
    assert "down" in client.get("/health/ready").json()["redis"]
