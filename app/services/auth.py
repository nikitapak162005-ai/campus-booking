"""Module 1 - accounts: registration and login."""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import cache
from app.config import get_settings
from app.errors import Conflict, RateLimited, Unauthorized
from app.models import User
from app.schemas import TokenOut, UserOut
from app.security import create_access_token, hash_password, verify_password
from app.services.audit import audit

# Checked when the e-mail is unknown, so a wrong e-mail and a wrong password take the same time
# (an attacker cannot find registered e-mails by measuring the response time).
_DUMMY_HASH = hash_password("timing-dummy-1")


def register(db: Session, email: str, password: str, full_name: str) -> UserOut:
    email = email.lower()
    try:
        with db.begin():
            if db.scalar(select(User.id).where(User.email == email)):
                raise Conflict("email is already registered")
            user = User(email=email, password_hash=hash_password(password), full_name=full_name, role="student")
            db.add(user)
            db.flush()
            db.refresh(user)
            audit(db, user.id, "user.register", user.id)
            return UserOut.model_validate(user)
    except IntegrityError as e:  # two sign-ups with the same e-mail at the same moment
        raise Conflict("email is already registered") from e


def login(db: Session, email: str, password: str, client_ip: str) -> TokenOut:
    """Only FAILED attempts are counted: 5 wrong passwords for one e-mail (or 20 from one IP)
    within a minute block further attempts for that minute. Successful logins never count."""
    email = email.lower()
    limit = get_settings().login_attempts_per_minute
    if cache.too_many_failures(f"email:{email}", limit) or cache.too_many_failures(f"ip:{client_ip}", limit * 4):
        raise RateLimited("too many failed login attempts, try again in a minute")
    with db.begin():
        user = db.scalar(select(User).where(User.email == email))
        if not verify_password(password, user.password_hash if user else _DUMMY_HASH) or user is None:
            cache.record_failure(f"email:{email}")
            cache.record_failure(f"ip:{client_ip}")
            raise Unauthorized("invalid email or password")
        token, ttl = create_access_token(user.id, user.role)
        return TokenOut(access_token=token, expires_in=ttl)
