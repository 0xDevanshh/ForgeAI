"""Read-only counts of what is actually stored: repos, files, chunks (Postgres)
and vectors (Qdrant). Writes nothing to either store.

    .venv/bin/python data_metrics.py
"""

import asyncio
import os

import asyncpg
from qdrant_client import AsyncQdrantClient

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
                     ORDER BY j."completedAt" DESC LIMIT 1) AS chunk_count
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


async def qdrant_counts() -> dict:
    client = AsyncQdrantClient(url=os.environ["QDRANT_URL"], api_key=os.environ.get("QDRANT_API_KEY") or None)
    try:
        collections = (await client.get_collections()).collections
        per_collection = {}
        for collection in collections:
            per_collection[collection.name] = (await client.count(collection.name, exact=True)).count
    finally:
        await client.close()
    return per_collection


async def main() -> None:
    pg = await postgres_counts()
    try:
        vectors = await qdrant_counts()
    except Exception as exc:  # report it rather than lose the Postgres numbers
        print(f"!! Qdrant unreachable ({type(exc).__name__}: {exc!r:.120}) — vector counts unavailable\n")
        vectors = {}

    completed = [r for r in pg["repos"] if r["status"] == "COMPLETED"]
    for repo in pg["repos"]:
        repo["qdrant_vectors"] = vectors.get(f"repo_{repo['id']}")

    summary = {
        "repos_total": len(pg["repos"]),
        "repos_indexed_completed": len(completed),
        "files_in_completed_repos": sum(r["fileCount"] or 0 for r in completed),
        "chunks_in_completed_repos_postgres": sum(r["chunk_count"] or 0 for r in completed),
        "vectors_in_qdrant_repo_collections": sum(v for name, v in vectors.items() if name.startswith("repo_")),
        "qdrant_collections": vectors,
    }

    path = save_result("data_metrics", {"summary": summary, "postgres": pg})

    print("Repos by status:", pg["repo_status_counts"])
    print(f"{'repo':45} {'status':10} {'files':>6} {'chunks(pg)':>10} {'vectors(qdrant)':>15}")
    for r in pg["repos"]:
        print(f"{r['fullName']:45} {r['status']:10} {r['fileCount'] or 0:>6} {r['chunk_count'] or 0:>10} {r['qdrant_vectors'] or 0:>15}")
    print()
    for key, value in summary.items():
        if key != "qdrant_collections":
            print(f"{key}: {value}")
    print(
        f"users={pg['users']} sessions={pg['chat_sessions']} messages={pg['messages']} "
        f"assistant_messages={pg['assistant_messages']} index_jobs={pg['index_jobs']}"
    )
    print(f"\nsaved -> {path}")


if __name__ == "__main__":
    asyncio.run(main())
