#!/usr/bin/env bash
# Start or stop a dashboard inside a sandbox (env.sh must be sourced).
#   dashboard.sh start <name> [dashboard args...]   -> waits for the server, log in $SB/dash-<name>.log
#   dashboard.sh stop <name>
# The URL carries a bearer token after '#'. browser.mjs reads it from the log; do not print or share it.
set -euo pipefail
: "${SB:?source the sandbox env.sh first}"
action=${1:?usage: dashboard.sh start|stop <name> [args...]}
name=${2:?usage: dashboard.sh start|stop <name> [args...]}
shift 2
log="$SB/dash-$name.log"
port() { grep -oE 'http://127\.0\.0\.1:[0-9]+' "$log" | head -1 | sed 's/.*://'; }
case "$action" in
  start)
    cd "$SB"
    nohup "$PY" -u -m tsumugi dashboard --no-open "$@" > "$log" 2>&1 < /dev/null &
    for _ in $(seq 100); do
      if grep -q 'http://127\.0\.0\.1:' "$log" 2>/dev/null; then echo "dashboard $name on port $(port)"; exit 0; fi
      if ! kill -0 $! 2>/dev/null; then cat "$log" >&2; exit 1; fi
      sleep 0.2
    done
    echo "dashboard $name did not start" >&2; cat "$log" >&2; exit 1 ;;
  stop)
    p=$(port); pids=$(lsof -ti:"$p" -sTCP:LISTEN || true)
    if [ -n "$pids" ]; then kill $pids; echo "stopped dashboard $name (port $p)"; else echo "dashboard $name not running"; fi ;;
  *) echo "unknown action: $action" >&2; exit 2 ;;
esac
