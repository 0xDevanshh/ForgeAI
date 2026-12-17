"""Shared setup for the metrics scripts.

Loads the monorepo root .env and puts apps/ai-service on sys.path, so every
script measures the real service code (app.services.*, app.graph.*) rather
than a copy of it.
"""

import json
import os
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[2]
AI_SERVICE = ROOT / "apps" / "ai-service"
RESULTS_DIR = Path(__file__).resolve().parent / "results"

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")
sys.path.insert(0, str(AI_SERVICE))

BENCH_REPO_FULL_NAME = "0xDevanshh/ForgeAI"
FORGEAI_CLONE_URL = "https://github.com/0xDevanshh/ForgeAI.git"
FORGEAI_BRANCH = "master"
FULL_CLONE = Path(__file__).resolve().parent / ".work" / "forgeai-full"


def configure_for_benchmark() -> None:
    """Call before importing anything from `app`.

    - Vectors live in Postgres (pgvector), so the scripts use DATABASE_URL
      from the root .env; set METRICS_DATABASE_URL to measure another
      database instead.
    - Disables LangSmith tracing so benchmark runs don't land in the
      production trace project.
    - Forces CPU embeddings: production installs CPU-only torch (see
      apps/ai-service/Dockerfile*), and Apple-silicon MPS would make
      embedding look faster than it is in production.
    """
    if os.environ.get("METRICS_DATABASE_URL"):
        os.environ["DATABASE_URL"] = os.environ["METRICS_DATABASE_URL"]
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    os.environ["LANGSMITH_TRACING"] = "false"

    # Import first: patching torch before transformers is imported breaks
    # transformers' own import. The device is only chosen when the model is
    # constructed (sentence_transformers.util.get_device_name), so patching
    # afterwards still takes effect.
    import sentence_transformers  # noqa: F401
    import torch

    torch.backends.mps.is_available = lambda: False  # type: ignore[assignment]


async def resolve_bench_repo_id() -> str:
    """The Repo row the benchmarks index into and search.

    CodeChunk rows must belong to a real Repo (foreign key), so this is the
    actual ForgeAI repo, found by name — bench_indexing.py therefore performs
    a real re-index of it. Set METRICS_REPO_ID to use a different repo.
    """
    if os.environ.get("METRICS_REPO_ID"):
        return os.environ["METRICS_REPO_ID"]
    import asyncpg

    conn = await asyncpg.connect(asyncpg_dsn())
    try:
        repo_id = await conn.fetchval('SELECT id FROM "Repo" WHERE "fullName" = $1 LIMIT 1', BENCH_REPO_FULL_NAME)
    finally:
        await conn.close()
    if repo_id is None:
        raise SystemExit(f"No Repo row named {BENCH_REPO_FULL_NAME}; add it in the app or set METRICS_REPO_ID.")
    return repo_id


def database_host() -> str:
    """Where the measurements ran against, without credentials."""
    return urlsplit(os.environ["DATABASE_URL"]).hostname or "unknown"


def machine_info() -> dict:
    import platform
    import subprocess

    def sysctl(key: str) -> str:
        try:
            return subprocess.run(["sysctl", "-n", key], capture_output=True, text=True).stdout.strip()
        except OSError:
            return "unknown"

    return {
        "platform": platform.platform(),
        "cpu": sysctl("machdep.cpu.brand_string"),
        "cpu_cores": os.cpu_count(),
        "memory_gb": round(int(sysctl("hw.memsize") or 0) / 1024**3, 1),
        "python": platform.python_version(),
    }


def asyncpg_dsn() -> str:
    """DATABASE_URL minus query params asyncpg doesn't understand (Neon's
    channel_binding); sslmode=require is kept as ssl."""
    url = os.environ["DATABASE_URL"]
    parts = urlsplit(url)
    params = [(k, v) for k, v in parse_qsl(parts.query) if k not in {"channel_binding"}]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(params), parts.fragment))


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile (no interpolation), so p95 is always a value
    that was actually observed."""
    ordered = sorted(values)
    rank = max(1, -(-len(ordered) * pct // 100))  # ceil
    return ordered[int(rank) - 1]


def summarize(values: list[float]) -> dict:
    return {
        "n": len(values),
        "median": statistics.median(values),
        "p95": percentile(values, 95),
        "min": min(values),
        "max": max(values),
    }


def save_result(name: str, payload: dict) -> Path:
    RESULTS_DIR.mkdir(exist_ok=True)
    payload = {"measured_at": datetime.now(timezone.utc).isoformat(), **payload}
    path = RESULTS_DIR / f"{name}.json"
    path.write_text(json.dumps(payload, indent=2, default=str))
    return path
