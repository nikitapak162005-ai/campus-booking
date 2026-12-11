"""Idempotency keys: a retried POST must not create a second booking.

How it works (everything happens in ONE database transaction):
1. Look the key up. If this user already used it, return the saved response.
2. Otherwise INSERT the key row first. If another request with the same key is running
   at the same moment, it waits on the unique index (user_id, key) until we finish.
3. Do the real work (create the booking), save the response into the key row, COMMIT.

If we commit, the waiting request gets a "duplicate key" error, rolls back and returns
our saved response. If our work fails (e.g. slot taken), the key row is rolled back too,
so the client may retry the same key later. Only successful responses are remembered.
"""

import hashlib
import json
import re
import uuid
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.errors import DomainError, IdempotencyMismatch
from app.models import IdempotencyKey

KEY_PATTERN = re.compile(r"^[A-Za-z0-9_\-:.]{8,80}$")


def fingerprint(payload: dict) -> str:
    """Hash of the request body, to detect a key reused for a DIFFERENT request."""
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def check_key(key: str | None) -> str:
    if not key:
        raise DomainError("Idempotency-Key header is required")
    if not KEY_PATTERN.match(key):
        raise DomainError("Idempotency-Key must be 8-80 characters: letters, digits, - _ : .")
    return key


def _saved(db: Session, user_id: uuid.UUID, key: str, request_hash: str) -> tuple[int, dict] | None:
    row = db.scalar(select(IdempotencyKey).where(IdempotencyKey.user_id == user_id, IdempotencyKey.key == key))
    if row is None:
        return None
    if row.request_hash != request_hash:
        raise IdempotencyMismatch("this Idempotency-Key was already used for a different request")
    return row.status_code, row.response_body


def run_once(db: Session, user_id: uuid.UUID, key: str | None, payload: dict,
             work: Callable[[Session], tuple[int, dict]]) -> tuple[int, dict, bool]:
    """Run `work` at most once per (user, key). Returns (status_code, body, replayed)."""
    key = check_key(key)
    request_hash = fingerprint(payload)
    try:
        with db.begin():
            saved = _saved(db, user_id, key, request_hash)
            if saved:
                return *saved, True
            row = IdempotencyKey(user_id=user_id, key=key, request_hash=request_hash)
            db.add(row)
            db.flush()  # INSERT now: a concurrent duplicate blocks here
            status, body = work(db)
            row.status_code, row.response_body = status, body
        return status, body, False
    except IntegrityError as e:
        if "uq_idempotency_user_key" not in str(e.orig):
            raise
    # The other request with the same key committed first - return its result.
    with db.begin():
        return *_saved(db, user_id, key, request_hash), True
