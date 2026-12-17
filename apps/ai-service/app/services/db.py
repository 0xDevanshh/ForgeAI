import logging
from collections.abc import Awaitable, Callable
from typing import TypeVar

import asyncpg

from app.config import settings

logger = logging.getLogger(__name__)

T = TypeVar("T")

_pool: asyncpg.Pool | None = None

# Serverless Postgres (Neon) suspends an idle database and closes its open
# connections. Recycling pooled connections that have sat idle this long means
# the pool rarely hands out one the server has already dropped.
MAX_INACTIVE_CONNECTION_LIFETIME_SECONDS = 60

# Errors meaning "this connection is dead", not "this query is wrong" — safe
# to retry on a fresh connection.
_CONNECTION_ERRORS = (
    asyncpg.exceptions.ConnectionDoesNotExistError,
    asyncpg.exceptions.InterfaceError,
    ConnectionError,
)


async def get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(
            dsn=settings.database_url,
            min_size=1,
            max_size=5,
            max_inactive_connection_lifetime=MAX_INACTIVE_CONNECTION_LIFETIME_SECONDS,
        )
    return _pool


async def with_connection_retry(operation: Callable[[], Awaitable[T]]) -> T:
    """Runs `operation`, retrying once if its connection turns out to be dead
    (e.g. closed by the server while the database was suspended). The pool
    discards a broken connection, so the retry gets a fresh one.

    Only for operations that are safe to run twice: reads, or writes done in
    a single transaction (which a dropped connection rolls back).
    """
    try:
        return await operation()
    except _CONNECTION_ERRORS as exc:
        logger.warning("database connection lost (%s); retrying once", type(exc).__name__)
        return await operation()


async def check_db_connection() -> bool:
    try:
        pool = await get_pool()
        await with_connection_retry(lambda: pool.execute("SELECT 1"))
        return True
    except Exception:
        return False


async def close_db_connection() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
