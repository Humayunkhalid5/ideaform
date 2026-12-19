"""Admin login rate limit: Redis when it answers (shared by every admin API process),
otherwise the in-process sliding window."""

from __future__ import annotations

import logging
import time

from fastapi import HTTPException, Request, status

from app.config import get_settings
from app.core.rate_limit import SlidingWindowLimiter

logger = logging.getLogger(__name__)

_settings = get_settings()
memory_limiter = SlidingWindowLimiter(_settings.admin_login_rate_limit, 60)
_redis = None
_redis_checked_at = 0.0


def _redis_client():
    """A connected Redis client, or None. Re-checked at most once a minute."""
    global _redis, _redis_checked_at
    if _redis is not None:
        return _redis
    if time.monotonic() - _redis_checked_at < 60 and _redis_checked_at:
        return None
    _redis_checked_at = time.monotonic()
    try:
        import redis

        client = redis.Redis.from_url(_settings.redis_url, socket_connect_timeout=0.3, socket_timeout=0.3)
        client.ping()
        _redis = client
    except Exception:  # noqa: BLE001 - no Redis locally: fall back to memory
        _redis = None
    return _redis


def hit(key: str, limit: int, window: int = 60) -> float | None:
    """Count one attempt; seconds to wait when over the limit."""
    client = _redis_client()
    if client is not None:
        try:
            bucket = f"ideaform:admin:rl:{key}:{int(time.time() // window)}"
            count = client.incr(bucket)
            if count == 1:
                client.expire(bucket, window)
            if count > limit:
                return float(window - int(time.time()) % window)
            return None
        except Exception:  # noqa: BLE001
            logger.warning("redis rate limit failed; using memory")
    return memory_limiter.hit(key)


def reset() -> None:
    memory_limiter.reset()


def limit_admin_login(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    retry = hit(f"login:{ip}", _settings.admin_login_rate_limit)
    if retry is not None:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many sign-in attempts. Wait a minute and try again.",
            headers={"Retry-After": str(int(retry) + 1)},
        )
