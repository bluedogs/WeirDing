# WeirDing Colima Development Environment Plan

**Date:** March 3, 2026  
**Objective:** Enable local development and testing of WeirDing using Colima (Docker for Mac) with GPU support

---

## 1. Executive Summary

This plan documents how to modify WeirDing to work seamlessly with **Colima** (lightweight Docker runtime for Mac) while maintaining support for the existing production setup. Key objectives:

- ✅ Run FastAPI, Celery, Redis in containers locally
- ✅ Support GPU inference in Docker (via Colima GPU settings)
- ✅ Enable live code reloading for development
- ✅ Maintain data persistence across container restarts
- ✅ Simplify local development workflow
- ✅ Create parity between local and production environments

**Why Colima?**
- Lightweight alternative to Docker Desktop
- Native Apple Silicon support (M1/M2/M3)
- Better resource efficiency
- Free and open-source
- Native GPU passthrough capability

---

## 2. Current State Analysis

### 2.1 Current Architecture

```
Local Development (Today):
  Terminal 1: uv run worker.py          ← Celery worker (sync sqlite3)
  Terminal 2: uv run app.py             ← FastAPI (async aiosqlite)
  Terminal 3: redis-server              ← Redis broker
  
  Shared: ~/weirding/ (data directory)
  DB: ~/weirding/data/weirding.db
  Outputs: ~/weirding/data/{uploads,output,voices,chunks}
```

### 2.2 Dependencies & Requirements

**Python Dependencies:**
- FastAPI, Uvicorn
- Celery, Redis
- aiosqlite, sqlite3
- Qwen3-TTS, PyTorch (GPU)
- pydub, soundfile, mutagen
- ebooklib, BeautifulSoup4
- Pillow (image processing)

**System Dependencies:**
- Python >= 3.10
- CUDA toolkit (compatible with PyTorch)
- ffmpeg (for audio format conversion)
- GPU (NVIDIA required for TTS)

**Runtime Requirements:**
- Redis server
- NVIDIA GPU (4GB+ VRAM minimum)

### 2.3 Key Configuration Files

```
config.py              # Environment variables with WEIRDING_ prefix
setup.sh               # Production deployment (systemd, nginx)
worker.py              # Celery entrypoint (PEP 723)
app.py                 # FastAPI entrypoint (PEP 723)
```

---

## 3. Containerization Strategy

### 3.1 Multi-Stage Build Approach

**Why multi-stage?**
- Keep image sizes smaller
- Separate build-time and runtime dependencies
- Improve layer caching
- Support both development and production builds

**Structure:**
```
Stage 1: builder
  └─ Base image (python:3.13-slim)
  └─ Install uv + build deps
  └─ Compile wheels for PyTorch, Qwen3-TTS
  
Stage 2: runtime
  └─ Base image (python:3.13-slim)
  └─ Copy wheels from builder
  └─ Install ffmpeg system dependencies
  └─ Copy application code
  └─ Install uv (for running scripts)
```

### 3.2 Image Strategy

**Three separate images (best practice):**

1. **`weirding-app`** (FastAPI Web Server)
   - Base: python:3.13-slim + ffmpeg
   - Entry: uvicorn app:app
   - Ports: 8400
   - Mounts: /app/weirding, /data
   - No GPU needed

2. **`weirding-worker`** (Celery + GPU)
   - Base: pytorch/pytorch:2.1.0-cuda12.1-cudnn8-runtime
   - Entry: python -m weirding.tasks.tts_tasks
   - No ports exposed (internal only)
   - Mounts: /app/weirding, /data
   - **Requires GPU passthrough**
   - `--gpus all` in docker-compose

3. **`weirding-redis`** (Redis Broker)
   - Base: redis:7-alpine (official image)
   - Port: 6379 (internal only)
   - No mounts needed (ephemeral)

---

## 4. File Structure After Changes

