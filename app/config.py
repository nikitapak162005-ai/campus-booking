"""Settings, read from environment variables (docker-compose.yml sets them)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    instance_id: str = "api-local"  # which API replica answered (sent back in the X-Instance header)
    database_url: str = "postgresql+psycopg://booking:booking@localhost:5432/booking"
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret: str = "dev-only-secret-change-me-32-bytes-min"
    jwt_ttl_minutes: int = 120

    # Business rules
    opening_hour: int = 8           # rooms can be booked from 08:00 ...
    closing_hour: int = 22          # ... until 22:00 (campus local time, UTC+5)
    max_booking_minutes: int = 180  # one booking is at most 3 hours
    max_active_bookings: int = 3    # a student may hold at most 3 upcoming bookings
    cancel_notice_minutes: int = 60 # students must cancel at least 1 hour before the start
    max_days_ahead: int = 30        # bookings at most 30 days in advance

    rooms_cache_ttl_s: int = 30
    login_attempts_per_minute: int = 5  # failed attempts per e-mail per minute (x4 per IP)

    admin_email: str = "admin@campus.example.com"
    admin_password: str = "Admin#2026"


@lru_cache
def get_settings() -> Settings:
    return Settings()
