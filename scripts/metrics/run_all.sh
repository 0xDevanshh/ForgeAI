#!/usr/bin/env bash
# Reruns every benchmark/eval in order. Assumes setup from README.md is done.
# Uses DATABASE_URL from the root .env (METRICS_DATABASE_URL overrides it).
#   ./run_all.sh            everything
#   ./run_all.sh --no-llm   skip the two scripts that call the Claude API
set -euo pipefail
cd "$(dirname "$0")"
PY=.venv/bin/python

$PY data_metrics.py
$PY bench_indexing.py --runs 10   # re-indexes ForgeAI; the scripts below search that index
$PY bench_search.py --repeats 20
$PY eval_retrieval.py
$PY check_incomplete_flag.py

if [[ "${1:-}" != "--no-llm" ]]; then
  $PY bench_e2e.py --runs 15
  $PY eval_agents.py
fi
