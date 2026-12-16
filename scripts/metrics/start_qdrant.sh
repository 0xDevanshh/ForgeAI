#!/usr/bin/env bash
# Starts the local Qdrant server the benchmarks use (official v1.9.7 binary,
# matching the pinned qdrant-client 1.9.1). Downloads it on first run.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p .qdrant
if [[ ! -x .qdrant/qdrant ]]; then
  .venv/bin/python - <<'EOF'
import io, platform, tarfile, httpx
arch = "aarch64" if platform.machine() == "arm64" else "x86_64"
url = f"https://github.com/qdrant/qdrant/releases/download/v1.9.7/qdrant-{arch}-apple-darwin.tar.gz"
r = httpx.get(url, follow_redirects=True, timeout=300); r.raise_for_status()
tarfile.open(fileobj=io.BytesIO(r.content)).extractall(".qdrant")
EOF
  xattr -d com.apple.quarantine .qdrant/qdrant 2>/dev/null || true
fi
cd .qdrant
QDRANT__STORAGE__STORAGE_PATH=./storage QDRANT__SERVICE__HTTP_PORT=6333 \
  QDRANT__SERVICE__GRPC_PORT=6334 QDRANT__TELEMETRY_DISABLED=true exec ./qdrant
