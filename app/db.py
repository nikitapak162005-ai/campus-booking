"""Database connection. One PostgreSQL primary is the single source of truth for bookings."""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings

engine = None
SessionLocal = None


def init_engine(url: str | None = None) -> None:
    """Create the connection pool. Called on import and again by tests with a test database URL."""
    global engine, SessionLocal
    if engine is not None:
        engine.dispose()
    engine = create_engine(
        url or get_settings().database_url,
        pool_size=10,
        max_overflow=10,
        pool_pre_ping=True,  # drop dead connections after a database restart
        pool_timeout=5,
        connect_args={"connect_timeout": 3, "options": "-c statement_timeout=5000"},
    )
    SessionLocal = sessionmaker(engine, expire_on_commit=False)


init_engine()


def get_session() -> Iterator[Session]:
    """FastAPI dependency. Services open their own transaction with `with db.begin():`."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
