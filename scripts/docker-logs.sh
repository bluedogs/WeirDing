#!/usr/bin/env bash
set -euo pipefail

# scripts/docker-logs.sh — View Redis container logs
# Usage: bash scripts/docker-logs.sh [options]
# Examples:
#   bash scripts/docker-logs.sh          # show logs
#   bash scripts/docker-logs.sh -f       # follow logs

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

docker compose logs "$@"
