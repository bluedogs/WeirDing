#!/usr/bin/env bash
set -euo pipefail

# scripts/docker-reset.sh — Reset Redis data volume
# WARNING: This deletes all Redis data (task queue state).
# Usage: bash scripts/docker-reset.sh

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

RED='\033[0;31m'
YELLOW='\033[1;33m'
GREEN='\033[0;32m'
BOLD='\033[1m'
NC='\033[0m'

echo -e "${RED}${BOLD}WARNING: This will delete the Redis data volume (task queue state).${NC}"
echo ""
echo "SQLite database and audio files (in ~/weirding) are NOT affected."
echo "Continue? (type 'yes' to confirm)"
read -r -p "> " response

if [[ "$response" != "yes" ]]; then
    echo "Cancelled"
    exit 0
fi

echo ""
echo -e "${YELLOW}Stopping Redis and removing volume...${NC}"
docker compose down -v 2>/dev/null || true

echo ""
echo -e "${GREEN}${BOLD}Redis reset complete.${NC}"
echo ""
echo "To start fresh:"
echo -e "  ${YELLOW}bash scripts/docker-up.sh${NC}"
