#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "$0")" && pwd)"
REPO_ROOT="$(cd -- "$ROOT/../.." && pwd)"
OUT="$(mkdir -p "${1:-$ROOT/dist}" && cd "${1:-$ROOT/dist}" && pwd)"
VERSION="0.1.3"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

mkdir -p "$WORK/package/wheels" "$OUT"
for PYTHON_VERSION in 3.11 3.12; do
  PYTHON_ABI="cp${PYTHON_VERSION/./}"
  "$ROOT/../../venv/bin/pip" download \
    --only-binary=:all: --dest "$WORK/package/wheels" \
    --python-version "$PYTHON_VERSION" --implementation cp \
    --abi "$PYTHON_ABI" --abi abi3 --abi none \
    'cryptography==50.0.2'
done
install -m 0755 "$ROOT/install.sh" "$WORK/package/install.sh"
install -m 0755 "$ROOT/o3central_agent.py" "$WORK/package/o3central_agent.py"
install -m 0755 "$ROOT/o3central_gateway.py" "$WORK/package/o3central_gateway.py"
install -m 0644 "$ROOT/o3central-agent.service" "$WORK/package/o3central-agent.service"
install -m 0644 "$ROOT/o3central-gateway.service" "$WORK/package/o3central-gateway.service"
install -m 0755 "$ROOT/install-gateway.sh" "$WORK/package/install-gateway.sh"
install -m 0644 "$ROOT/README.md" "$WORK/package/README.md"
cp "$ROOT/../../VERSION" "$WORK/package/VERSION" 2>/dev/null || printf '%s\n' "$VERSION" > "$WORK/package/VERSION"

(
  cd "$WORK/package"
  find . -type f ! -name manifest.json ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS
  O3CENTRAL_REPO_ROOT="$REPO_ROOT" python3 - "$VERSION" > manifest.json <<'PY'
import hashlib
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone

version = sys.argv[1]
source_commit = subprocess.run(["git", "-C", os.environ["O3CENTRAL_REPO_ROOT"], "rev-parse", "HEAD"],
                               text=True, capture_output=True, check=False).stdout.strip() or "unknown"
source_dirty = bool(subprocess.run(["git", "-C", os.environ["O3CENTRAL_REPO_ROOT"], "status", "--porcelain"],
                                   text=True, capture_output=True, check=False).stdout.strip())
with open("SHA256SUMS", encoding="utf-8") as stream:
    files = [line.rstrip("\n").split("  ", 1)[1].removeprefix("./") for line in stream]
manifest = {
    "name": "o3central-agent-linux",
    "version": version,
    "platform": "linux",
    "architecture": platform.machine(),
    "protocol_min": 1,
    "protocol_max": 1,
    "status": "CANDIDATO",
    "built_at": datetime.now(timezone.utc).isoformat(),
    "source_commit": source_commit,
    "source_dirty": source_dirty,
    "files": files,
}
print(json.dumps(manifest, indent=2, sort_keys=True))
PY
  tar -czf "$OUT/o3central-agent-linux-$VERSION-$(uname -m).tar.gz" .
)
sha256sum "$OUT"/o3central-agent-linux-*.tar.gz
