"""Indexing benchmark: runs the real ai-service pipeline end to end
(clone -> analyze -> Tree-sitter parse/chunk -> embed -> store in Postgres)
on ForgeAI, N times, and reports median / p95 per stage.

The store stage is replace_repo_chunks(): one transaction that deletes the
repo's previous chunks and inserts the new ones — exactly what a production
(re-)index does. It writes to the real ForgeAI Repo in DATABASE_URL (see
_common.resolve_bench_repo_id), so a run leaves that repo freshly indexed. One untimed warm-up run first loads the embedding model, whose load
time is reported separately (in production it is paid once per process).

Excludes Node/BullMQ/Postgres bookkeeping and the HTTP hops between Node and
ai-service — this is the ai-service work only.

    .venv/bin/python bench_indexing.py [--runs 10]
"""

import argparse
import asyncio
import os
import time
import uuid

from _common import (
    FORGEAI_BRANCH,
    FORGEAI_CLONE_URL,
    FULL_CLONE,
    configure_for_benchmark,
    database_host,
    machine_info,
    resolve_bench_repo_id,
    save_result,
    summarize,
)

configure_for_benchmark()

from app.services import embedder  # noqa: E402
from app.services.indexing_pipeline import ParseRepoRequest, run_parse_stage  # noqa: E402
from app.services.repo_analyzer import LANGUAGE_EXTENSIONS, MAX_FILE_SIZE_BYTES, SKIP_DIRS  # noqa: E402
from app.services.vector_store import count_repo_chunks, replace_repo_chunks  # noqa: E402


def repo_size(path: str) -> dict:
    """Files and lines the chunker actually sees: recognised extensions, same
    skip-list and 1MB guard as the pipeline."""
    files = loc = 0
    for dirpath, dirnames, filenames in os.walk(path):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if os.path.splitext(name)[1].lower() not in LANGUAGE_EXTENSIONS:
                continue
            fp = os.path.join(dirpath, name)
            if os.path.islink(fp) or os.path.getsize(fp) > MAX_FILE_SIZE_BYTES:
                continue
            with open(fp, "rb") as f:
                content = f.read()
            files += 1
            loc += content.count(b"\n") + (0 if content.endswith(b"\n") or not content else 1)
    return {"source_files": files, "source_loc": loc}


async def one_run(repo_id: str) -> dict:
    request = ParseRepoRequest(
        repo_id=repo_id, clone_url=FORGEAI_CLONE_URL, branch=FORGEAI_BRANCH, job_id=f"bench-{uuid.uuid4().hex[:8]}"
    )

    t0 = time.perf_counter()
    parsed = await run_parse_stage(request)  # clone + analyze + parse + chunk + cleanup
    t1 = time.perf_counter()
    vectors = await embedder.embed_chunks(parsed.chunks)
    t2 = time.perf_counter()
    await replace_repo_chunks(repo_id, parsed.chunks, vectors)
    t3 = time.perf_counter()

    return {
        "clone_parse_chunk_s": t1 - t0,
        "embed_s": t2 - t1,
        "store_s": t3 - t2,
        "total_s": t3 - t0,
        "file_count": parsed.analysis.file_count,
        "chunk_count": parsed.chunk_count,
    }


async def main(runs: int) -> None:
    repo_id = await resolve_bench_repo_id()
    t = time.perf_counter()
    embedder.get_model()
    model_load_s = time.perf_counter() - t
    print(f"embedding model load (cold): {model_load_s:.2f}s")

    print("warm-up run (untimed)...")
    await one_run(repo_id)

    results = []
    for i in range(runs):
        r = await one_run(repo_id)
        results.append(r)
        print(
            f"run {i + 1:2}/{runs}: total={r['total_s']:.2f}s clone+parse={r['clone_parse_chunk_s']:.2f}s "
            f"embed={r['embed_s']:.2f}s store={r['store_s']:.2f}s files={r['file_count']} chunks={r['chunk_count']}"
        )

    head_sha = os.popen(f"git -C {FULL_CLONE} rev-parse --short HEAD").read().strip()
    size = repo_size(str(FULL_CLONE))
    stats = {key: summarize([r[key] for r in results]) for key in ("total_s", "clone_parse_chunk_s", "embed_s", "store_s")}

    path = save_result(
        "bench_indexing",
        {
            "repo": "0xDevanshh/ForgeAI",
            "commit": head_sha,
            "repo_size": {**size, "analyzer_file_count": results[0]["file_count"], "chunks": results[0]["chunk_count"]},
            "embedding_model_load_s": model_load_s,
            "stats": stats,
            "runs": results,
            "database_host": database_host(),
            "rows_stored": await count_repo_chunks(repo_id),
            "machine": machine_info(),
        },
    )
    print(f"\nrepo @ {head_sha}: {size} analyzer_files={results[0]['file_count']} chunks={results[0]['chunk_count']}")
    for key, s in stats.items():
        print(f"{key:22} median={s['median']:.2f}s p95={s['p95']:.2f}s (n={s['n']})")
    print(f"saved -> {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=10)
    asyncio.run(main(parser.parse_args().runs))
