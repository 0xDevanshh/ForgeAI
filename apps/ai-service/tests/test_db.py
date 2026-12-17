import asyncio

import asyncpg
import pytest

from app.services.db import with_connection_retry


def _flaky(failures: list[BaseException]):
    """An operation that raises each of `failures` in turn, then returns "ok"."""
    calls = {"n": 0}

    async def operation() -> str:
        calls["n"] += 1
        if failures:
            raise failures.pop(0)
        return "ok"

    return operation, calls


def test_retries_once_after_a_dropped_connection() -> None:
    operation, calls = _flaky([asyncpg.exceptions.ConnectionDoesNotExistError("closed")])
    assert asyncio.run(with_connection_retry(operation)) == "ok"
    assert calls["n"] == 2


def test_gives_up_after_the_single_retry() -> None:
    operation, calls = _flaky([ConnectionResetError(), ConnectionResetError()])
    with pytest.raises(ConnectionResetError):
        asyncio.run(with_connection_retry(operation))
    assert calls["n"] == 2


def test_does_not_retry_query_errors() -> None:
    operation, calls = _flaky([asyncpg.exceptions.UndefinedTableError("no such table")])
    with pytest.raises(asyncpg.exceptions.UndefinedTableError):
        asyncio.run(with_connection_retry(operation))
    assert calls["n"] == 1
