"""Optional async Redis client for caching, throttling, and coordination (never sole balance store)."""

from __future__ import annotations

import json
from typing import Any

from redis.asyncio import Redis

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_redis_client: Redis | None = None


async def get_redis() -> Redis | None:
    global _redis_client
    url = get_settings().redis_url.strip()
    if not url:
        return None
    if _redis_client is None:
        _redis_client = Redis.from_url(
            url,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=2.0,
            socket_timeout=2.0,
        )
    return _redis_client


async def close_redis() -> None:
    global _redis_client
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None


async def redis_ping() -> bool:
    client = await get_redis()
    if client is None:
        return False
    try:
        return bool(await client.ping())
    except Exception:
        return False


async def cache_get_json(key: str) -> Any | None:
    client = await get_redis()
    if client is None:
        return None
    try:
        raw = await client.get(key)
        return json.loads(raw) if raw is not None else None
    except Exception:
        return None


async def cache_set_json(key: str, value: Any, ttl_seconds: int = 60) -> None:
    client = await get_redis()
    if client is None:
        return
    try:
        await client.set(key, json.dumps(value), ex=ttl_seconds)
    except Exception:
        logger.debug("redis_cache_set_failed", key=key)


async def cache_delete(key: str) -> None:
    client = await get_redis()
    if client is None:
        return
    try:
        await client.delete(key)
    except Exception:
        logger.debug("redis_cache_delete_failed", key=key)


async def redis_sliding_window_allow(key: str, limit: int, window_seconds: int) -> bool | None:
    """Return True/False if Redis responded, or None to fall back to PostgreSQL."""
    client = await get_redis()
    if client is None:
        return None
    try:
        count = await client.incr(key)
        if count == 1:
            await client.expire(key, window_seconds)
        return count <= limit
    except Exception:
        return None
