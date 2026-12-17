import logging

from pydantic import BaseModel

from app.services.db import get_pool, with_connection_retry
from app.services.embedder import embed_query
from app.services.vector_store import to_pgvector

logger = logging.getLogger(__name__)

DEFAULT_TOP_K = 8

# Below this cosine similarity, a match is noise rather than signal — better
# to return fewer chunks than pad the LLM's context with irrelevant ones.
MIN_SIMILARITY_SCORE = 0.3

# pgvector's <=> is cosine *distance* (1 - cosine similarity), so the
# similarity floor becomes a distance ceiling. The distance is computed once
# per row in the subquery, then filtered and ranked on: an exact
# nearest-neighbour search over this repo's chunks (see the CodeChunk model in
# apps/node-backend/prisma/schema.prisma for why there's no ANN index).
_SEARCH_SQL = """
SELECT "content", "filePath", "chunkType", "name", "startLine", "endLine", 1 - "distance" AS "score"
FROM (
    SELECT *, "embedding" <=> $2::vector AS "distance"
    FROM "CodeChunk"
    WHERE "repoId" = $1
) AS candidates
WHERE "distance" <= $3
ORDER BY "distance"
LIMIT $4
"""


class RetrievedChunk(BaseModel):
    content: str
    file_path: str
    chunk_type: str
    name: str | None
    start_line: int
    end_line: int
    score: float


async def query_similar_chunks(
    repo_id: str, query_vector: list[float], top_k: int = DEFAULT_TOP_K
) -> list[RetrievedChunk]:
    """The database half of search_codebase: the `top_k` chunks of `repo_id`
    closest to an already-embedded query, dropping any below
    MIN_SIMILARITY_SCORE."""
    pool = await get_pool()
    vector_text = to_pgvector(query_vector)
    rows = await with_connection_retry(
        lambda: pool.fetch(_SEARCH_SQL, repo_id, vector_text, 1 - MIN_SIMILARITY_SCORE, top_k)
    )
    return [
        RetrievedChunk(
            content=row["content"],
            file_path=row["filePath"],
            chunk_type=row["chunkType"],
            name=row["name"],
            start_line=row["startLine"],
            end_line=row["endLine"],
            score=row["score"],
        )
        for row in rows
    ]


async def search_codebase(
    repo_id: str, query: str, top_k: int = DEFAULT_TOP_K
) -> list[RetrievedChunk]:
    """Finds the chunks in `repo_id`'s indexed codebase most semantically
    relevant to `query`, for grounding an agent's answer.

    Embeds `query` with the same model used at indexing time (see
    app/services/embedder.py), then does a cosine-similarity search over the
    repo's rows in the CodeChunk table, dropping any match below
    MIN_SIMILARITY_SCORE.
    """
    query_vector = await embed_query(query)
    chunks = await query_similar_chunks(repo_id, query_vector, top_k)

    if not chunks:
        # Only checked when nothing matched, to keep the common path to one
        # query: tells "never indexed" apart from "nothing relevant enough".
        pool = await get_pool()
        indexed = await with_connection_retry(
            lambda: pool.fetchval(
                'SELECT EXISTS (SELECT 1 FROM "CodeChunk" WHERE "repoId" = $1)', repo_id
            )
        )
        if not indexed:
            logger.warning("search_codebase called for unindexed repo: repo_id=%s", repo_id)

    return chunks