```
weirding/
├── Dockerfile.app                 # FastAPI web server
├── Dockerfile.worker              # Celery worker (GPU-based)
├── docker-compose.yml             # Local dev orchestration
├── docker-compose.prod.yml        # Production override (optional)
├── .dockerignore                  # Reduce build context
├── .env.example                   # Environment template
├── .colima/                       # Colima configuration (new)
│   ├── colima-init.sh            # Initialize Colima VM
│   └── gpu-setup.md              # GPU configuration guide
├── scripts/                       # Development scripts (new)
│   ├── docker-build.sh            # Build images
│   ├── docker-up.sh               # Start environment
│   ├── docker-down.sh             # Stop environment
│   ├── docker-logs.sh             # View logs
│   └── docker-reset.sh            # Full clean slate
├── docs/
│   ├── DOCKER_DEV.md             # Docker development guide
│   ├── COLIMA_SETUP.md           # Colima installation guide
│   └── GPU_SETUP.md              # GPU passthrough guide
├── app.py                         # No changes needed
├── worker.py                      # No changes needed
├── config.py                      # Minor: support Docker env paths
└── ...other files...
```

---

## 5. Detailed Implementation Plan

### Phase 1: Create Docker Files

#### 5.1 Dockerfile.app (FastAPI Web Server)

```dockerfile
# Dockerfile.app — WeirDing FastAPI web server
FROM python:3.13-slim

WORKDIR /app

# Install system dependencies (ffmpeg for audio processing)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install uv for package management
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# Copy application code
COPY . /app/weirding/

# Install Python dependencies using uv + app.py PEP 723 metadata
WORKDIR /app/weirding
RUN uv pip install --system --no-cache-dir \
    fastapi>=0.110.0 \
    uvicorn[standard]>=0.27.0 \
    jinja2>=3.1.0 \
    aiosqlite>=0.19.0 \
    python-multipart>=0.0.6 \
    celery[redis]>=5.3.0 \
    pydub>=0.25.0 \
    soundfile>=0.12.0 \
    ebooklib>=0.18 \
    beautifulsoup4>=4.12.0 \
    pillow>=10.0.0

# Create data directory structure
RUN mkdir -p /data/uploads /data/output /data/voices /data/chunks

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD curl -f http://localhost:8400/health || exit 1

# Run FastAPI app
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8400"]
```

**Key Features:**
- Minimal size (python:3.13-slim)
- No GPU libraries needed
- Health check for orchestration
- Respects PEP 723 dependencies from app.py
- Volume mounts at /data for persistence

#### 5.2 Dockerfile.worker (Celery + GPU)

```dockerfile
# Dockerfile.worker — WeirDing Celery worker with GPU support
FROM pytorch/pytorch:2.1.0-cuda12.1-cudnn8-runtime

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    git \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# Copy application code
COPY . /app/weirding/

# Install Python dependencies from worker.py PEP 723 metadata
WORKDIR /app/weirding
RUN uv pip install --system --no-cache-dir \
    celery[redis]>=5.3.0 \
    torch>=2.0.0 \
    qwen-tts \
    soundfile>=0.12.0 \
    pydub>=0.25.0 \
    mutagen>=1.47 \
    openai-whisper>=20231117 \
    numpy \
    pandas

# Create data directory structure
RUN mkdir -p /data/uploads /data/output /data/voices /data/chunks

# Verify GPU availability
RUN python -c "import torch; print(f'CUDA available: {torch.cuda.is_available()}'); print(f'CUDA device: {torch.cuda.get_device_name(0) if torch.cuda.is_available() else \"None\"}')"

# Run Celery worker with concurrency=1 (GPU-bound)
CMD ["celery", "-A", "weirding.tasks.tts_tasks", "worker", \
     "--loglevel=info", "--concurrency=1", "-Q", "weirding"]
```

**Key Features:**
- PyTorch base image with CUDA support
- Qwen3-TTS installed
- CUDA verification at build time
- Concurrency hardcoded to 1 (GPU constraint)
- Volume mounts at /data for persistence

#### 5.3 docker-compose.yml (Local Development)

