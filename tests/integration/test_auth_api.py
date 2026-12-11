from datetime import datetime, timedelta, timezone

from tests.integration.conftest import login

REG = {"email": "Nurlan@Campus.Example.com", "password": "Passw0rd!", "full_name": "Nurlan B."}


def test_register_creates_student_and_lowercases_email(client):
    r = client.post("/api/v1/auth/register", json=REG)
    assert r.status_code == 201
    assert r.json()["role"] == "student" and r.json()["email"] == "nurlan@campus.example.com"
    me = client.get("/api/v1/users/me", headers=login(client, "nurlan@campus.example.com", "Passw0rd!"))
    assert me.json()["full_name"] == "Nurlan B."


def test_duplicate_email_conflict(client):
    client.post("/api/v1/auth/register", json=REG)
    r = client.post("/api/v1/auth/register", json={**REG, "email": "nurlan@campus.example.com"})
    assert r.status_code == 409 and r.json()["error"] == "conflict"


def test_cannot_self_register_as_admin(client):
    r = client.post("/api/v1/auth/register", json={**REG, "role": "admin"})
    assert r.status_code == 422  # unknown field rejected


def test_validation_errors_are_readable(client):
    r = client.post("/api/v1/auth/register", json={"email": "not-an-email", "password": "short", "full_name": "A"})
    assert r.status_code == 422
    fields = {p["field"] for p in r.json()["details"]["problems"]}
    assert {"email", "password", "full_name"} <= fields


def test_wrong_password_and_unknown_email_look_the_same(client):
    a = client.post("/api/v1/auth/login", json={"email": "aigerim@campus.example.com", "password": "wrong"})
    b = client.post("/api/v1/auth/login", json={"email": "nobody@campus.example.com", "password": "wrong"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_login_rate_limit_counts_only_failures(client):
    for _ in range(10):  # successful logins are never limited
        login(client, "aigerim@campus.example.com")
    for _ in range(5):
        client.post("/api/v1/auth/login", json={"email": "aigerim@campus.example.com", "password": "bad"})
    r = client.post("/api/v1/auth/login", json={"email": "aigerim@campus.example.com", "password": "Student#2026"})
    assert r.status_code == 429  # after 5 failures even the right password must wait a minute


def test_protected_endpoints_need_a_valid_token(client):
    assert client.get("/api/v1/rooms").status_code == 401
    assert client.get("/api/v1/rooms", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_expired_token_rejected(client):
    import uuid

    from app.security import create_access_token
    token, _ = create_access_token(uuid.uuid4(), "student", now=datetime.now(timezone.utc) - timedelta(days=2))
    r = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401 and "expired" in r.json()["message"]


def test_token_of_deleted_user_rejected(client):
    import uuid

    from app.security import create_access_token
    token, _ = create_access_token(uuid.uuid4(), "student")
    assert client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
