# syntax=docker/dockerfile:1
# Dockerfile.app — WeirDing FastAPI web server (development & production)
# Not used in hybrid dev mode. For production deployments.

FROM python:3.13-slim

WORKDIR /app

# Install system dependencies (ffmpeg for audio processing, curl for health checks)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy uv binary from official image
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# Copy application code
COPY . /app/weirding/

WORKDIR /app/weirding

# Install Python dependencies (from app.py PEP 723 metadata)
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

# Create data directory structure with proper ownership
RUN mkdir -p /data/uploads /data/output /data/voices /data/chunks && \
    chmod -R 777 /data

# Ensure weirding package is importable by creating __init__.py
RUN touch /app/weirding/__init__.py

# Health check for Docker/Kubernetes orchestration
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD curl -f http://localhost:8400/health || exit 1

# Expose port
EXPOSE 8400

# Set environment to unbuffered Python output
ENV PYTHONUNBUFFERED=1

# Default command: run FastAPI with uvicorn
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8400"]
