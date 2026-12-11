"""Unit tests: passwords, JWT, idempotency helpers, input validation."""

from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app.errors import DomainError, Unauthorized
from app.idempotency import check_key, fingerprint
from app.schemas import BookingCreateIn, RegisterIn
from app.security import create_access_token, decode_access_token, hash_password, verify_password


def test_password_hash_and_verify():
    h = hash_password("Secret123")
    assert h != "Secret123" and h.startswith("$2b$")
    assert verify_password("Secret123", h)
    assert not verify_password("secret123", h)


def test_verify_with_broken_hash_is_false_not_crash():
    assert verify_password("x", "not-a-bcrypt-hash") is False


def test_jwt_round_trip():
    import uuid
    uid = uuid.uuid4()
    token, ttl = create_access_token(uid, "admin")
    claims = decode_access_token(token)
    assert claims["sub"] == str(uid) and claims["role"] == "admin" and ttl > 0


def test_expired_jwt_rejected():
    import uuid
    token, _ = create_access_token(uuid.uuid4(), "student", now=datetime.now(timezone.utc) - timedelta(days=1))
    with pytest.raises(Unauthorized, match="expired"):
        decode_access_token(token)


def test_tampered_jwt_rejected():
    import uuid
    token, _ = create_access_token(uuid.uuid4(), "student")
    head, body, sig = token.split(".")
    with pytest.raises(Unauthorized, match="invalid"):
        decode_access_token(f"{head}.{body}.{sig[::-1]}")


def test_fingerprint_ignores_key_order_but_not_values():
    assert fingerprint({"a": 1, "b": 2}) == fingerprint({"b": 2, "a": 1})
    assert fingerprint({"a": 1}) != fingerprint({"a": 2})


@pytest.mark.parametrize("value", ["abc", "", None, "has space 123", "x" * 81])
def test_bad_idempotency_keys(value):
    with pytest.raises(DomainError):
        check_key(value)


def test_good_idempotency_key():
    assert check_key("3f1c-22aa:retry.1") == "3f1c-22aa:retry.1"


def test_register_requires_letters_and_digits():
    with pytest.raises(ValidationError, match="letters and digits"):
        RegisterIn(email="a@campus.example.com", password="onlyletters", full_name="Ann")


def test_inputs_reject_unknown_fields():
    with pytest.raises(ValidationError, match="Extra inputs"):
        RegisterIn(email="a@campus.example.com", password="abc12345", full_name="Ann", role="admin")


def test_booking_input_limits():
    with pytest.raises(ValidationError):
        BookingCreateIn(room_id=1, title="ab", attendees=0, starts_at="2026-12-15T10:00:00+05:00",
                        ends_at="2026-12-15T11:00:00+05:00")
