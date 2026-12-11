"""Redis: a short-lived cache for the room catalogue and a login rate limiter.

Redis is never the source of truth, so if it is down the service keeps working:
* the cache is skipped and rooms are read from PostgreSQL;
* the rate limiter lets requests through ("fails open").
"""

import json
import logging

import redis

from app.config import get_settings

log = logging.getLogger(__name__)
ROOMS_PREFIX = "cache:rooms:"
_client: redis.Redis | None = None


def client() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.Redis.from_url(get_settings().redis_url, socket_timeout=0.5, socket_connect_timeout=0.5)
    return _client


def get_json(key: str):
    try:
        raw = client().get(ROOMS_PREFIX + key)
        return json.loads(raw) if raw else None
    except redis.RedisError as e:
        log.warning("cache read skipped: %s", e)
        return None


def set_json(key: str, value, ttl_s: int) -> None:
    try:
        client().setex(ROOMS_PREFIX + key, ttl_s, json.dumps(value, default=str))
    except redis.RedisError as e:
        log.warning("cache write skipped: %s", e)


def invalidate_rooms() -> None:
    """Called when an admin changes a room, so students see the change at once."""
    try:
        keys = list(client().scan_iter(ROOMS_PREFIX + "*"))
        if keys:
            client().delete(*keys)
    except redis.RedisError as e:
        log.warning("cache invalidation skipped (entries expire on their own): %s", e)


def too_many_failures(bucket: str, limit: int) -> bool:
    """Brute-force protection: True if this bucket already has `limit` failed logins in the window."""
    try:
        return int(client().get(f"loginfail:{bucket}") or 0) >= limit
    except redis.RedisError:
        return False


def record_failure(bucket: str, window_s: int = 60) -> None:
    try:
        key = f"loginfail:{bucket}"
        if client().incr(key) == 1:
            client().expire(key, window_s)
    except redis.RedisError:
        pass


def healthy() -> bool:
    try:
        return bool(client().ping())
    except redis.RedisError:
        return False