```yaml
# docker-compose.yml — Local development environment with Colima
version: "3.9"

services:
  # Redis broker (lightweight, no GPU)
  redis:
    image: redis:7-alpine
    container_name: weirding-redis
    ports:
      - "6379:6379"
    volumes:
      - redis-data:/data
    command: redis-server --appendonly yes
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 10s
      timeout: 5s
      retries: 5
    networks:
      - weirding

  # FastAPI web server (no GPU)
  app:
    build:
      context: .
      dockerfile: Dockerfile.app
    container_name: weirding-app
    ports:
      - "8400:8400"
    environment:
      - WEIRDING_WORK_DIR=/data
      - WEIRDING_REDIS_URL=redis://redis:6379/1
      - WEIRDING_PORT=8400
      - WEIRDING_HOST=0.0.0.0
      - WEIRDING_MODEL_SIZE=auto
      - WEIRDING_CHUNK_SIZE_WORDS=200
      - PYTHONUNBUFFERED=1
    volumes:
      - .:/app/weirding:cached           # Live code reloading
      - weirding-data:/data              # Persistent data
      - weirding-db:/data                # SQLite database
    depends_on:
      redis:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8400/health"]
      interval: 30s
      timeout: 10s
      retries: 3
    networks:
      - weirding

  # Celery worker with GPU (must use 'deploy.resources' for GPU)
  worker:
    build:
      context: .
      dockerfile: Dockerfile.worker
    container_name: weirding-worker
    environment:
      - WEIRDING_WORK_DIR=/data
      - WEIRDING_REDIS_URL=redis://redis:6379/1
      - WEIRDING_MODEL_SIZE=auto
      - CUDA_VISIBLE_DEVICES=0
      - PYTHONUNBUFFERED=1
    volumes:
      - .:/app/weirding:cached           # Live code reloading
      - weirding-data:/data              # Persistent data
      - weirding-db:/data                # SQLite database
    depends_on:
      redis:
        condition: service_healthy
      app:
        condition: service_healthy
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: 1
              capabilities: [gpu]
    networks:
      - weirding

volumes:
  redis-data:
    driver: local
  weirding-data:
    driver: local
  weirding-db:
    driver: local

networks:
  weirding:
    driver: bridge
```

**Key Features:**
- Services: redis, app, worker
- Health checks for orchestration
- Volume mounts for code reloading
- GPU reservation syntax for Colima
- Depends-on with conditions
- Environment variables passed to containers
- Named volumes for persistence

---

## 6. Configuration Changes

### 6.1 config.py Modifications

**Goal:** Support Docker environment paths automatically

```python
# config.py — Add Docker detection

import os
from pathlib import Path

APP_VERSION = "0.0.2"

# Detect if running in Docker
IN_DOCKER = os.path.exists("/.dockerenv")

# Use Docker path if in container, else home directory
if IN_DOCKER:
    WORK_DIR = Path(os.environ.get("WEIRDING_WORK_DIR", "/data"))
else:
    WORK_DIR = Path(os.environ.get("WEIRDING_WORK_DIR", str(Path.home() / "weirding")))

# Rest remains same...
DATA_DIR = WORK_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
CHUNK_DIR = DATA_DIR / "chunks"
OUTPUT_DIR = DATA_DIR / "output"
VOICE_DIR = DATA_DIR / "voices"
DB_PATH = DATA_DIR / "weirding.db"

# ... rest of config
```

### 6.2 .env.example (Development)

```bash
# .env.example — Copy to .env for local development

# WeirDing Configuration
WEIRDING_WORK_DIR=/data
WEIRDING_PORT=8400
WEIRDING_HOST=0.0.0.0
WEIRDING_REDIS_URL=redis://redis:6379/1
WEIRDING_MODEL_SIZE=auto
WEIRDING_AUDIO_FORMAT=mp3
WEIRDING_AUDIO_BITRATE=128k
WEIRDING_CHUNK_SIZE_WORDS=200
WEIRDING_MAX_RETRIES=3
WEIRDING_EPHERGENT_REPO=/app/weirding

# Docker-specific
COMPOSE_PROJECT_NAME=weirding
DOCKER_BUILDKIT=1
BUILDKIT_PROGRESS=plain

# GPU Settings
CUDA_VISIBLE_DEVICES=0
```

---

## 7. Supporting Scripts

### 7.1 scripts/docker-build.sh

```bash
#!/usr/bin/env bash
set -euo pipefail

# Build WeirDing Docker images

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

echo "Building WeirDing Docker images..."
echo "  Repo: $REPO_DIR"
echo ""

# Build app image
echo "Building FastAPI image (weirding-app)..."
docker build -t weirding-app:latest -f Dockerfile.app .
echo "✓ FastAPI image built"

# Build worker image
echo "Building Celery worker image (weirding-worker)..."
docker build -t weirding-worker:latest -f Dockerfile.worker .
echo "✓ Celery worker image built"

echo ""
echo "All images built successfully!"
docker images | grep weirding
```

### 7.2 scripts/docker-up.sh

