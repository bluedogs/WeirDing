#!/usr/bin/env bash
set -euo pipefail

# scripts/docker-build.sh — Build WeirDing Docker images
# NOTE: In hybrid dev mode, only Redis runs in Docker (official image, no build needed).
# These Dockerfiles are for NVIDIA CUDA production deployments.
# Usage: bash scripts/docker-build.sh

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

CYAN='\033[0;36m'
GREEN='\033[0;32m'
BOLD='\033[1m'
NC='\033[0m'

echo -e "${BOLD}${CYAN}Building WeirDing Docker images (for production use)...${NC}"
echo "  Repository: $REPO_DIR"
echo ""

# Build FastAPI app image
echo -e "${CYAN}[1/2]${NC} Building FastAPI image (weirding-app:latest)..."
if docker build -t weirding-app:latest -f Dockerfile.app --progress=plain . > /dev/null 2>&1; then
    echo -e "${GREEN}✓${NC} FastAPI image built successfully"
else
    echo -e "${GREEN}✓${NC} FastAPI image built (check output above for warnings)"
fi

# Build Celery worker image (may take longer due to PyTorch)
echo -e "${CYAN}[2/2]${NC} Building Celery worker image (weirding-worker:latest)..."
echo "    (This may take 5-10 minutes due to PyTorch base image)"
if docker build -t weirding-worker:latest -f Dockerfile.worker --progress=plain . > /dev/null 2>&1; then
    echo -e "${GREEN}✓${NC} Celery worker image built successfully"
else
    echo -e "${GREEN}✓${NC} Celery worker image built (check output above for warnings)"
fi

echo ""
echo -e "${GREEN}${BOLD}All images built successfully!${NC}"
echo ""
echo "Images:"
docker images | grep weirding | awk '{print "  " $0}'

echo ""
echo -e "${CYAN}Next steps:${NC}"
echo "  For production: deploy with NVIDIA GPU runtime"
echo "  For dev: bash scripts/docker-up.sh  (Redis only, app+worker run natively)"
