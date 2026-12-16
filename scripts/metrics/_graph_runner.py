"""Runs one question through the real LangGraph graph (app.graph.builder) the
way query_routes.py does — graph.astream(..., stream_mode="updates") — and
records what happened: per-node timings, the routed intent, every reviewer
verdict, the final answer, and the GitHub context the agents received.

GitHub context: in production the bug/PR agents fetch commits through
node-backend (GET /internal/repos/:id/commits...), which isn't running here.
use_local_git_for_commits() swaps those three calls for equivalents backed by
a full local clone of the same repo, mirroring node-backend's semantics
(github.service.ts): per-path listCommits, dedupe, newest first, top `limit`;
a path GitHub can't match (e.g. an absolute /tmp/... path) yields no commits.
"""

import asyncio
import subprocess
import time
from pathlib import Path

from app.agents import bug_investigation_agent, pr_summary_agent
from app.graph.builder import build_graph
from app.tools.github_context import MAX_DIFF_CHARS

GIT_FIELD_SEP = "\x1f"


def _git(clone: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(clone), *args], capture_output=True, text=True, check=True).stdout


def use_local_git_for_commits(clone: Path) -> None:
    def commit_dict(sha: str) -> dict:
        fmt = GIT_FIELD_SEP.join(["%H", "%s", "%an", "%aI"])
        full, message, author, date = _git(clone, "show", "-s", f"--format={fmt}", sha).strip().split(GIT_FIELD_SEP)
        files = [f for f in _git(clone, "show", "--name-only", "--format=", sha).splitlines() if f]
        return {"sha": full, "message": message, "author": author, "date": date, "files_changed": files}

    async def fetch_recent_commits(repo_id: str, file_paths: list[str], limit: int = 10) -> list[dict]:
        seen: dict[str, str] = {}
        for path in file_paths or [None]:
            args = ["log", f"-n{limit}", "--format=%H %aI"]
            if path is not None:
                # GitHub's ?path= only matches repo-relative paths; anything else
                # (the absolute /tmp/repo-clones/... paths chunks carry) matches
                # nothing there, so it must match nothing here too.
                if path.startswith("/") or not (clone / path).exists():
                    continue
                args += ["--", path]
            for line in _git(clone, *args).splitlines():
                sha, date = line.split(" ", 1)
                seen[sha] = date
        top = sorted(seen.items(), key=lambda kv: kv[1], reverse=True)[:limit]
        return [commit_dict(sha) for sha, _ in top]

    async def fetch_commit_metadata(repo_id: str, sha: str) -> dict:
        return commit_dict(sha)

    async def fetch_commit_diff(repo_id: str, sha: str) -> str:
        diff = _git(clone, "show", "--format=", sha)
        if len(diff) <= MAX_DIFF_CHARS:
            return diff
        return diff[:MAX_DIFF_CHARS] + f"\n\n[diff truncated — exceeded {MAX_DIFF_CHARS} characters]"

    # The agents import these names directly, so patch them where they're used.
    bug_investigation_agent.fetch_recent_commits = fetch_recent_commits
    pr_summary_agent.fetch_recent_commits = fetch_recent_commits
    pr_summary_agent.fetch_commit_metadata = fetch_commit_metadata
    pr_summary_agent.fetch_commit_diff = fetch_commit_diff


async def run_query(query: str, repo_id: str, timeout_s: float = 600) -> dict:
    """Same initial state and stream mode as app/routers/query_routes.py."""
    graph = build_graph()
    state = {
        "query": query, "repo_id": repo_id, "chat_history": [], "intent": None,
        "retrieved_chunks": None, "github_context": None, "generated_response": None,
        "reviewer_verdict": None, "regeneration_count": 0,
    }

    record: dict = {
        "query": query, "intent": None, "nodes": [], "reviewer_verdicts": [], "final_response": None,
        "final_response_was_flagged_dict": False, "regeneration_count": 0, "github_commits_seen": None,
        "retrieved_files": None, "error": None,
    }
    started = last = time.perf_counter()

    async def consume() -> None:
        nonlocal last
        async for event in graph.astream(state, stream_mode="updates"):
            now = time.perf_counter()
            node, data = next(iter(event.items()))
            record["nodes"].append({"node": node, "seconds": now - last})
            last = now
            data = data or {}
            if data.get("intent"):
                record["intent"] = data["intent"]
            if "generated_response" in data and data["generated_response"] is not None:
                response = data["generated_response"]
                if isinstance(response, dict):  # attach_incomplete_flag's shape
                    record["final_response_was_flagged_dict"] = True
                    response = response.get("response")
                record["final_response"] = response
            if node == "reviewer" and data.get("reviewer_verdict"):
                v = data["reviewer_verdict"]
                record["reviewer_verdicts"].append(
                    {"approved": v["approved"], "grounding_issues": v["grounding_issues"], "missing_info": v["missing_info"]}
                )
            if "regeneration_count" in data:
                record["regeneration_count"] = data["regeneration_count"]
            gh = data.get("github_context")
            if gh is not None and "commits" in gh:
                record["github_commits_seen"] = len(gh["commits"])
            if data.get("retrieved_chunks") is not None:
                record["retrieved_files"] = sorted({c["file_path"] for c in data["retrieved_chunks"]})
                record["retrieved_spans"] = [
                    [c["file_path"], c["start_line"], c["end_line"]] for c in data["retrieved_chunks"]
                ]

    try:
        await asyncio.wait_for(consume(), timeout=timeout_s)
    except Exception as exc:  # recorded, not raised: one failure shouldn't end the run
        record["error"] = f"{type(exc).__name__}: {exc}"[:500]
    record["total_seconds"] = time.perf_counter() - started
    return record