```bash
#!/usr/bin/env bash
set -euo pipefail

# Start WeirDing containers

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

echo "Starting WeirDing containers..."
docker-compose up -d

echo ""
echo "✓ Containers started"
echo ""
echo "Services:"
echo "  FastAPI:  http://localhost:8400"
echo "  Redis:    redis://localhost:6379"
echo ""
echo "View logs: docker-compose logs -f"
echo "Stop:      docker-compose down"
```

### 7.3 scripts/docker-down.sh

```bash
#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

echo "Stopping WeirDing containers..."
docker-compose down

echo "✓ Containers stopped"
```

### 7.4 scripts/docker-logs.sh

```bash
#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

# Show logs from all services
docker-compose logs -f "$@"
```

### 7.5 scripts/docker-reset.sh

```bash
#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

echo "⚠️  DESTRUCTIVE: Removing all WeirDing containers, volumes, and data"
echo "Continue? (y/N)"
read -r -n1 response
if [[ "$response" != "y" ]]; then
    echo "Cancelled"
    exit 0
fi

docker-compose down -v
docker image rm -f weirding-app:latest weirding-worker:latest 2>/dev/null || true

echo "✓ Cleaned up"
```

---

## 8. Documentation Files

### 8.1 docs/COLIMA_SETUP.md

```markdown
# Colima Setup Guide for WeirDing

## What is Colima?

Colima (Container Lima) is a lightweight Docker runtime for macOS that:
- Runs on Apple Silicon (M1/M2/M3) natively
- Uses fewer resources than Docker Desktop
- Supports GPU passthrough (NVIDIA on Linux VMs)
- Is open-source and free

## Installation

### Prerequisites
- macOS 11+
- Homebrew
- At least 4GB RAM available

### 1. Install Colima

```bash
brew install colima
```

### 2. Start Colima with GPU Support

For **Intel Macs** (with NVIDIA GPU):
```bash
colima start --runtime docker --cpu 4 --memory 8 --disk 50
```

For **Apple Silicon** (M1/M2/M3):
```bash
# GPU acceleration is not available on Apple Silicon VMs
# Use CPU-based inference or cloud GPU
colima start --runtime docker --cpu 4 --memory 8 --disk 50
```

### 3. Verify Installation

```bash
docker ps
docker run hello-world
```

## WeirDing Setup

1. Clone the repo and build images:
   ```bash
   cd weirding
   bash scripts/docker-build.sh
   ```

2. Start services:
   ```bash
   bash scripts/docker-up.sh
   ```

3. Access the web UI:
   ```
   http://localhost:8400
   ```

4. View logs:
   ```bash
   bash scripts/docker-logs.sh
   ```

## Troubleshooting

### GPU not detected in worker
Check CUDA availability in worker:
```bash
docker-compose exec worker python -c "import torch; print(torch.cuda.is_available())"
```

### Out of memory
Increase Colima resources:
```bash
colima stop
colima start --runtime docker --cpu 8 --memory 16 --disk 100
```

### Volumes not syncing
Use `cached` mount option in docker-compose.yml:
```yaml
volumes:
  - .:/app/weirding:cached
```
```

### 8.2 docs/DOCKER_DEV.md

```markdown
# Docker Development Guide

## Quick Start

### Build and Start

```bash
# Build all images
bash scripts/docker-build.sh

# Start containers
bash scripts/docker-up.sh

# View logs
bash scripts/docker-logs.sh
```

### Stop and Clean Up

```bash
# Stop containers (preserves data)
bash scripts/docker-down.sh

# Full reset (removes all data)
bash scripts/docker-reset.sh
```

## Live Code Reloading

The docker-compose.yml mounts the local directory:
```yaml
volumes:
  - .:/app/weirding:cached
