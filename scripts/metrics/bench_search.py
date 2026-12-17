"""Vector-search latency, split into its parts:

  - db_execution: how long Postgres itself spends running the exact search
    SQL (EXPLAIN ANALYZE "Execution Time") — no network in it.
  - db_round_trip: rag_search.query_similar_chunks timed from this machine —
    execution plus the network round trip to the database.
  - embed_query: turning the question into a vector (MiniLM, CPU).
  - search_codebase: the real end-to-end retrieval function (both of the above).

The database is remote (DATABASE_URL), so db_round_trip depends on where this
script runs relative to it; report the host alongside the numbers.

Queries are the retrieval questions from eval_set.json. Requires the repo to
be indexed (bench_indexing.py does that).

    .venv/bin/python bench_search.py [--repeats 5]
"""

import argparse
import asyncio
import json
import re
import time
from pathlib import Path

from _common import (
    configure_for_benchmark,
    database_host,
    machine_info,
    resolve_bench_repo_id,
    save_result,
    summarize,
)

configure_for_benchmark()

from app.services.db import get_pool  # noqa: E402
from app.services.embedder import embed_query  # noqa: E402
from app.services.vector_store import count_repo_chunks, to_pgvector  # noqa: E402
from app.tools.rag_search import (  # noqa: E402
    DEFAULT_TOP_K,
    MIN_SIMILARITY_SCORE,
    _SEARCH_SQL,
    query_similar_chunks,
    search_codebase,
)


async def server_execution_ms(repo_id: str, vector: list[float]) -> float:
    pool = await get_pool()
    plan = await pool.fetch(
        "EXPLAIN (ANALYZE, BUFFERS OFF) " + _SEARCH_SQL,
        repo_id, to_pgvector(vector), 1 - MIN_SIMILARITY_SCORE, DEFAULT_TOP_K,
    )
    line = next(r[0] for r in plan if r[0].startswith("Execution Time"))
    return float(re.search(r"([\d.]+) ms", line).group(1))


async def main(repeats: int) -> None:
    repo_id = await resolve_bench_repo_id()
    eval_set = json.loads((Path(__file__).parent / "eval_set.json").read_text())
    queries = [q["query"] for q in eval_set["questions"] if q.get("retrieval", True)]
    rows = await count_repo_chunks(repo_id)
    if rows == 0:
        raise SystemExit("Repo has no stored chunks — run bench_indexing.py first.")

    vectors = [await embed_query(q) for q in queries]  # also warms the model
    for v in vectors:  # warm-up: pool connections, query plans
        await query_similar_chunks(repo_id, v)

    exec_ms, db_ms, embed_ms, full_ms = [], [], [], []
    for _ in range(repeats):
        for query, vector in zip(queries, vectors):
            exec_ms.append(await server_execution_ms(repo_id, vector))

            t = time.perf_counter()
            await query_similar_chunks(repo_id, vector)
            db_ms.append((time.perf_counter() - t) * 1000)

            t = time.perf_counter()
            await embed_query(query)
            embed_ms.append((time.perf_counter() - t) * 1000)

            t = time.perf_counter()
            await search_codebase(repo_id, query)
            full_ms.append((time.perf_counter() - t) * 1000)

    stats = {
        "db_execution_ms": summarize(exec_ms),
        "db_round_trip_ms": summarize(db_ms),
        "embed_query_ms": summarize(embed_ms),
        "search_codebase_ms": summarize(full_ms),
    }
    path = save_result(
        "bench_search",
        {
            "backend": "postgres+pgvector (exact cosine, repoId btree filter)",
            "repo_rows": rows,
            "queries": len(queries),
            "repeats_per_query": repeats,
            "top_k": DEFAULT_TOP_K,
            "score_threshold": MIN_SIMILARITY_SCORE,
            "database_host": database_host(),
            "stats": stats,
            "machine": machine_info(),
        },
    )
    print(f"rows={rows} queries={len(queries)} x {repeats} repeats  db={database_host()}")
    for key, s in stats.items():
        print(f"{key:20} median={s['median']:.2f}ms p95={s['p95']:.2f}ms (n={s['n']})")
    print(f"saved -> {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=5)
    asyncio.run(main(parser.parse_args().repeats))
