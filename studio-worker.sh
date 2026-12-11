#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STATE="$ROOT/.studio"
PIDFILE="$STATE/worker.pid"
PY="$ROOT/web/backend/.venv/bin/python"
owned() {
  [[ -f "$PIDFILE" ]] || return 1
  local pid cmd
  pid="$(cat "$PIDFILE")"
  [[ "$pid" =~ ^[0-9]+$ ]] || return 1
  cmd="$(ps -p "$pid" -o command= 2>/dev/null)" || return 1
  [[ "$cmd" == *"$ROOT/web/backend/studio_worker.py"* ]] || return 1
  printf '%s\n' "$pid"
}
case "${1:-status}" in
  start)
    if pid="$(owned)"; then echo "Studio worker running (PID $pid)"; exit 0; fi
    [[ -x "$PY" ]] || { echo "Run ./install.sh --web-only first." >&2; exit 1; }
    mkdir -p "$STATE"; chmod 700 "$STATE"
    cd "$ROOT"
    AISTUDIO_STATE_DIR="$STATE" nohup "$PY" "$ROOT/web/backend/studio_worker.py" >> "$STATE/worker.log" 2>&1 < /dev/null &
    pid=$!; echo "$pid" > "$PIDFILE"; sleep 1
    if owned >/dev/null; then echo "Studio worker started (PID $pid)"; else echo "Worker did not start; inspect $STATE/worker.log" >&2; exit 1; fi
    ;;
  stop)
    if pid="$(owned)"; then
      kill -TERM "$pid"
      echo "Worker stop requested. Any active attempt will drain safely before exit. Use worker-status to inspect."
    else echo "No studio worker running."; fi
    ;;
  status)
    if pid="$(owned)"; then echo "Studio worker running (PID $pid)"; else echo "Studio worker stopped"; exit 1; fi
    ;;
  logs) [[ -f "$STATE/worker.log" ]] && tail -n 100 "$STATE/worker.log" || echo "No worker log yet" ;;
  *) echo "Usage: studio-worker.sh {start|stop|status|logs}" >&2; exit 2 ;;
esac
