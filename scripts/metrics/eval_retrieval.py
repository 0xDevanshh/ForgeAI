"""Retrieval quality: hit rate @k for the eval questions, using the real
search_codebase() (MiniLM embedding + pgvector cosine search + 0.3 score floor).

A question is a hit@k when any of the top-k retrieved chunks
  - file level:   comes from one of its expected_files, or
  - symbol level: is a chunk named one of its expected_symbols.

Reported at k=5 (the requested metric) and k=8 (DEFAULT_TOP_K, what the
architecture/bug agents actually receive). PR-summary questions are excluded
(retrieval: false): their answer is grounded in the commit diff.

    .venv/bin/python eval_retrieval.py
"""

import asyncio
import json
import re
from pathlib import Path

from _common import configure_for_benchmark, resolve_bench_repo_id, save_result

configure_for_benchmark()

from app.tools.rag_search import search_codebase  # noqa: E402

CLONE_PREFIX = re.compile(r"^/tmp/repo-clones/[^/]+/")
KS = (5, 8)


def rel(path: str) -> str:
    return CLONE_PREFIX.sub("", path)


async def main() -> None:
    eval_set = json.loads((Path(__file__).parent / "eval_set.json").read_text())
    questions = [q for q in eval_set["questions"] if q.get("retrieval", True)]
    repo_id = await resolve_bench_repo_id()

    rows = []
    for q in questions:
        chunks = await search_codebase(repo_id, q["query"], top_k=max(KS))
        retrieved = [{"file": rel(c.file_path), "name": c.name, "type": c.chunk_type, "score": round(c.score, 3)} for c in chunks]
        row = {"id": q["id"], "query": q["query"], "returned": len(retrieved), "top": retrieved}
        for k in KS:
            top = retrieved[:k]
            row[f"file_hit@{k}"] = any(c["file"] in q["expected_files"] for c in top)
            row[f"symbol_hit@{k}"] = any(c["name"] in q["expected_symbols"] for c in top)
        rows.append(row)
        print(
            f"{q['id']:4} file@5={'Y' if row['file_hit@5'] else '-'} sym@5={'Y' if row['symbol_hit@5'] else '-'} "
            f"file@8={'Y' if row['file_hit@8'] else '-'}  top1={retrieved[0]['file'] if retrieved else None}"
            f"::{retrieved[0]['name'] if retrieved else ''}"
        )

    n = len(rows)
    summary = {}
    for k in KS:
        for level in ("file", "symbol"):
            hits = sum(r[f"{level}_hit@{k}"] for r in rows)
            summary[f"{level}_hit@{k}"] = {"hits": hits, "n": n, "rate": hits / n}
    path = save_result("eval_retrieval", {"summary": summary, "rows": rows})

    print()
    for key, s in summary.items():
        print(f"{key:14} {s['hits']}/{s['n']} = {s['rate']:.1%}")
    print(f"saved -> {path}")


if __name__ == "__main__":
    asyncio.run(main())
