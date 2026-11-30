#!/usr/bin/env bash
# Local start/stop for PostgreSQL 18 (Homebrew), FastAPI and Vite. macOS, no Docker.
#
#   scripts/dev.sh start [--reload]   start whatever is not already running, then health-check
#   scripts/dev.sh stop [--db]        stop FastAPI and Vite started by this script (--db: also PostgreSQL)
#   scripts/dev.sh restart [--reload] stop, then start
#   scripts/dev.sh status             one line per component, exit 1 if anything is down
#   scripts/dev.sh logs [backend|frontend]
#   scripts/dev.sh backup             owner-only pg_dump of the application database into backups/
#
# Processes run detached (new session), so they survive closing the terminal.
# PIDs and logs live in .run/ (Git-ignored). This script never reads or prints backend/.env.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN="$ROOT/.run"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"
PY="$BACKEND/.venv/bin/python"
PG_FORMULA="postgresql@18"
PG_BIN="/opt/homebrew/opt/$PG_FORMULA/bin"
PG_PORT=5433
API="http://127.0.0.1:8000"
WEB="http://127.0.0.1:5173"

if [ -t 1 ]; then OK=$'\033[32m✓\033[0m'; BAD=$'\033[31m✗\033[0m'; WARN=$'\033[33m!\033[0m'; else OK='OK'; BAD='FAIL'; WARN='WARN'; fi
say()  { printf '%s %s\n' "$1" "$2"; }
die()  { say "$BAD" "$1"; [ $# -gt 1 ] && printf '    %s\n' "${@:2}"; exit 1; }

http_code() { curl -s -o /dev/null -m 3 -w '%{http_code}' "$1" 2>/dev/null || true; }
listener()  { lsof -nP -iTCP:"$1" -sTCP:LISTEN -t 2>/dev/null | head -1; }
managed()   { local f="$RUN/$1.pid"; [ -f "$f" ] && kill -0 "$(cat "$f")" 2>/dev/null; }

node_path() {
  # Prefer the project-local Node 22 toolchain when present (see README), else the system node.
  local local_node="$FRONTEND/.tools/node_modules/node/bin"
  [ -x "$local_node/node" ] && PATH="$local_node:$FRONTEND/.tools/node_modules/.bin:$PATH"
  command -v node >/dev/null || die "Node.js not found." "Install Node.js 22.12+ or 24+, then run: cd frontend && npm ci"
  local major; major="$(node -p 'process.versions.node.split(".")[0]')"
  [ "$major" -ge 22 ] || die "Node.js $major is too old." "Vite needs Node.js 22.12+ or 24+."
  export PATH
}

detach() {  # detach <name> <dir> <cmd...>: new session, stdin closed, output to .run/<name>.log
  local name="$1" dir="$2"; shift 2
  mkdir -p "$RUN"; chmod 700 "$RUN"
  ( cd "$dir" && exec "$PY" -c 'import os,sys; os.setsid(); os.execvp(sys.argv[1], sys.argv[1:])' "$@" \
      </dev/null >>"$RUN/$name.log" 2>&1 ) &
  echo $! >"$RUN/$name.pid"
}

wait_for() {  # wait_for <url> <seconds> <expected code>
  local i
  for ((i = 0; i < $2 * 2; i++)); do [ "$(http_code "$1")" = "$3" ] && return 0; sleep 0.5; done
  return 1
}

# ---------------------------------------------------------------- PostgreSQL
pg_ready() { "$PG_BIN/pg_isready" -q -h 127.0.0.1 -p "$PG_PORT" 2>/dev/null; }

start_db() {
  [ -x "$PG_BIN/pg_isready" ] || die "PostgreSQL 18 is not installed at $PG_BIN." "Install with: brew install $PG_FORMULA (then provision the database as described in README)."
  if pg_ready; then say "$OK" "PostgreSQL 18 ready on 127.0.0.1:$PG_PORT"; return; fi
  command -v brew >/dev/null || die "PostgreSQL is not running and Homebrew is unavailable to start it."
  say "…" "Starting PostgreSQL 18 (brew services start $PG_FORMULA)"
  brew services start "$PG_FORMULA" >/dev/null 2>&1 || die "brew services could not start $PG_FORMULA." "Check: brew services list; tail /opt/homebrew/var/log/$PG_FORMULA.log"
  local i; for ((i = 0; i < 40; i++)); do pg_ready && break; sleep 0.5; done
  pg_ready || die "PostgreSQL did not accept connections on port $PG_PORT within 20s." "Check: tail /opt/homebrew/var/log/$PG_FORMULA.log"
  say "$OK" "PostgreSQL 18 ready on 127.0.0.1:$PG_PORT"
}

# ---------------------------------------------------------------- FastAPI
start_backend() {
  local reload="$1"
  [ -x "$PY" ] || die "backend/.venv is missing." "Run: cd backend && python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt"
  [ -f "$BACKEND/.env" ] || die "backend/.env is missing." "Copy backend/.env.example to backend/.env and enter DATABASE_URL (never commit it)."
  if [ -n "$(listener 8000)" ]; then
    if [ "$(http_code "$API/health")" = 200 ]; then
      managed backend && say "$OK" "FastAPI already running (managed, PID $(cat "$RUN/backend.pid"))" \
                      || say "$WARN" "FastAPI already running on :8000 but not started by this script (PID $(listener 8000)); leaving it alone"
      check_ready; return
    fi
    die "Port 8000 is in use by another program (PID $(listener 8000))." "Stop it, or run: lsof -nP -iTCP:8000 -sTCP:LISTEN"
  fi
  mkdir -p "$RUN"; chmod 700 "$RUN"; : >"$RUN/backend.log"; chmod 600 "$RUN/backend.log"
  local args=(-B -m uvicorn main:app --host 127.0.0.1 --port 8000)
  [ "$reload" = 1 ] && args+=(--reload)
  detach backend "$BACKEND" "$PY" "${args[@]}"
  if ! wait_for "$API/health" 30 200; then
    say "$BAD" "FastAPI did not become healthy within 30s. Last log lines (.run/backend.log):"
    tail -n 20 "$RUN/backend.log" | sed 's/^/    /'
    exit 1
  fi
  say "$OK" "FastAPI healthy at $API (PID $(cat "$RUN/backend.pid")$([ "$reload" = 1 ] && echo ', auto-reload'))"
  check_ready
}

check_ready() {
  local body; body="$(curl -s -m 8 "$API/health/ready" 2>/dev/null || true)"
  case "$body" in
    *'"status":"ready"'*) say "$OK" "Database reachable and schema current (/health/ready)" ;;
    *migration_required*) say "$WARN" "Database reachable but a migration is pending. Review it, then (with approval): cd backend && .venv/bin/python -m alembic upgrade head" ;;
    *unavailable*)        say "$WARN" "FastAPI cannot reach PostgreSQL. Check DATABASE_URL in backend/.env and: scripts/dev.sh status" ;;
    *)                    say "$WARN" "Readiness check unavailable (older backend or timeout)." ;;
  esac
}

