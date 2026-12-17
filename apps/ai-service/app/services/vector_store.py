"""Chunk embeddings in Postgres (pgvector), table "CodeChunk".

The table's schema is owned by Prisma (apps/node-backend/prisma/schema.prisma
and its migrations); this module only reads and writes rows. Each row links
to its Repo with ON DELETE CASCADE, so deleting a repo in Node also deletes
its chunks.
"""

from app.services.code_parser import CodeChunk
from app.services.db import get_pool, with_connection_retry

# all-MiniLM-L6-v2 (the sentence-transformers model used for embeddings)
# outputs 384-dim vectors — must match the vector(384) column type.
EMBEDDING_DIM = 384

_INSERT_SQL = """
INSERT INTO "CodeChunk"
    ("repoId", "filePath", "chunkType", "name", "startLine", "endLine", "language", "content", "embedding")
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::vector)
"""


def to_pgvector(vector: list[float]) -> str:
    """pgvector's text input format, e.g. "[0.1,0.2,...]" — passed as a text
    parameter and cast with ::vector, so asyncpg needs no custom codec."""
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


async def replace_repo_chunks(
    repo_id: str, chunks: list[CodeChunk], embeddings: list[list[float]]
) -> None:
    """Stores a repo's freshly indexed chunks, replacing any from a previous
    index of the same repo.

    Delete-then-insert in one transaction: searches never see a half-written
    index, and re-indexing never leaves the old chunks behind alongside the
    new ones.
    """
    if len(chunks) != len(embeddings):
        raise ValueError(
            f"chunks ({len(chunks)}) and embeddings ({len(embeddings)}) counts must match"
        )
    for embedding in embeddings:
        if len(embedding) != EMBEDDING_DIM:
            raise ValueError(f"expected {EMBEDDING_DIM}-dim embeddings, got {len(embedding)}")

    rows = [
        (
            repo_id,
            chunk.file_path,
            chunk.chunk_type,
            chunk.name,
            chunk.start_line,
            chunk.end_line,
            chunk.language,
            chunk.content,
            to_pgvector(embedding),
        )
        for chunk, embedding in zip(chunks, embeddings)
    ]

    pool = await get_pool()

    async def write() -> None:
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute('DELETE FROM "CodeChunk" WHERE "repoId" = $1', repo_id)
            await conn.executemany(_INSERT_SQL, rows)

    # Safe to retry: a connection dropped mid-transaction rolls it back.
    await with_connection_retry(write)


async def delete_repo_chunks(repo_id: str) -> None:
    """Removes a repo's chunks. Idempotent: a no-op when there are none —
    which is the usual case when Node calls this after deleting the Repo row,
    since the foreign key's ON DELETE CASCADE has already removed them."""
    pool = await get_pool()
    await with_connection_retry(
        lambda: pool.execute('DELETE FROM "CodeChunk" WHERE "repoId" = $1', repo_id)
    )


async def count_repo_chunks(repo_id: str) -> int:
    pool = await get_pool()
    return await with_connection_retry(
        lambda: pool.fetchval('SELECT COUNT(*) FROM "CodeChunk" WHERE "repoId" = $1', repo_id)
    )
