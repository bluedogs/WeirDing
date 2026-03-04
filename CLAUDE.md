# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

WeirDing is a single-user web application for audiobook narration and voice management, powered by Qwen3-TTS. FastAPI serves the web UI, Celery processes TTS jobs on GPU (NVIDIA CUDA or Apple Silicon MPS) or CPU, Redis brokers between them, and SQLite stores all state.

## Running the App

Requires two terminals (plus Redis running):

```bash
# Terminal 1: Celery worker (loads GPU models, concurrency=1)
uv run worker.py

# Terminal 2: FastAPI web server (port 8400)
uv run app.py

# Production setup (Redis, Nginx, systemd services)
bash setup.sh
```

Useful env overrides:
```bash
WEIRDING_WORK_DIR=/tmp/weirding_test uv run app.py  # custom data dir
WEIRDING_MODEL_SIZE=small uv run worker.py          # force 0.6B model
WEIRDING_DEVICE=cpu uv run worker.py                # force CPU fallback
```

### Hybrid Dev Mode (macOS / Apple Silicon)

Redis runs in Docker (via Colima), app and worker run natively to access MPS GPU:

```bash
# One-time: start Colima
colima start --cpu 4 --memory 8 --disk 50

# Option A: convenience script (starts everything)
bash scripts/dev.sh

# Option B: manual (three terminals)
docker compose up -d                # Redis
uv run worker.py                    # Celery worker (MPS GPU)
uv run app.py                       # FastAPI (:8400)
```

## Tech Stack

- **Backend:** FastAPI + Celery + Redis
- **Frontend:** Jinja2 + HTMX 2.0.4 + Tailwind CSS (CDN) — no JavaScript framework
- **Database:** SQLite via aiosqlite (WAL mode) in FastAPI, plain sqlite3 in Celery worker
- **TTS:** Qwen3-TTS (qwen-tts) — Base model for voice cloning, VoiceDesign model for text-described voices
- **Audio:** pydub + soundfile + ffmpeg
- **Package management:** uv exclusively, NO pip

## Architecture

```
Browser (HTMX) ──> FastAPI (async, aiosqlite) ──> SQLite
                        │
                        ├──> Celery + Redis ──> Worker (sync, sqlite3, GPU/CPU)
                        │                          │
                        │                     Qwen3-TTS models (singleton)
                        │                     Device: CUDA / MPS / CPU (auto-detected)
                        │
                        └── StaticFiles mounts: /static, /audio/voices, /audio/output
```

### Key architectural details

**No pyproject.toml.** This is a flat package with no build system. Only `app.py` and `worker.py` have PEP 723 inline script metadata (they are `uv run` entry points). All other files are regular modules imported as `weirding.*`.

**sys.path bootstrapping.** Both entry points insert the repo root into `sys.path` before any `weirding.*` imports. This is required — without it, the package can't be found.

**Two database access patterns.** FastAPI routes use async `aiosqlite` (via `get_db(DB_PATH)` with `try/finally` close). The Celery worker uses synchronous `sqlite3` directly because Celery tasks are not async. Both patterns coexist and must not be mixed.

**StaticFiles directory validation.** `StaticFiles(directory=...)` validates the directory exists at mount time. `ensure_dirs()` MUST be called at module level BEFORE `app = FastAPI(...)` in `app.py`. This was a real bug — do not move `ensure_dirs()` into the lifespan handler only.

**GPU singleton.** The worker holds a global `TTSEngine` instance loaded on first task execution. `concurrency=1` because the GPU can only handle one TTS job at a time. The engine loads both clone and design models simultaneously. Device is auto-detected (CUDA → MPS → CPU) or set via `WEIRDING_DEVICE`. MPS uses `float32` (bfloat16 is unstable for voice cloning on Metal) and `sdpa` attention (FlashAttention2 unavailable).

**Audio paths.** Voices store absolute filesystem paths in SQLite. Templates use the `| basename` Jinja2 filter to extract filenames for the `/audio/voices/` StaticFiles mount.

## File Layout

