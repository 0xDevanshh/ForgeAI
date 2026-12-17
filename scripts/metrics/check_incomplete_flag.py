"""Offline check (no LLM calls): does the "may be incomplete" flag ever
reach the stream when the reviewer rejects every attempt?

builder.should_regenerate calls attach_incomplete_flag(state) once retries
are exhausted. should_regenerate is a conditional-edge (routing) function;
this runs the real graph with a fake LLM whose reviewer always rejects, and
reports what the stream actually delivers.

    .venv/bin/python check_incomplete_flag.py
"""

import asyncio

from _common import FULL_CLONE, configure_for_benchmark, resolve_bench_repo_id

configure_for_benchmark()

import _graph_runner  # noqa: E402
from app.agents import architecture_agent, planner, reviewer  # noqa: E402


class _Msg:
    def __init__(self, content: str):
        self.content = content


class FakeLLM:
    def __init__(self, schema=None):
        self.schema = schema

    def with_structured_output(self, schema, **_kwargs):
        return FakeLLM(schema)

    async def ainvoke(self, _messages):
        if self.schema is planner.IntentClassification:
            return self.schema(intent="architecture", confidence=0.99, reasoning="fake")
        if self.schema is reviewer.ReviewVerdict:
            return self.schema(approved=False, grounding_issues=["fake issue"], missing_info=[], confidence=0.9)
        return _Msg("fake answer")


async def main() -> None:
    for module in (planner, reviewer, architecture_agent):
        module.get_llm = lambda _name: FakeLLM()
    _graph_runner.use_local_git_for_commits(FULL_CLONE)

    r = await _graph_runner.run_query("How does refresh token rotation work?", await resolve_bench_repo_id())
    print("node sequence:      ", [n["node"] for n in r["nodes"]])
    print("reviewer verdicts:  ", [v["approved"] for v in r["reviewer_verdicts"]])
    print("regeneration_count: ", r["regeneration_count"])
    print("flag reached stream:", r["final_response_was_flagged_dict"])
    print("error:              ", r["error"])


if __name__ == "__main__":
    asyncio.run(main())
