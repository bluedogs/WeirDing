#!/usr/bin/env bash
set -euo pipefail

# scripts/dev.sh — Start full WeirDing dev environment
# Starts Redis in Docker, then worker (background) and app (foreground).
# Ctrl-C stops worker and app; Redis keeps running.
# Usage: bash scripts/dev.sh

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

CYAN='\033[0;36m'
GREEN='\033[0;32m'
BOLD='\033[1m'
YELLOW='\033[1;33m'
NC='\033[0m'

# Ensure Redis is running
echo -e "${BOLD}${CYAN}Ensuring Redis is running...${NC}"
docker compose up -d
echo ""

WORKER_PID=""

cleanup() {
    echo ""
    echo -e "${YELLOW}Shutting down...${NC}"
    if [[ -n "$WORKER_PID" ]] && kill -0 "$WORKER_PID" 2>/dev/null; then
        kill "$WORKER_PID" 2>/dev/null
        wait "$WORKER_PID" 2>/dev/null || true
        echo -e "  ${GREEN}Worker stopped${NC}"
    fi
    echo -e "  ${CYAN}Redis still running${NC} (stop with: bash scripts/docker-down.sh)"
    exit 0
}
trap cleanup INT TERM

# Start worker in background
echo -e "${CYAN}Starting Celery worker...${NC}"
uv run worker.py &
WORKER_PID=$!
echo -e "  Worker PID: $WORKER_PID"
echo ""

# Give worker a moment to start loading models
sleep 2

# Start app in foreground
echo -e "${CYAN}Starting FastAPI app on :8400...${NC}"
echo -e "  ${GREEN}${BOLD}Open http://localhost:8400${NC}"
echo ""
uv run app.py

# If app exits, clean up worker
cleanup