```
app.py                  # FastAPI entry point (PEP 723). All API routes.
worker.py               # Celery worker entry point (PEP 723).
config.py               # All settings via WEIRDING_ env vars + ensure_dirs().
models/
  db.py                 # SQLite schema (voices, jobs, chapters), get_db(), init_db().
  seed_voices.py        # Seeds 10 Ephergent characters from characters_data.py at repo root.
engine/
  tts.py                # TTSEngine class: load()/unload(), generate_clone(), generate_design().
  parsers.py            # parse_document() dispatcher. EPUB (ebooklib+BS4, zipfile fallback) and TXT.
  chunker.py            # split_into_chunks() — sentence-boundary-aware, default 200 words.
  assembler.py          # assemble_chunks() — trim silence, normalize, concatenate, export.
tasks/
  tts_tasks.py          # Celery app + tasks: generate_tts, narrate_document.
templates/              # Jinja2 templates.
  base.html             # Layout with sidebar nav.
  index.html            # Dashboard — stats and job list.
  tts.html              # Quick TTS form.
  stt.html              # Speech-to-text transcription form.
  voices.html           # Voice library grid.
  voice_add.html        # Voice creation (design + clone).
  voice_edit.html       # Voice edit form.
  narrate.html          # Document upload and narration.
  job_detail.html       # Job progress with live polling.
  admin_storage.html    # Storage administration.
  error.html            # Styled 404/500 error page.
static/                 # Vendored HTMX, custom CSS, toast/redirect JS.
```

## Configuration

All env vars use the `WEIRDING_` prefix. Defined in `config.py`.

| Variable | Default | Notes |
|---|---|---|
| `WEIRDING_WORK_DIR` | `~/weirding` | Runtime data root (uploads, output, voices, DB) |
| `WEIRDING_PORT` | `8400` | Web server port |
| `WEIRDING_REDIS_URL` | `redis://localhost:6379/1` | Uses DB 1 (not default 0) |
| `WEIRDING_DEVICE` | `auto` | auto/cuda/mps/cpu — auto picks CUDA > MPS > CPU |
| `WEIRDING_MODEL_SIZE` | `auto` | auto/small/large — auto picks large if >= 8GB VRAM (CUDA only; MPS/CPU default to small) |
| `WEIRDING_CHUNK_SIZE_WORDS` | `200` | Lower = less VRAM per chunk |
| `WEIRDING_EPHERGENT_REPO` | parent of the repo root | Directory containing characters_data.py |

## Common Pitfalls

- **pydub.silence**: `detect_leading_silence` is a standalone function from `pydub.silence`, NOT a method on `AudioSegment`. Always import as `from pydub.silence import detect_leading_silence`.
- **Voice slug collisions**: Fixed — `_unique_slug()` appends a counter suffix on UNIQUE constraint collision. No longer raises on duplicate names.
- **Quick TTS response**: Fixed — `/api/tts` now returns an `HTMLResponse` with an `<audio>` tag fragment for HTMX swap.
- **Job progress polling**: Job detail uses HTMX polling (`hx-get` every 3s) to `/api/jobs/{id}/progress`. SSE was removed in Phase 3.
- **Systemd port conflict**: If the server was previously started manually (`uv run app.py`), the process keeps port 8400 even after `systemctl restart weirding-web`. Always kill manually-started processes before using systemd restart.

## UI Conventions

- Dark mode with custom Tailwind colors: `kj-bg`, `kj-card`, `kj-border`, `kj-accent` (purple), `kj-accent2` (teal), `kj-text`, `kj-muted`
- HTMX for all interactivity — no custom JavaScript
- Status badges: running = teal pulse-dot, completed = green, failed = red, queued = yellow
- Voice type badges: ephergent = purple, cloned = blue, designed = green

## Character Data

The 10 Ephergent characters are defined in `characters_data.py` at the repo root (single source of truth). `seed_voices.py` imports from it and populates SQLite on startup. Reference audio lives in `ephergent_voices/*.wav` in the repo root.

## Known Issues

See `TODO.md` for the full list. Open items: no CSRF protection (acceptable for single-user local app).

