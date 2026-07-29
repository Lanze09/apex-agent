#!/bin/bash
# Self-healing wrapper for apex-agent worker.
# Restarts on any non-zero exit; exits cleanly on code 0 (intentional stop).

WORKER_DIR="/home/idmbe/apex-agent"
LOG="/tmp/apex-worker.log"
MAX_RESTARTS=10
COOLDOWN=5
PID_FILE="/tmp/apex-worker-watch.pid"

echo $$ > "$PID_FILE"
restarts=0

cd "$WORKER_DIR" || exit 1

while true; do
  echo "[$(date -Iseconds)] apex-worker: starting (restart=$restarts)" >> "$LOG"
  .venv/bin/python3 src/worker.py >> "$LOG" 2>&1
  EXIT=$?

  if [ $EXIT -eq 0 ]; then
    echo "[$(date -Iseconds)] apex-worker: clean exit (code 0) — not restarting" >> "$LOG"
    rm -f "$PID_FILE"
    exit 0
  fi

  restarts=$((restarts + 1))
  echo "[$(date -Iseconds)] apex-worker: crash (code=$EXIT) restart=$restarts/$MAX_RESTARTS in ${COOLDOWN}s" >> "$LOG"

  if [ $restarts -ge $MAX_RESTARTS ]; then
    echo "[$(date -Iseconds)] apex-worker: max restarts reached — giving up" >> "$LOG"
    rm -f "$PID_FILE"
    exit 1
  fi

  sleep $COOLDOWN
done
