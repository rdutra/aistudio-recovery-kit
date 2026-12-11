#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STATE="$ROOT/.studio"
PORT="${AISTUDIO_PORT:-8420}"
PY="$ROOT/web/backend/.venv/bin/python"
PIDFILE="$STATE/web.pid"
URL="http://127.0.0.1:$PORT"
[[ "$PORT" =~ ^[0-9]{4,5}$ ]] && (( 10#$PORT >= 1024 && 10#$PORT <= 65535 )) || { echo "Invalid AISTUDIO_PORT" >&2; exit 2; }
owned_pid() {
  [[ -f "$PIDFILE" ]] || return 1
  local pid cmd
  pid="$(cat "$PIDFILE")"
  [[ "$pid" =~ ^[0-9]+$ ]] || return 1
  cmd="$(ps -p "$pid" -o command= 2>/dev/null)" || return 1
  [[ "$cmd" == *"uvicorn app:app"* && "$cmd" == *"$ROOT/web/backend"* ]] || return 1
  printf '%s\n' "$pid"
}
case "${1:-status}" in
  worker-start|worker-stop|worker-status|worker-logs) exec "$ROOT/studio-worker.sh" "${1#worker-}" ;;
  start)
    if pid="$(owned_pid)"; then echo "AIStudio already running (PID $pid); $URL"; "$ROOT/studio-worker.sh" start; exit 0; fi
    [[ -x "$PY" && -f "$ROOT/web/frontend/dist/index.html" ]] || { echo "Run ./install.sh --web-only first." >&2; exit 1; }
    if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then echo "Port $PORT already in use." >&2; exit 1; fi
    mkdir -p "$STATE"
    chmod 700 "$STATE"
    cd "$ROOT"
    AISTUDIO_STATE_DIR="$STATE" nohup "$PY" -m uvicorn app:app --app-dir "$ROOT/web/backend" --host 127.0.0.1 --port "$PORT" > "$STATE/web.log" 2>&1 < /dev/null &
    pid=$!
    echo "$pid" > "$PIDFILE"
    for _ in {1..30}; do
      if curl -fsS --max-time 1 "$URL/api/projects" >/dev/null 2>&1; then echo "AIStudio running at $URL (PID $pid)"; "$ROOT/studio-worker.sh" start; exit 0; fi
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.3
    done
    echo "Server did not become ready; inspect $STATE/web.log" >&2
    exit 1
    ;;
  stop)
    if pid="$(owned_pid)"; then
      kill -TERM "$pid"
      for _ in {1..30}; do
        if ! owned_pid >/dev/null; then break; fi
        sleep 0.2
      done
      if owned_pid >/dev/null; then echo "Server has not stopped; inspect $STATE/web.log" >&2; exit 1; fi
      rm -f "$PIDFILE"
      echo "AIStudio web stopped (generation engines and render jobs unchanged)."
    else
      echo "No owned AIStudio web process running."
    fi
    ;;
  status)
    if pid="$(owned_pid)"; then
      echo "AIStudio web process running (PID $pid). Configured URL: $URL"
      curl -fsS --max-time 2 "$URL/api/projects" >/dev/null && echo "API reachable" || { echo "API unavailable at configured URL"; exit 1; }
    else echo "AIStudio web is stopped"; exit 1; fi
    ;;
  logs) [[ -f "$STATE/web.log" ]] && tail -n 100 "$STATE/web.log" || echo "No web log yet" ;;
  open) open "$URL" ;;
  *) echo "Usage: ./studio.sh {start|stop|status|logs|open|worker-start|worker-stop|worker-status|worker-logs}" >&2; exit 2 ;;
esac