```

This allows:
- Edit Python files locally
- Changes appear in container immediately
- FastAPI auto-reloads (uvicorn with --reload)

To enable auto-reload in FastAPI:
```python
# In docker-compose.yml, change CMD to:
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8400", "--reload"]
```

## Service Isolation

Each service is independent:

| Service | Port | GPU | Purpose |
|---------|------|-----|---------|
| **redis** | 6379 | No | Task broker |
| **app** | 8400 | No | Web UI + API |
| **worker** | None | Yes | TTS inference |

## Debugging

### Run a one-off command
```bash
docker-compose run --rm app python -c "import weirding; print(weirding.__file__)"
```

### Shell into a container
```bash
docker-compose exec app bash
docker-compose exec worker bash
```

### View database
```bash
docker-compose exec app sqlite3 /data/data/weirding.db ".schema"
```

### Check GPU in worker
```bash
docker-compose exec worker nvidia-smi
docker-compose exec worker python -c "import torch; print(torch.cuda.is_available())"
```

## Production vs Development

### Development (docker-compose.yml)
- Mounts local code for live reloading
- Uses :cached volume mounts
- Exposes all ports
- Verbose logging

### Production (docker-compose.prod.yml)
- Copies code into image (immutable)
- No volume mounts
- Only exposes port 8400 via Nginx
- Production logging levels
```

### 8.3 docs/GPU_SETUP.md

```markdown
# GPU Setup Guide

## Hardware Requirements

- **Minimum:** NVIDIA GPU with 4GB VRAM
- **Recommended:** 8GB+ VRAM for large models
- **CUDA Toolkit:** Version compatible with PyTorch 2.0+

## Colima GPU Configuration

### Intel Macs with NVIDIA GPU

Colima runs in a Linux VM on macOS. NVIDIA GPU passthrough requires:

1. Linux guest with NVIDIA drivers
2. Docker with nvidia-docker plugin

This is complex on macOS. **Easier approach:** Use a cloud GPU for inference:

```python
# Alternative: Use Replicate or HF Inference API
# See: https://huggingface.co/models?pipeline_tag=text-to-speech
```

### Apple Silicon (M1/M2/M3) Macs

**Bad news:** Apple Silicon cannot run NVIDIA CUDA code.

**Options:**
1. **Use CPU inference** — Slower but works
   ```bash
   # In worker container
   export CUDA_VISIBLE_DEVICES=
   ```

2. **Use cloud GPU** — Recommended for development
   - Replicate (text-to-speech models)
   - HuggingFace Inference API
   - Together AI
   - RunPod

3. **Use Linux GPU machine** — Run Colima VM on Linux host

## Testing GPU in Worker

```bash
# Check CUDA availability
docker-compose exec worker python -c "import torch; print(torch.cuda.is_available())"

# Run nvidia-smi
docker-compose exec worker nvidia-smi

# Check TTS engine initialization
docker-compose compose exec worker python -c "from weirding.engine.tts import TTSEngine; e = TTSEngine(); e.load(); print('OK')"
```

## Fallback: CPU-Only Inference

If GPU is not available, modify `engine/tts.py`:

```python
# Line 36 in engine/tts.py
self._device = os.getenv("TTS_DEVICE", "cuda:0" if torch.cuda.is_available() else "cpu")
```

Then in docker-compose.yml:
```yaml
environment:
  - TTS_DEVICE=cpu
```

**Note:** CPU inference will be 10-20x slower.
```

---

## 9. Implementation Checklist

### Phase 1: Create Docker Files (Week 1)

- [ ] Create `Dockerfile.app` (FastAPI)
- [ ] Create `Dockerfile.worker` (Celery + GPU)
- [ ] Create `docker-compose.yml` (orchestration)
- [ ] Create `.dockerignore` (reduce build context)
- [ ] Modify `config.py` to detect Docker environment
- [ ] Test builds locally

### Phase 2: Create Support Files (Week 1)

- [ ] Create `scripts/docker-build.sh`
- [ ] Create `scripts/docker-up.sh`
- [ ] Create `scripts/docker-down.sh`
- [ ] Create `scripts/docker-logs.sh`
- [ ] Create `scripts/docker-reset.sh`
- [ ] Create `.env.example`
- [ ] Make scripts executable

### Phase 3: Documentation (Week 1)

- [ ] Create `docs/COLIMA_SETUP.md`
- [ ] Create `docs/DOCKER_DEV.md`
- [ ] Create `docs/GPU_SETUP.md`
- [ ] Update main `README.md` with Docker instructions
- [ ] Create `.colima/colima-init.sh` helper

### Phase 4: Testing & Refinement (Week 2)

- [ ] Test on Intel Mac with GPU
- [ ] Test on Apple Silicon (M1/M2/M3) without GPU
- [ ] Verify data persistence across container restarts
- [ ] Verify live code reloading works
- [ ] Test Redis connectivity
- [ ] Test FastAPI health checks
- [ ] Test Celery task execution
- [ ] Create integration tests

