# Docker Development Quick Start

## Prerequisites

- **Docker & Docker Compose** installed (Docker Desktop or Colima)
- **Colima** (if on macOS): `brew install colima`
- **4GB+ RAM** available

## Quick Start (5 minutes)

### 1. Start Colima (macOS only)

```bash
colima start --runtime docker --cpu 4 --memory 8 --disk 50
```

### 2. Clone and Enter Repository

```bash
cd /Users/bdm/code/readtome
```

### 3. Build Docker Images

```bash
bash scripts/docker-build.sh
```

This builds:
- `weirding-app:latest` (FastAPI web server)
- `weirding-worker:latest` (Celery worker with GPU support)

**Note:** First build may take 5-10 minutes due to PyTorch base image.

### 4. Start Services

```bash
bash scripts/docker-up.sh
```

This starts:
- **Redis** on `6379` (message broker)
- **FastAPI** on `8400` (web UI + API)
- **Celery Worker** (GPU inference)

### 5. Open Web UI

```bash
open http://localhost:8400
```

### 6. View Logs

```bash
bash scripts/docker-logs.sh          # All services
bash scripts/docker-logs.sh app -f   # Only app service
bash scripts/docker-logs.sh worker   # Only worker service
```

### 7. Stop Services

```bash
bash scripts/docker-down.sh          # Preserves data
bash scripts/docker-reset.sh         # Full cleanup (destructive)
```

---

## Development Workflow

### Live Code Reloading

The `docker-compose.yml` mounts your local code directory:

```yaml
volumes:
  - .:/app/weirding:cached
```

Edit files locally, and changes appear in the container immediately.

For FastAPI to auto-reload, uncomment in `docker-compose.yml`:

```yaml
# command: ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8400", "--reload"]
```

### Run Commands in Containers

```bash
# Interactive shell in app container
docker-compose exec app bash

# Run Python one-off
docker-compose exec app python -c "import weirding; print(weirding.__file__)"

# Check GPU in worker
docker-compose exec worker nvidia-smi
docker-compose exec worker python -c "import torch; print(torch.cuda.is_available())"

# Access SQLite database
docker-compose exec app sqlite3 /data/data/weirding.db ".schema"
```

---

## Common Tasks

### Check Service Status

```bash
docker-compose ps
```

### View Specific Logs with Follow

```bash
bash scripts/docker-logs.sh worker -f
```

### Rebuild Images

```bash
docker-compose build --no-cache
```

### Full System Reset

```bash
bash scripts/docker-reset.sh
```

---

## Troubleshooting

### Services won't start

```bash
docker-compose logs
```

Check for error messages, usually related to ports or volumes.

### GPU not detected

```bash
docker-compose exec worker python -c "import torch; print(torch.cuda.is_available())"
```

If `False`:
- On **Intel Mac with NVIDIA GPU:** Ensure nvidia-docker is installed
- On **Apple Silicon (M1/M2/M3):** GPU not supported, use CPU (slower)

### Out of memory

Increase Colima resources:

```bash
colima stop
colima start --runtime docker --cpu 8 --memory 16 --disk 100
```

### Volumes not syncing

Verify mount is working:

```bash
docker-compose exec app ls /app/weirding
```

Should show your local files.

### Port already in use

Change port in `docker-compose.yml`:

```yaml
ports:
  - "8401:8400"  # Use 8401 instead
```

---

## File Structure

```
weirding/
├── Dockerfile.app                  # FastAPI web server image
├── Dockerfile.worker               # Celery worker image
├── docker-compose.yml              # Container orchestration
├── .dockerignore                   # Build context exclusions
├── .env.example                    # Environment template
├── scripts/
│   ├── docker-build.sh            # Build images
│   ├── docker-up.sh               # Start containers
│   ├── docker-down.sh             # Stop containers
│   ├── docker-logs.sh             # View logs
│   └── docker-reset.sh            # Full cleanup
├── data/                           # Runtime data (created by docker-compose)
│   ├── redis/                     # Redis persistence
│   └── weirding/                  # Application data
├── app.py                          # FastAPI (no changes needed)
├── worker.py                       # Celery worker (no changes needed)
└── ...other files...
```

---

## Production Deployment

For production, create `docker-compose.prod.yml`:

```yaml
version: "3.9"

services:
  app:
    build: .
    restart: always
    environment:
      - WEIRDING_MODEL_SIZE=large
    volumes:
      - /var/weirding/data:/data  # Host path
    # No code mounting
  worker:
    # Similar changes
```

Deploy with:

```bash
docker-compose -f docker-compose.yml -f docker-compose.prod.yml up -d
```

---

## Next Steps

- Read [DOCKER_DEV_PLAN.md](./DOCKER_DEV_PLAN.md) for detailed architecture
- Read [COLIMA_SETUP.md](./docs/COLIMA_SETUP.md) for Colima-specific setup
- Read [GPU_SETUP.md](./docs/GPU_SETUP.md) for GPU troubleshooting

---

**Questions?** Check the logs with `bash scripts/docker-logs.sh`
