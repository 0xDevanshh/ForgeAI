"""search_codebase against a real Postgres with pgvector.

Needs TEST_DATABASE_URL pointing at a database migrated with the Prisma
migrations (so the CodeChunk table and the vector extension exist); skipped
otherwise. Everything runs inside one transaction that is rolled back at the
end, so a run leaves no rows behind — safe even against a shared database.
"""

import asyncio
import os
import uuid
from contextlib import asynccontextmanager

import asyncpg
import pytest

from app.services import code_parser, embedder, vector_store
from app.tools import rag_search

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL not set")


class _TransactionPool:
    """Stands in for app.services.db's asyncpg pool: every call goes through
    one connection whose outer transaction the test rolls back."""

    def __init__(self, conn: asyncpg.Connection):
        self._conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self._conn

    async def execute(self, *args):
        return await self._conn.execute(*args)

    async def fetch(self, *args):
        return await self._conn.fetch(*args)

    async def fetchval(self, *args):
        return await self._conn.fetchval(*args)


async def _in_rolled_back_transaction(monkeypatch, body):
    conn = await asyncpg.connect(TEST_DATABASE_URL)
    tx = conn.transaction()
    await tx.start()
    try:
        pool = _TransactionPool(conn)

        async def get_pool():
            return pool

        monkeypatch.setattr(vector_store, "get_pool", get_pool)
        monkeypatch.setattr(rag_search, "get_pool", get_pool)
        return await body(conn)
    finally:
        await tx.rollback()
        await conn.close()


async def _create_repo(conn: asyncpg.Connection) -> str:
    """CodeChunk rows need a Repo (foreign key), and a Repo needs a User."""
    user_id, repo_id = str(uuid.uuid4()), str(uuid.uuid4())
    await conn.execute(
        'INSERT INTO "User" ("id", "email", "passwordHash", "updatedAt") VALUES ($1, $2, $3, now())',
        user_id,
        f"rag-search-test-{user_id}@example.invalid",
        "not-a-real-hash",
    )
    await conn.execute(
        'INSERT INTO "Repo" ("id", "userId", "githubRepoId", "fullName", "defaultBranch", "updatedAt") '
        "VALUES ($1, $2, $3, $4, $5, now())",
        repo_id,
        user_id,
        "0",
        "test/test",
        "main",
    )
    return repo_id


OTP_CHUNK = {
    "content": (
        "def verify_otp(user_id, code):\n"
        "    stored = get_stored_otp(user_id)\n"
        "    return stored is not None and stored == code and not is_expired(stored)"
    ),
    "file_path": "auth/otp.py",
    "chunk_type": "function",
    "name": "verify_otp",
    "start_line": 1,
    "end_line": 3,
    "language": "Python",
}

PAYMENT_CHUNK = {
    "content": (
        "def process_payment(order_id, amount, card_token):\n"
        "    charge = stripe_client.charge(card_token, amount)\n"
        "    record_transaction(order_id, charge.id)\n"
        "    return charge"
    ),
    "file_path": "billing/payments.py",
    "chunk_type": "function",
    "name": "process_payment",
    "start_line": 1,
    "end_line": 4,
    "language": "Python",
}

PROFILE_CHUNK = {
    "content": (
        "def update_user_profile(user_id, display_name, bio):\n"
        "    user = get_user(user_id)\n"
        "    user.display_name = display_name\n"
        "    user.bio = bio\n"
        "    user.save()"
    ),
    "file_path": "users/profile.py",
    "chunk_type": "function",
    "name": "update_user_profile",
    "start_line": 1,
    "end_line": 5,
    "language": "Python",
}

TEST_CHUNKS = [OTP_CHUNK, PAYMENT_CHUNK, PROFILE_CHUNK]


def test_search_codebase_ranks_otp_chunk_highest_for_otp_query(monkeypatch) -> None:
    # No pytest-asyncio in this project's dev requirements — drive the
    # coroutine with asyncio.run() from an ordinary sync test instead.
    async def body(conn: asyncpg.Connection) -> list[rag_search.RetrievedChunk]:
        repo_id = await _create_repo(conn)
        chunks = [code_parser.CodeChunk(**chunk) for chunk in TEST_CHUNKS]
        embeddings = [await embedder.embed_query(chunk.content) for chunk in chunks]
        await vector_store.replace_repo_chunks(repo_id, chunks, embeddings)

        return await rag_search.search_codebase(repo_id, "how does OTP verification work")

    results = asyncio.run(_in_rolled_back_transaction(monkeypatch, body))

    assert len(results) > 0
    assert results[0].name == "verify_otp"
    assert results[0].file_path == "auth/otp.py"

    # Sanity check the rest of the row made it through RetrievedChunk.
    assert results[0].chunk_type == "function"
    assert 0 < results[0].score <= 1
    assert [r.score for r in results] == sorted((r.score for r in results), reverse=True)


def test_reindex_replaces_previous_chunks(monkeypatch) -> None:
    async def body(conn: asyncpg.Connection) -> int:
        repo_id = await _create_repo(conn)
        chunks = [code_parser.CodeChunk(**chunk) for chunk in TEST_CHUNKS]
        embeddings = [await embedder.embed_query(chunk.content) for chunk in chunks]
        await vector_store.replace_repo_chunks(repo_id, chunks, embeddings)
        await vector_store.replace_repo_chunks(repo_id, chunks, embeddings)
        return await conn.fetchval('SELECT COUNT(*) FROM "CodeChunk" WHERE "repoId" = $1', repo_id)

    assert asyncio.run(_in_rolled_back_transaction(monkeypatch, body)) == len(TEST_CHUNKS)


def test_search_codebase_returns_empty_list_for_unindexed_repo(monkeypatch) -> None:
    async def body(_conn: asyncpg.Connection) -> list[rag_search.RetrievedChunk]:
        return await rag_search.search_codebase("no-such-repo", "anything")

    assert asyncio.run(_in_rolled_back_transaction(monkeypatch, body)) == []
