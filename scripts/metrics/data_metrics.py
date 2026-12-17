"""Read-only counts of what is actually stored in Postgres: repos, files,
chunks recorded by index jobs, and embedded chunks (pgvector rows in
"CodeChunk"). Writes nothing.

    .venv/bin/python data_metrics.py
"""

import asyncio

import asyncpg

from _common import asyncpg_dsn, save_result


async def postgres_counts() -> dict:
    conn = await asyncpg.connect(asyncpg_dsn())
    try:
        status_rows = await conn.fetch('SELECT "indexStatus"::text AS status, COUNT(*) AS n FROM "Repo" GROUP BY 1')
        repos = await conn.fetch(
            """
            SELECT r.id, r."fullName", r."indexStatus"::text AS status, r."fileCount", r.languages,
                   (SELECT j."chunkCount" FROM "IndexJob" j
                     WHERE j."repoId" = r.id AND j.status = 'COMPLETED'
                     ORDER BY j."completedAt" DESC LIMIT 1) AS chunk_count,
                   (SELECT COUNT(*) FROM "CodeChunk" c WHERE c."repoId" = r.id) AS stored_vectors
            FROM "Repo" r ORDER BY r."createdAt"
            """
        )
        counts = {
            "users": await conn.fetchval('SELECT COUNT(*) FROM "User"'),
            "chat_sessions": await conn.fetchval('SELECT COUNT(*) FROM "ChatSession"'),
            "messages": await conn.fetchval('SELECT COUNT(*) FROM "Message"'),
            "assistant_messages": await conn.fetchval("""SELECT COUNT(*) FROM "Message" WHERE role = 'ASSISTANT'"""),
            "index_jobs": await conn.fetchval('SELECT COUNT(*) FROM "IndexJob"'),
        }
    finally:
        await conn.close()

    return {
        "repo_status_counts": {row["status"]: row["n"] for row in status_rows},
        "repos": [dict(row) for row in repos],
        **counts,
    }


async def main() -> None:
    pg = await postgres_counts()

    completed = [r for r in pg["repos"] if r["status"] == "COMPLETED"]
    summary = {
        "repos_total": len(pg["repos"]),
        "repos_indexed_completed": len(completed),
        "files_in_completed_repos": sum(r["fileCount"] or 0 for r in completed),
        "chunks_in_completed_repos_postgres": sum(r["chunk_count"] or 0 for r in completed),
        "vectors_stored_pgvector": sum(r["stored_vectors"] for r in pg["repos"]),
    }

    path = save_result("data_metrics", {"summary": summary, "postgres": pg})

    print("Repos by status:", pg["repo_status_counts"])
    print(f"{'repo':45} {'status':10} {'files':>6} {'chunks(pg)':>10} {'vectors(pg)':>12}")
    for r in pg["repos"]:
        print(f"{r['fullName']:45} {r['status']:10} {r['fileCount'] or 0:>6} {r['chunk_count'] or 0:>10} {r['stored_vectors']:>12}")
    print()
    for key, value in summary.items():
        print(f"{key}: {value}")
    print(
        f"users={pg['users']} sessions={pg['chat_sessions']} messages={pg['messages']} "
        f"assistant_messages={pg['assistant_messages']} index_jobs={pg['index_jobs']}"
    )
    print(f"\nsaved -> {path}")


if __name__ == "__main__":
    asyncio.run(main())
