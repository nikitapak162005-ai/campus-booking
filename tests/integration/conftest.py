import os
from datetime import datetime, timedelta

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url

from app import cache, db
from app.main import app
from app.models import Room
from app.rules import CAMPUS_TZ
from app.seed import STUDENT_PASSWORD, seed
from tests.conftest import TEST_DATABASE_URL

ADMIN_URL = os.environ.get("TEST_ADMIN_DATABASE_URL", "postgresql+psycopg://booking:booking@localhost:5432/booking")
TABLES = "bookings, idempotency_keys, audit_log, room_equipment, rooms, equipment, buildings, users"


@pytest.fixture(scope="session", autouse=True)
def test_database():
    """Create an empty booking_test database and build it with the real Alembic migrations."""
    name = make_url(TEST_DATABASE_URL).database
    server = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    with server.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    server.dispose()
    cfg = Config("alembic.ini")
    cfg.attributes["database_url"] = TEST_DATABASE_URL
    command.upgrade(cfg, "head")
    db.init_engine(TEST_DATABASE_URL)
    yield
    db.engine.dispose()


@pytest.fixture(autouse=True)
def clean_state(test_database):
    """Every test starts from the same seeded data and an empty cache."""
    with db.engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))
    cache.client().flushdb()
    seed()


@pytest.fixture
def client():
    return TestClient(app)


def login(client, email, password=STUDENT_PASSWORD) -> dict:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def student(client):
    return login(client, "aigerim@campus.example.com")


@pytest.fixture
def other_student(client):
    return login(client, "daniyar@campus.example.com")


@pytest.fixture
def admin(client):
    return login(client, "admin@campus.example.com", "Admin#2026")


@pytest.fixture
def room_id():
    """Main Building 101: capacity 30, projector + whiteboard."""
    with db.SessionLocal() as s:
        return s.scalar(select(Room.id).where(Room.name == "101"))


def room_by_name(name: str) -> int:
    with db.SessionLocal() as s:
        return s.scalar(select(Room.id).where(Room.name == name))


def slot(days: int = 1, hour: int = 10, minute: int = 0, minutes: int = 60) -> tuple[str, str]:
    start = (datetime.now(CAMPUS_TZ) + timedelta(days=days)).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return start.isoformat(), (start + timedelta(minutes=minutes)).isoformat()


def booking_body(room_id: int, days=1, hour=10, minute=0, minutes=60, attendees=5, title="Study group") -> dict:
    start, end = slot(days, hour, minute, minutes)
    return {"room_id": room_id, "title": title, "attendees": attendees, "starts_at": start, "ends_at": end}


_counter = iter(range(10**9))


def key() -> dict:
    return {"Idempotency-Key": f"test-key-{next(_counter):08d}"}


def book(client, headers, body, idem=None):
    return client.post("/api/v1/bookings", json=body, headers={**headers, **(idem or key())})
