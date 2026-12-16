"""Vector-search latency, split into its two parts:

  - qdrant_only: the exact client.search call rag_search.search_codebase makes
    (same limit, score_threshold, with_payload), with the query vector
    precomputed, so only Qdrant is on the clock.
  - embed_query: turning the question into a vector (MiniLM, CPU).
  - search_codebase: the real end-to-end retrieval function (both of the above).

Queries are the retrieval questions from eval_set.json. Requires the bench
collection built by bench_indexing.py.

    .venv/bin/python bench_search.py [--repeats 20]
"""

import argparse
import asyncio
import json
import os
import time
from pathlib import Path

from _common import BENCH_REPO_ID, configure_for_benchmark, machine_info, save_result, summarize

configure_for_benchmark()

from app.services.embedder import embed_query  # noqa: E402
from app.services.qdrant import get_client  # noqa: E402
from app.services.vector_store import collection_name  # noqa: E402
from app.tools.rag_search import DEFAULT_TOP_K, MIN_SIMILARITY_SCORE, search_codebase  # noqa: E402


async def main(repeats: int) -> None:
    eval_set = json.loads((Path(__file__).parent / "eval_set.json").read_text())
    queries = [q["query"] for q in eval_set["questions"] if q.get("retrieval", True)]
    client = get_client()
    name = collection_name(BENCH_REPO_ID)
    points = (await client.count(name, exact=True)).count

    vectors = [await embed_query(q) for q in queries]  # also warms the model
    for v in vectors:  # warm-up
        await client.search(collection_name=name, query_vector=v, limit=DEFAULT_TOP_K, score_threshold=MIN_SIMILARITY_SCORE, with_payload=True)

    qdrant_ms, embed_ms, full_ms = [], [], []
    for _ in range(repeats):
        for query, vector in zip(queries, vectors):
            t = time.perf_counter()
            await client.search(
                collection_name=name, query_vector=vector, limit=DEFAULT_TOP_K,
                score_threshold=MIN_SIMILARITY_SCORE, with_payload=True,
            )
            qdrant_ms.append((time.perf_counter() - t) * 1000)

            t = time.perf_counter()
            await embed_query(query)
            embed_ms.append((time.perf_counter() - t) * 1000)

            t = time.perf_counter()
            await search_codebase(BENCH_REPO_ID, query)
            full_ms.append((time.perf_counter() - t) * 1000)

    stats = {"qdrant_only_ms": summarize(qdrant_ms), "embed_query_ms": summarize(embed_ms), "search_codebase_ms": summarize(full_ms)}
    path = save_result(
        "bench_search",
        {
            "collection_points": points, "queries": len(queries), "repeats_per_query": repeats,
            "top_k": DEFAULT_TOP_K, "score_threshold": MIN_SIMILARITY_SCORE,
            "qdrant": os.environ["QDRANT_URL"], "stats": stats, "machine": machine_info(),
        },
    )
    print(f"collection points={points} queries={len(queries)} x {repeats} repeats")
    for key, s in stats.items():
        print(f"{key:20} median={s['median']:.2f}ms p95={s['p95']:.2f}ms (n={s['n']})")
    print(f"saved -> {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=20)
    asyncio.run(main(parser.parse_args().repeats))