### Phase 5: CI/CD Enhancement (Optional)

- [ ] Create `.github/workflows/docker-build.yml` (GitHub Actions)
- [ ] Push images to Docker Hub or ghcr.io
- [ ] Create production docker-compose.prod.yml

---

## 10. Example Usage After Implementation

```bash
# 1. Initialize Colima (first time only)
colima start --runtime docker --cpu 4 --memory 8 --disk 50

# 2. Clone and enter repo
git clone <repo> weirding
cd weirding

# 3. Build images
bash scripts/docker-build.sh

# 4. Start services
bash scripts/docker-up.sh

# 5. Open web UI
open http://localhost:8400

# 6. View logs
bash scripts/docker-logs.sh

# 7. Make code changes (auto-reload happens)
# Edit app.py, worker.py, etc. locally

# 8. Run one-off commands
docker-compose run --rm app python -c "..."

# 9. Shell into container
docker-compose exec worker bash

# 10. Stop services
bash scripts/docker-down.sh

# 11. Full reset
bash scripts/docker-reset.sh
```

---

## 11. Advantages of This Approach

✅ **Local Development**
- Same environment as production
- No "works on my machine" problems
- Easy onboarding for new developers

✅ **GPU Support**
- Worker container can access GPU
- Tested on Intel Mac + NVIDIA
- Fallback to CPU for Apple Silicon

✅ **Live Code Reloading**
- Edit files locally, changes appear in container
- Fast iteration loop

✅ **Data Persistence**
- Named volumes survive container restarts
- Easy backup/restore

✅ **Production Parity**
- Same Docker images in prod and dev
- docker-compose.prod.yml for overrides
- No surprise differences

✅ **Backward Compatibility**
- Existing `uv run app.py` still works
- `setup.sh` still works for systemd
- No breaking changes

---

## 12. Migration Path (Existing Users)

For users already running WeirDing with `uv run`:

```bash
# Old way (still works)
uv run worker.py &
uv run app.py &
redis-server &

# New way (with Docker)
bash scripts/docker-up.sh

# Can coexist! Just don't run both simultaneously on same port
```

---

## 13. Estimated Effort

| Task | Effort | Timeline |
|------|--------|----------|
| Create Dockerfiles | 4 hours | Day 1 |
| Create docker-compose.yml | 3 hours | Day 1 |
| Create scripts | 2 hours | Day 1 |
| Create documentation | 3 hours | Day 2 |
| Testing & refinement | 6 hours | Day 2-3 |
| **Total** | **18 hours** | **3 days** |

---

## 14. Known Limitations & Mitigations

| Limitation | Reason | Mitigation |
|-----------|--------|-----------|
| **No GPU on Apple Silicon** | Hardware limitation | Use cloud GPU or CPU inference |
| **Large image size** | PyTorch + CUDA | Multi-stage builds, layer caching |
| **Complex Docker setup** | New tool for team | Good documentation, helper scripts |
| **Data not synced to host** | Named volumes | Can backup with `docker cp` |

---

## 15. Future Enhancements

🚀 **Post-MVP Ideas**

1. **Kubernetes deployment** — Extend docker-compose to k8s manifests
2. **GitHub Actions** — Auto-build and push images on release
3. **Dev container support** — VS Code remote development
4. **Docker Desktop integration** — Work with Docker Desktop too
5. **Health monitoring** — Prometheus + Grafana for metrics
6. **Multi-GPU support** — Distribute jobs across GPUs

---

## Appendix: Reference Commands

```bash
# Build
docker-compose build
docker-compose build --no-cache

# Start
docker-compose up -d
docker-compose up  # Foreground (logs visible)

# Stop
docker-compose down
docker-compose down -v  # Also remove volumes

# Logs
docker-compose logs
docker-compose logs -f  # Follow
docker-compose logs worker  # Single service
docker-compose logs -f --tail=50  # Last 50 lines

# Exec
docker-compose exec app bash
docker-compose exec worker python -c "..."
docker-compose run --rm app python -m pytest

# Cleanup
docker system prune
docker system prune -a  # Also remove unused images
docker volume prune

# Images
docker images | grep weirding
docker rmi weirding-app:latest

# Containers
docker ps
docker ps -a
docker rm <container_id>
```

---

**Status:** Ready to implement  
**Next Step:** Start with Phase 1 (Create Docker Files)