# ---------------------------------------------------------------- Vite
start_frontend() {
  [ -d "$FRONTEND/node_modules" ] || die "frontend/node_modules is missing." "Run: cd frontend && npm ci"
  node_path
  if [ -n "$(listener 5173)" ]; then
    if [ "$(http_code "$WEB/")" = 200 ]; then
      managed frontend && say "$OK" "Vite already running (managed, PID $(cat "$RUN/frontend.pid"))" \
                       || say "$WARN" "Vite already running on :5173 but not started by this script (PID $(listener 5173)); leaving it alone"
      return
    fi
    die "Port 5173 is in use by another program (PID $(listener 5173))."
  fi
  mkdir -p "$RUN"; chmod 700 "$RUN"; : >"$RUN/frontend.log"; chmod 600 "$RUN/frontend.log"
  detach frontend "$FRONTEND" npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
  if ! wait_for "$WEB/" 30 200; then
    say "$BAD" "Vite did not respond within 30s. Last log lines (.run/frontend.log):"
    tail -n 20 "$RUN/frontend.log" | sed 's/^/    /'
    exit 1
  fi
  say "$OK" "Vite serving $WEB (PID $(cat "$RUN/frontend.pid"))"
  [ "$(http_code "$WEB/health")" = 200 ] && say "$OK" "Vite → FastAPI proxy working" || say "$WARN" "Vite is up but cannot reach FastAPI through /health"
}

