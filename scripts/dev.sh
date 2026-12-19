#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

cleanup() {
  echo "Stopping Kohra local services..."
  kill ${BOOKING_PID:-} ${AGENT_PID:-} ${FRONTEND_PID:-} 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "[1/3] Starting Java 21 Booking Service on :8080..."
(cd "$ROOT_DIR/booking-service" && mvn -q exec:java) &
BOOKING_PID=$!

echo "[2/3] Starting Python Agent + OR-Tools Service on :8000..."
(cd "$ROOT_DIR/agent-service" && uv run uvicorn kohra_agent.api:app --host 0.0.0.0 --port 8000) &
AGENT_PID=$!

echo "[3/3] Starting React + Vite Dashboard on :5173..."
(cd "$ROOT_DIR/frontend" && npm run dev) &
FRONTEND_PID=$!

echo "Kohra services starting:"
echo "  - Booking Service (Java 21): http://localhost:8080/health"
echo "  - Agent & OR-Tools API:      http://localhost:8000/health"
echo "  - Coordinator Dashboard:     http://localhost:5173"
wait
