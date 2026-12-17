"""Answer-quality eval over eval_set.json, through the real graph.

Per question it records the routed intent, every reviewer verdict, the final
answer, and checks the answer's citations (see _citations.py). Reports:

  - planner routing accuracy (routed intent == expected intent)
  - % answers with >=1 citation resolving to a real repo file
  - % answers with >=1 in-range file:line citation, and % where that line
    range overlaps a chunk the agent actually retrieved ("grounded")
  - citation precision: resolved path tokens / all path tokens
  - reviewer: % rejected at least once; of those, % later approved by the
    reviewer ("fixed" = the reviewer's own judgement, not an independent one);
    % still unapproved after the retry cap
  - whether the "may be incomplete" flag ever reached the stream
  - bug-investigation answers that received any commit history
  - latency across all questions

Calls the Groq API (GROQ_API_KEY in the root .env).

    .venv/bin/python eval_agents.py [--only A1,B2]
"""

import argparse
import asyncio
import json
import subprocess
from pathlib import Path

from _common import FULL_CLONE, configure_for_benchmark, resolve_bench_repo_id, save_result, summarize

configure_for_benchmark()

from _citations import RepoIndex, check_answer  # noqa: E402
from _graph_runner import run_query, use_local_git_for_commits  # noqa: E402
from app.config import agent_models  # noqa: E402


def pct(part: int, whole: int) -> str:
    return f"{part}/{whole} = {part / whole:.1%}" if whole else "n/a (0)"


async def main(only: set[str] | None) -> None:
    use_local_git_for_commits(FULL_CLONE)
    repo_id = await resolve_bench_repo_id()
    eval_set = json.loads((Path(__file__).parent / "eval_set.json").read_text())
    questions = [q for q in eval_set["questions"] if not only or q["id"] in only]
    tracked = subprocess.run(["git", "-C", str(FULL_CLONE), "ls-files"], capture_output=True, text=True, check=True).stdout.splitlines()
    repo = RepoIndex(FULL_CLONE, tracked)

    rows = []
    for q in questions:
        r = await run_query(q["query"], repo_id)
        cites = check_answer(r["final_response"] or "", repo, r.get("retrieved_spans"))
        verdicts = [v["approved"] for v in r["reviewer_verdicts"]]
        row = {
            "id": q["id"], "expected_intent": q["intent"], **r, "citation_check": cites,
            "routed_correctly": r["intent"] == q["intent"],
            "reviewed": bool(verdicts),
            "rejected_at_least_once": any(v is False for v in verdicts),
            "eventually_approved": bool(verdicts) and verdicts[-1] is True,
        }
        rows.append(row)
        print(
            f"{q['id']:4} {r['total_seconds']:6.1f}s intent={r['intent']}{'' if row['routed_correctly'] else ' (WRONG)'} "
            f"verdicts={verdicts} cites(file/line/grounded)={int(cites['has_valid_file_citation'])}/"
            f"{int(cites['has_valid_line_citation'])}/{int(cites['has_grounded_line_citation'])} "
            f"{('ERROR ' + r['error']) if r['error'] else ''}"
        )
        if r["error"] and len(rows) == 1 and "authentication" in r["error"].lower():
            print("Groq API rejected the key; stopping.")
            return

    ok = [r for r in rows if not r["error"] and r["final_response"]]
    reviewed = [r for r in ok if r["reviewed"]]
    rejected = [r for r in reviewed if r["rejected_at_least_once"]]
    bug_rows = [r for r in ok if r["intent"] == "bug_investigation"]
    path_tokens = sum(r["citation_check"]["n_path_tokens"] for r in ok)
    resolved = sum(r["citation_check"]["n_resolved"] for r in ok)

    summary = {
        "models": agent_models.model_dump(),
        "questions": len(rows), "answered": len(ok), "errors": len(rows) - len(ok),
        "routing_accuracy": [sum(r["routed_correctly"] for r in rows), len(rows)],
        "answers_with_valid_file_citation": [sum(r["citation_check"]["has_valid_file_citation"] for r in ok), len(ok)],
        "answers_with_in_range_line_citation": [sum(r["citation_check"]["has_valid_line_citation"] for r in ok), len(ok)],
        "answers_with_grounded_line_citation": [sum(r["citation_check"]["has_grounded_line_citation"] for r in ok), len(ok)],
        "citation_precision": [resolved, path_tokens],
        "reviewed_answers": len(reviewed),
        "first_pass_approved": [sum(1 for r in reviewed if r["reviewer_verdicts"][0]["approved"]), len(reviewed)],
        "rejected_at_least_once": [len(rejected), len(reviewed)],
        "rejected_then_approved": [sum(r["eventually_approved"] for r in rejected), len(rejected)],
        "unapproved_after_retry_cap": [sum(not r["eventually_approved"] for r in reviewed), len(reviewed)],
        "incomplete_flag_reached_stream": sum(r["final_response_was_flagged_dict"] for r in ok),
        "bug_answers_with_commit_history": [sum((r["github_commits_seen"] or 0) > 0 for r in bug_rows), len(bug_rows)],
        "latency_all_questions_s": summarize([r["total_seconds"] for r in ok]) if ok else None,
    }
    path = save_result("eval_agents", {"summary": summary, "rows": rows})

    print()
    for key, value in summary.items():
        if isinstance(value, list) and len(value) == 2 and all(isinstance(x, int) for x in value):
            print(f"{key:38} {pct(*value)}")
        elif isinstance(value, dict) and "median" in value:
            print(f"{key:38} median={value['median']:.1f}s p95={value['p95']:.1f}s (n={value['n']})")
        elif key != "models":
            print(f"{key:38} {value}")
    print(f"saved -> {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="comma-separated question ids")
    args = parser.parse_args()
    asyncio.run(main(set(args.only.split(",")) if args.only else None))