# ---------------------------------------------------------------- stop / status
stop_one() {  # stop_one <name> <port>
  local f="$RUN/$1.pid" pid
  if ! managed "$1"; then
    rm -f "$f"
    [ -n "$(listener "$2")" ] && say "$WARN" "$1 on :$2 was not started by this script (PID $(listener "$2")); stop it in its own terminal (Ctrl+C) or: kill $(listener "$2")" \
                            || say "$OK" "$1 not running"
    return
  fi
  pid="$(cat "$f")"
  kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null  # whole session group (reloader/npm children)
  local i; for ((i = 0; i < 20; i++)); do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
  kill -0 "$pid" 2>/dev/null && { kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null; }
  rm -f "$f"; say "$OK" "Stopped $1 (PID $pid)"
}

status() {
  local rc=0 body
  pg_ready && say "$OK" "PostgreSQL 18 on :$PG_PORT" || { say "$BAD" "PostgreSQL 18 not accepting connections on :$PG_PORT"; rc=1; }
  if [ "$(http_code "$API/health")" = 200 ]; then
    say "$OK" "FastAPI $API$(managed backend && echo " (managed PID $(cat "$RUN/backend.pid"))" || echo ' (external process)')"
    body="$(curl -s -m 8 "$API/health/ready" 2>/dev/null || true)"
    case "$body" in *'"status":"ready"'*) say "$OK" "Readiness: database ok, schema current" ;; *) say "$BAD" "Readiness: $body"; rc=1 ;; esac
  else say "$BAD" "FastAPI not responding at $API/health"; rc=1; fi
  if [ "$(http_code "$WEB/")" = 200 ]; then
    say "$OK" "Vite $WEB$(managed frontend && echo " (managed PID $(cat "$RUN/frontend.pid"))" || echo ' (external process)')"
  else say "$BAD" "Vite not responding at $WEB"; rc=1; fi
  return $rc
}

cmd="${1:-status}"; shift || true
if [ "$cmd" = logs ]; then
  name="${1:-backend}"; case "$name" in backend|frontend) ;; *) die "logs takes backend or frontend" ;; esac
  [ -f "$RUN/$name.log" ] || die "No $name log yet (.run/$name.log). Start with: scripts/dev.sh start"
  exec tail -n 50 -f "$RUN/$name.log"
fi
reload=0; with_db=0
for a in "$@"; do case "$a" in --reload) reload=1 ;; --db) with_db=1 ;; *) die "Unknown option: $a" ;; esac; done

case "$cmd" in
  start)   start_db; start_backend "$reload"; start_frontend; echo; say "$OK" "Open $WEB  (use 127.0.0.1, not localhost)" ;;
  stop)    stop_one frontend 5173; stop_one backend 8000
           if [ "$with_db" = 1 ]; then brew services stop "$PG_FORMULA" >/dev/null && say "$OK" "Stopped PostgreSQL 18"; else say "…" "PostgreSQL left running (add --db to stop it)"; fi ;;
  restart) stop_one frontend 5173; stop_one backend 8000; start_db; start_backend "$reload"; start_frontend ;;
  status)  status ;;
  backup)  pg_ready || die "PostgreSQL 18 is not running; start it with: scripts/dev.sh start"
           exec "$PY" -B "$ROOT/scripts/db_backup.py" ;;
  *)       sed -n '2,11p' "$0"; exit 2 ;;
esac
