# Metrics: benchmarks and evals

Scripts that measure this project with its own code: they import the real
`apps/ai-service/app` modules and run the same functions production runs. Each
writes a JSON file to `results/`, holding the raw per-run data and the machine
it ran on.

## Setup (once)

```bash
cd scripts/metrics
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -r ../../apps/ai-service/requirements.txt
git clone https://github.com/0xDevanshh/ForgeAI.git .work/forgeai-full   # commit history for bug/PR agents + citation checks
./start_qdrant.sh        # leave running in its own terminal
```

The scripts read the root `.env`. The LLM scripts need a valid `GROQ_API_KEY` there.

## Run

```bash
./run_all.sh            # everything
./run_all.sh --no-llm   # skip the two scripts that call the LLM (Groq)
```

| Script | Measures | Calls LLM | Writes to |
|---|---|---|---|
| `data_metrics.py` | Repos, files and chunks in Postgres; vectors in Qdrant | no | nothing (read-only) |
| `bench_indexing.py` | Clone → parse/chunk → embed → upsert, timed per stage | no | local Qdrant |
| `bench_search.py` | Qdrant-only search, query embedding, and full `search_codebase` latency | no | nothing |
| `eval_retrieval.py` | File-level and symbol-level hit@5 / hit@8 on `eval_set.json` | no | nothing |
| `check_incomplete_flag.py` | Whether the "may be incomplete" flag reaches the stream (uses a fake LLM) | no | nothing |
| `bench_e2e.py` | Question → final answer latency through the full graph, plus time per node | yes | nothing |
| `eval_agents.py` | Routing accuracy, citation validity, reviewer reject/fix rates | yes | nothing |

## What is (and isn't) measured

- **Qdrant**: a local Qdrant 1.9.7 server on this machine. Search latency is over loopback, not the network hop to Qdrant Cloud. Point the scripts at another server with `METRICS_QDRANT_URL` / `METRICS_QDRANT_API_KEY`.
- **Embeddings** run on CPU (production installs CPU-only torch). Apple-silicon GPU (MPS) is turned off on purpose.
- **LangSmith tracing** is off for benchmark runs.
- **End-to-end** means the ai-service graph only. It excludes the browser → Node hop, Node's Postgres writes and the Socket.IO relay.
- **Commit history** for the bug/PR agents comes from the local clone, standing in for node-backend's GitHub proxy with the same semantics (see `_graph_runner.py`).
- **Reviewer "fixed"** means the reviewer itself later approved the revision. It is the reviewer's judgement, not an independent grade.
- **Citations** (`_citations.py`) count path-like tokens containing a `/`. Bare filenames are not counted. A line citation is "grounded" when it is in range and overlaps a chunk the agent actually retrieved.
- `eval_set.json` ground truth was written by hand from the source at commit `beeb4f0`.
