"""End-to-end answer latency: one question, run N times through the real
graph (planner -> agent -> reviewer, with any regenerations), timed from
start to the final streamed event. Also reports time per node.

Scope: the ai-service graph only (LLM calls + retrieval). Excludes the
browser -> Node hop, Node's Postgres writes and Socket.IO relay.

Calls the Groq API (GROQ_API_KEY in the root .env).

    .venv/bin/python bench_e2e.py [--runs 15] [--query "..."]
"""

import argparse
import asyncio
from collections import defaultdict

from _common import (
    FULL_CLONE,
    configure_for_benchmark,
    database_host,
    machine_info,
    resolve_bench_repo_id,
    save_result,
    summarize,
)

configure_for_benchmark()

from _graph_runner import run_query, use_local_git_for_commits  # noqa: E402
from app.config import agent_models  # noqa: E402

DEFAULT_QUERY = "How does refresh token rotation work, and what happens if an old refresh token is reused?"


async def main(runs: int, query: str) -> None:
    use_local_git_for_commits(FULL_CLONE)
    repo_id = await resolve_bench_repo_id()
    records = []
    for i in range(runs):
        r = await run_query(query, repo_id)
        records.append(r)
        path = " -> ".join(f"{n['node']}({n['seconds']:.1f}s)" for n in r["nodes"])
        print(f"run {i + 1:2}/{runs}: {r['total_seconds']:.1f}s intent={r['intent']} regen={r['regeneration_count']} {r['error'] or path}")
        if r["error"] and i == 0:
            print("first run failed; stopping.")
            break

    ok = [r for r in records if not r["error"] and r["final_response"]]
    per_node: dict[str, list[float]] = defaultdict(list)
    for r in ok:
        for n in r["nodes"]:
            per_node[n["node"]].append(n["seconds"])

    stats = {"total_s": summarize([r["total_seconds"] for r in ok])} if ok else {}
    no_regen = [r["total_seconds"] for r in ok if r["regeneration_count"] == 0]
    if no_regen:
        stats["total_s_no_regeneration"] = summarize(no_regen)
    stats.update({f"node_{k}_s": summarize(v) for k, v in per_node.items()})

    path = save_result(
        "bench_e2e",
        {
            "query": query, "runs_attempted": len(records), "runs_ok": len(ok),
            "models": agent_models.model_dump(), "stats": stats, "records": records,
            "database_host": database_host(), "machine": machine_info(),
        },
    )
    print(f"\nok runs: {len(ok)}/{len(records)}")
    for key, s in stats.items():
        print(f"{key:32} median={s['median']:.2f}s p95={s['p95']:.2f}s (n={s['n']})")
    print(f"saved -> {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=15)
    parser.add_argument("--query", default=DEFAULT_QUERY)
    args = parser.parse_args()
    asyncio.run(main(args.runs, args.query))
