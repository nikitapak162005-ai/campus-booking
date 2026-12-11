"""Test settings. Integration tests use their own database (booking_test), recreated for every
test session, so they never touch the real data and always start from the same state."""

import os

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL",
                                   "postgresql+psycopg://booking:booking@localhost:5432/booking_test")
os.environ["DATABASE_URL"] = TEST_DATABASE_URL  # must be set before the app is imported
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/15")
