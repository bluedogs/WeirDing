# WeirDing

![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License](https://img.shields.io/badge/license-AGPL--3.0-green)
![GPU](https://img.shields.io/badge/GPU-NVIDIA%20required-76b900)

---

Audiobook narration engine powered by [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS). Upload documents, pick a voice, and generate full audiobooks with GPU-accelerated text-to-speech.

WeirDing is a single-user web application built with FastAPI, Celery, and HTMX. It ships with 10 pre-seeded character voices from [The Ephergent](https://ephergent.com) fiction project, and supports creating new voices via voice cloning or voice design.

The name is a nod to the *Weirding Module* from Dune — a device that weaponizes sound and voice. WeirDing does the same, just for audiobooks.

## Documentation

- [API Reference](docs/API.md) — Complete REST API documentation for all endpoints

## Screenshots

![Dashboard](docs/screenshots/dashboard.png)
![Narrate a Document](docs/screenshots/narrate.png)

## Features

- **Document narration** — Upload EPUB or TXT files, split into chapters and chunks, narrate with a single voice
- **Quick TTS** — Type text, pick a voice, get audio instantly
- **Voice library** — Browse, audition, and manage voices
- **Voice creation** — Clone a voice from a reference audio clip, or design one from a text description
- **Full CRUD** — Create, edit, and delete voices and jobs via the UI or JSON API
- **Voice preview** — Audition a voice sample directly from the TTS page before generating
- **Job queue** — Long-running narration jobs processed in the background with real-time progress
- **Health check** — `/health` endpoint reports Redis and database connectivity
- **Dark mode UI** — Gumroad-inspired dark theme with HTMX-driven interactivity (no SPA framework)

## Requirements

| Dependency | Version | Notes |
|---|---|---|
| Python | >= 3.10 | Tested on 3.13 |
| [uv](https://docs.astral.sh/uv/) | latest | Package runner — no pip needed |
| NVIDIA GPU | 4 GB+ VRAM | 12 GB+ recommended for 1.7B models |
| CUDA toolkit | compatible with PyTorch | |
| Redis | any recent | Task broker for Celery |
| ffmpeg | any recent | Audio format conversion (pydub) |
| Nginx | optional | Reverse proxy for production |

## Quick start

### 1. Clone and enter the repo

```bash
git clone https://github.com/BitsofJeremy/WeirDing.git
cd WeirDing
```

### 2. Start Redis

```bash
# If not already running:
sudo systemctl start redis-server
```

### 3. Start the Celery worker

The worker loads the TTS model onto the GPU and processes narration jobs.

```bash
uv run worker.py
```

> The worker runs with `--concurrency=1` because Qwen3-TTS is GPU-bound. One job at a time.

### 4. Start the web server

```bash
uv run app.py
```

Open [http://localhost:8400](http://localhost:8400) in your browser.

## Production deployment

The included `setup.sh` script automates server provisioning:

```bash
bash setup.sh
```

It will:

1. Verify prerequisites (Python, uv, ffmpeg, CUDA)
2. Install and start Redis (if not present)
3. Install Nginx and create a reverse-proxy site config
4. Create the working directory structure (default: `~/weirding/`)
5. Symlink static assets from the repo
6. Create systemd service files (`weirding-web` and `weirding-worker`)

After setup:

```bash
sudo systemctl start weirding-web weirding-worker
sudo systemctl enable weirding-web weirding-worker    # start on boot
```

View logs:

```bash
# Web server — 500 errors, route errors, request/response logs
journalctl -u weirding-web -f

# Celery worker — TTS generation, STT transcription, chunk progress, VRAM usage
journalctl -u weirding-worker -f
```

To view recent entries without following:

```bash
journalctl -u weirding-web -n 50 --no-pager
journalctl -u weirding-worker -n 50 --no-pager
```

## Configuration

All settings are controlled via environment variables with the `WEIRDING_` prefix:

| Variable | Default | Description |
|---|---|---|
| `WEIRDING_WORK_DIR` | `~/weirding` | Root directory for data, uploads, and output |
| `WEIRDING_PORT` | `8400` | Web server port |
| `WEIRDING_HOST` | `0.0.0.0` | Web server bind address |
| `WEIRDING_REDIS_URL` | `redis://localhost:6379/1` | Redis connection URL |
| `WEIRDING_MODEL_SIZE` | `auto` | TTS model size: `auto`, `small` (0.6B), or `large` (1.7B) |
| `WEIRDING_AUDIO_FORMAT` | `mp3` | Output audio format |
| `WEIRDING_AUDIO_BITRATE` | `128k` | Output audio bitrate |
| `WEIRDING_CHUNK_SIZE_WORDS` | `200` | Words per TTS chunk (lower = less VRAM) |
| `WEIRDING_MAX_RETRIES` | `3` | Retry count for failed chunks |
| `WEIRDING_SERVER_NAME` | `weirding.local` | Nginx server name (setup.sh only) |

## Project structure

```
app.py               # FastAPI app entry point (PEP 723)
worker.py            # Celery worker entry point (PEP 723)
config.py            # Configuration with env var overrides
characters_data.py   # Ephergent character voice profiles (shared with seed_voices.py)
models/
  db.py              # SQLite schema (voices, jobs, chapters)
  seed_voices.py     # Seed 10 Ephergent character voices on startup
engine/
  tts.py             # TTSEngine — model lifecycle and generation
  parsers.py         # EPUB and TXT document parsing
  chunker.py         # Sentence-boundary-aware text splitting
  assembler.py       # Audio concatenation and silence trimming
tasks/
  tts_tasks.py       # Celery tasks (generate_tts, narrate_document, transcribe_audio)
templates/
  base.html          # Layout with sidebar nav
  index.html         # Dashboard — stats and job list
  tts.html           # Quick TTS form
  stt.html           # Speech-to-text transcription
  voices.html        # Voice library grid
  voice_add.html     # Voice creation (design + clone)
  voice_edit.html    # Voice edit form
  narrate.html       # Document upload and narration
  job_detail.html    # Job progress with live polling
  admin_storage.html # Storage administration
  error.html         # Styled 404/500 error page
static/
  css/style.css      # Custom styles and animations
  css/toast.css      # Toast notification styles
  js/htmx.min.js     # HTMX 2.0.4 (vendored)
  js/toast.js        # Toast notification listener
  js/redirect.js     # HTMX redirect listener
  favicon.svg        # App favicon
ephergent_voices/    # Reference WAV files for the 10 pre-seeded character voices
setup.sh             # Server provisioning script
update.sh            # Pull latest, restart services
uninstall.sh         # Reverse setup.sh
```

## Architecture

```
Browser (HTMX) ──> FastAPI (port 8400) ──> SQLite (jobs, voices)
                        │
                        ├──> Celery + Redis ──> Worker (GPU)
                        │                          │
                        │                     Qwen3-TTS models
                        │                          │
                        └── Static files      WAV/MP3 output
```

- **FastAPI** serves pages and API endpoints. Templates are rendered server-side with Jinja2. HTMX handles interactivity (form submission, progress polling) without a JavaScript framework.
- **Celery** manages the job queue. The worker runs with `concurrency=1` to serialize GPU access. Long narration jobs update progress in SQLite so the web UI can poll for status.
- **Qwen3-TTS** provides two generation modes:
  - **Voice clone** — reproduce a voice from a reference audio clip + transcript
  - **Voice design** — create a voice from a text description alone
- **SQLite** stores voice metadata, job state, and chapter info. Audio files live on the filesystem.

## Voice creation

### Voice design (no audio needed)

Describe the voice you want in plain text:

> "A warm, authoritative male voice in his 40s with a slight rasp and measured cadence"

The TTS model generates a matching voice using the `VoiceDesign` model variant.

### Voice cloning (reference audio required)

Upload a short audio clip (5-30 seconds) of clear speech along with its transcript. The `Base` model variant reproduces the voice characteristics.

## Supported document formats

| Format | Parser | Notes |
|---|---|---|
| EPUB | ebooklib + BeautifulSoup4 | Chapter detection from spine order |
| TXT | Built-in | Chapters split on blank-line-separated headings |

PDF support is planned for a future release.

## Tech stack

- **[FastAPI](https://fastapi.tiangolo.com/)** — async web framework
- **[HTMX](https://htmx.org/)** — server-driven interactivity
- **[Tailwind CSS](https://tailwindcss.com/)** — utility-first styling (CDN)
- **[Celery](https://docs.celeryq.dev/)** — distributed task queue
- **[Redis](https://redis.io/)** — Celery broker and result backend
- **[aiosqlite](https://github.com/omnilib/aiosqlite)** — async SQLite
- **[Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS)** — text-to-speech models
- **[pydub](https://github.com/jiaaro/pydub)** — audio processing
- **[uv](https://docs.astral.sh/uv/)** — Python package management

## License

GNU AFFERO GENERAL PUBLIC LICENSE
