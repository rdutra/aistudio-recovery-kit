#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
for command in uv npm node; do
  command -v "$command" >/dev/null || { echo "Missing $command; run ./install.sh or install the prerequisite." >&2; exit 1; }
done
if [[ ! -x "$ROOT/web/backend/.venv/bin/python" ]]; then
  uv venv --python 3.12 "$ROOT/web/backend/.venv"
fi
uv pip sync --python "$ROOT/web/backend/.venv/bin/python" "$ROOT/web/backend/requirements.lock"
(cd "$ROOT/web/frontend" && npm ci --no-audit --no-fund && npm run build)
echo "AIStudio web installed. Start it with ./studio.sh start"
