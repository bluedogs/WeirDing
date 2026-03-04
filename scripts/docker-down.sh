#!/usr/bin/env bash
set -euo pipefail

# scripts/docker-down.sh — Stop Redis broker (preserves data)
# Usage: bash scripts/docker-down.sh

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

CYAN='\033[0;36m'
GREEN='\033[0;32m'
BOLD='\033[1m'
NC='\033[0m'

echo -e "${BOLD}${CYAN}Stopping Redis...${NC}"
docker compose down

echo ""
echo -e "${GREEN}${BOLD}Redis stopped (data preserved in volume).${NC}"
echo ""
echo -e "To restart: ${CYAN}bash scripts/docker-up.sh${NC}"
echo -e "To full reset: ${CYAN}bash scripts/docker-reset.sh${NC}"
