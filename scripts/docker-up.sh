#!/usr/bin/env bash
set -euo pipefail

# scripts/docker-up.sh — Start Redis broker for WeirDing hybrid dev environment
# Usage: bash scripts/docker-up.sh

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

CYAN='\033[0;36m'
GREEN='\033[0;32m'
BOLD='\033[1m'
YELLOW='\033[1;33m'
NC='\033[0m'

echo -e "${BOLD}${CYAN}Starting Redis broker...${NC}"
echo ""

docker compose up -d

echo ""
echo -e "${GREEN}${BOLD}Redis is running!${NC}"
echo ""
echo -e "  ${CYAN}Redis:${NC}  redis://localhost:6379"
echo ""
echo -e "${YELLOW}Next: start app and worker natively:${NC}"
echo -e "  ${CYAN}uv run worker.py${NC}   # Terminal 1 (loads TTS models on GPU)"
echo -e "  ${CYAN}uv run app.py${NC}      # Terminal 2 (web UI on :8400)"
echo ""
echo -e "Or use the convenience script:"
echo -e "  ${CYAN}bash scripts/dev.sh${NC}"
echo ""
echo "Current status:"
docker compose ps
