# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "fastapi>=0.110.0",
#   "uvicorn[standard]>=0.27.0",
#   "jinja2>=3.1.0",
#   "aiosqlite>=0.19.0",
#   "python-multipart>=0.0.6",
#   "celery[redis]>=5.3.0",
#   "torch>=2.0.0",
#   "qwen-tts",
#   "soundfile>=0.12.0",
#   "pydub>=0.25.0",
#   "ebooklib>=0.18",
#   "beautifulsoup4>=4.12.0",
#   "pillow>=10.0.0",
# ]
# ///
"""WeirDing — FastAPI web application for audiobook narration with TTS."""
from __future__ import annotations

import asyncio
import datetime
import io
import json
import logging
import os
import re
import sys
import tempfile
import uuid
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
import uvicorn

# ---------------------------------------------------------------------------
# Ensure the weirding package is importable.
# The repo directory is named 'WeirDing' (not 'weirding'), so on Linux
# (case-sensitive) 'from weirding.X import' won't find it automatically.
# We register the repo root as the 'weirding' package in sys.modules.
# ---------------------------------------------------------------------------
import types as _types
_REPO_DIR = Path(__file__).resolve().parent
_PARENT_DIR = _REPO_DIR.parent
if str(_PARENT_DIR) not in sys.path:
    sys.path.insert(0, str(_PARENT_DIR))
if 'weirding' not in sys.modules:
    _pkg = _types.ModuleType('weirding')
    _pkg.__path__ = [str(_REPO_DIR)]
    _pkg.__package__ = 'weirding'
    _pkg.__file__ = str(_REPO_DIR / '__init__.py')
    sys.modules['weirding'] = _pkg
_PACKAGE_DIR = _REPO_DIR

import subprocess as _subprocess
try:
    _GIT_SHA = _subprocess.check_output(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=str(_PACKAGE_DIR),
        stderr=_subprocess.DEVNULL,
    ).decode().strip()
except Exception:
    _GIT_SHA = "unknown"

from weirding.config import (
    APP_VERSION,
    AUDIO_BITRATE,
    DB_PATH,
    EPHERGENT_REPO,
    HOST,
    OUTPUT_DIR,
    PORT,
    REDIS_URL,
    UPLOAD_DIR,
    VOICE_DIR,
    CHUNK_SIZE_WORDS,
    AUDIO_FORMAT,
    ensure_dirs,
)
from weirding.models.db import get_db, init_db
from weirding.models.seed_voices import seed_voices
from weirding.engine.parsers import parse_document
from weirding.engine.chunker import split_into_chunks
from weirding.tasks.tts_tasks import generate_tts, narrate_document, regenerate_chapter, transcribe_audio

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger("weirding")

# ---------------------------------------------------------------------------
# Jinja2 templates
# ---------------------------------------------------------------------------
_TEMPLATE_DIR = _PACKAGE_DIR / "templates"
templates = Jinja2Templates(directory=str(_TEMPLATE_DIR))
templates.env.globals["app_version"] = f"{APP_VERSION}+{_GIT_SHA}"


# ---------------------------------------------------------------------------
# Jinja2 custom filters
# ---------------------------------------------------------------------------
def _basename_filter(path: str | None) -> str:
    """Return the filename portion of a path (for audio URLs)."""
    if not path:
        return ""
    return Path(path).name


async def _unique_slug(db: "aiosqlite.Connection", base_slug: str) -> str:
    """Append numeric suffix until slug is unique in voices table."""
    slug = base_slug
    n = 1
    while True:
        rows = await db.execute_fetchall("SELECT id FROM voices WHERE slug = ?", (slug,))
        if not rows:
            return slug
        slug = f"{base_slug}_{n}"
        n += 1


# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(application: FastAPI):
    """Startup: create directories, initialise DB, seed voices."""
    ensure_dirs()
    await init_db(DB_PATH)
    seed_voices(DB_PATH, EPHERGENT_REPO, VOICE_DIR)
    yield


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

# Ensure data directories exist before StaticFiles validates them
ensure_dirs()

app = FastAPI(title="WeirDing", lifespan=lifespan)

# Register custom Jinja2 filters
templates.env.filters["basename"] = _basename_filter

# Static file mounts
app.mount("/static", StaticFiles(directory=str(_PACKAGE_DIR / "static")), name="static")
app.mount("/static/voice-images", StaticFiles(directory=str(VOICE_DIR)), name="voice_images")
app.mount("/audio/voices", StaticFiles(directory=str(VOICE_DIR)), name="voice_audio")
app.mount("/audio/output", StaticFiles(directory=str(OUTPUT_DIR)), name="output_audio")


# ---------------------------------------------------------------------------
# Exception handlers
# ---------------------------------------------------------------------------


@app.exception_handler(404)
async def not_found_handler(request: Request, exc):
    return templates.TemplateResponse(
        "error.html",
        {"request": request, "status_code": 404, "title": "Page Not Found",
         "detail": "The page you're looking for doesn't exist."},
        status_code=404,
    )


@app.exception_handler(500)
async def server_error_handler(request: Request, exc):
    return templates.TemplateResponse(
        "error.html",
        {"request": request, "status_code": 500, "title": "Server Error",
         "detail": "Something went wrong. Check the logs."},
        status_code=500,
    )


# ---------------------------------------------------------------------------
# Page routes (HTML)
# ---------------------------------------------------------------------------


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    """Dashboard with recent jobs and voice count stats."""
    db = await get_db(DB_PATH)
    try:
        jobs = await db.execute_fetchall(
            """SELECT j.*, v.name AS voice_name
               FROM jobs j LEFT JOIN voices v ON j.voice_id = v.id
               ORDER BY j.created_at DESC LIMIT 20"""
        )
        voices = await db.execute_fetchall("SELECT * FROM voices ORDER BY name")
    finally:
        await db.close()
    return templates.TemplateResponse("index.html", {
        "request": request,
        "jobs": jobs,
        "voices": voices,
    })


@app.get("/tts", response_class=HTMLResponse)
async def tts_page(request: Request):
    """Quick TTS page with voice selector."""
    db = await get_db(DB_PATH)
    try:
        voices = await db.execute_fetchall("SELECT * FROM voices ORDER BY name")
        # Query active jobs (queued or running)
        active_jobs = await db.execute_fetchall(
            "SELECT COUNT(*) as count FROM jobs WHERE status IN ('queued', 'running')"
        )
        active_jobs_count = active_jobs[0]["count"] if active_jobs else 0
    finally:
        await db.close()
    return templates.TemplateResponse("tts.html", {
        "request": request,
        "voices": voices,
        "active_jobs_count": active_jobs_count,
    })


@app.get("/stt", response_class=HTMLResponse)
async def page_stt(request: Request):
    """Quick speech-to-text page."""
    return templates.TemplateResponse("stt.html", {"request": request})


@app.get("/voices", response_class=HTMLResponse)
async def voices_page(request: Request):
    """Voice library listing with audio preview."""
    db = await get_db(DB_PATH)
    try:
        voices = await db.execute_fetchall("SELECT * FROM voices ORDER BY name")
    finally:
        await db.close()
    return templates.TemplateResponse("voices.html", {
        "request": request,
        "voices": voices,
    })


@app.get("/voices/add", response_class=HTMLResponse)
async def voice_add_page(request: Request):
    """Add voice form (design or clone)."""
    return templates.TemplateResponse("voice_add.html", {"request": request})


@app.get("/voices/{voice_id}/edit", response_class=HTMLResponse)
async def voice_edit_page(request: Request, voice_id: int):
    """Voice edit form. Redirects to /voices if voice is ephergent."""
    db = await get_db(DB_PATH)
    try:
        rows = await db.execute_fetchall("SELECT * FROM voices WHERE id = ?", (voice_id,))
        voice = rows[0] if rows else None
    finally:
        await db.close()
    if not voice:
        return HTMLResponse("Voice not found", status_code=404)
    if voice["voice_type"] == "ephergent":
        return RedirectResponse("/voices", status_code=303)
    return templates.TemplateResponse("voice_edit.html", {"request": request, "voice": voice})


@app.get("/narrate", response_class=HTMLResponse)
async def narrate_page(request: Request):
    """Document upload and narration config."""
    db = await get_db(DB_PATH)
    try:
        voices = await db.execute_fetchall("SELECT * FROM voices ORDER BY name")
    finally:
        await db.close()
    return templates.TemplateResponse("narrate.html", {
        "request": request,
        "voices": voices,
    })


@app.get("/jobs/{job_id}", response_class=HTMLResponse)
async def job_detail_page(request: Request, job_id: int):
    """Job detail page with HTMX progress polling."""
    db = await get_db(DB_PATH)
    try:
        rows = await db.execute_fetchall(
            """SELECT j.*, v.name AS voice_name
               FROM jobs j LEFT JOIN voices v ON j.voice_id = v.id
               WHERE j.id = ?""",
            (job_id,),
        )
        job = rows[0] if rows else None
        chapters = await db.execute_fetchall(
            "SELECT * FROM chapters WHERE job_id = ? ORDER BY idx", (job_id,)
        )
    finally:
        await db.close()
    return templates.TemplateResponse("job_detail.html", {
        "request": request,
        "job": job,
        "chapters": chapters,
    })


# ---------------------------------------------------------------------------
# API routes
# ---------------------------------------------------------------------------


@app.get("/health")
async def health_check():
    """Health check: verifies Redis connectivity and returns status."""
    import redis as redis_lib
    health = {"status": "ok", "redis": "ok", "db": "ok", "version": APP_VERSION, "git_sha": _GIT_SHA}
    # Check Redis
    try:
        r = redis_lib.from_url(REDIS_URL)
        r.ping()
    except Exception as e:
        health["redis"] = f"error: {e}"
        health["status"] = "degraded"
    # Check DB
    try:
        db = await get_db(DB_PATH)
        try:
            await db.execute("SELECT 1")
        finally:
            await db.close()
    except Exception as e:
        health["db"] = f"error: {e}"
        health["status"] = "degraded"
    return health


@app.post("/api/tts")
async def api_tts(
    text: str = Form(...),
    voice_id: int = Form(...),
    audio_format: str = Form("wav"),
):
    """Quick TTS generation. Dispatches Celery task and waits for result."""
    logger.info("=== LAYER 1: FastAPI received TTS request ===")
    logger.info(f"  text length: {len(text)} chars")
    logger.info(f"  voice_id: {voice_id}, audio_format: {audio_format}")

    db = await get_db(DB_PATH)
    try:
        rows = await db.execute_fetchall("SELECT * FROM voices WHERE id = ?", (voice_id,))
        voice = rows[0] if rows else None
    finally:
        await db.close()

    if not voice:
        logger.error(f"  Voice {voice_id} not found in database")
        return HTMLResponse("Voice not found", status_code=404)

    logger.info(f"  Voice found: {voice['name']} (type={voice['voice_type']})")

    logger.info("=== LAYER 2: Dispatching Celery task ===")
    result = generate_tts.delay(
        text=text,
        voice_id=voice["id"],
        voice_type=voice["voice_type"],
        voice_description=voice["description"],
        ref_audio_path=voice["ref_audio_path"] or "",
        ref_text=voice["ref_text"] or "",
        audio_format=audio_format,
    )
    logger.info(f"  Task ID: {result.id}")

    logger.info("  Waiting for task result (timeout=120s)...")
    try:
        output = result.get(timeout=120)
        logger.info(f"  Task completed successfully: {output}")
    except Exception as exc:
        logger.error(f"  Task failed with exception: {exc}", exc_info=True)
        return HTMLResponse(f"TTS generation failed: {exc}", status_code=500)

    output_path = output.get("output_path")
    if not output_path or not Path(output_path).exists():
        return HTMLResponse("Generated audio file not found", status_code=500)

    # Persist clip record
    db = await get_db(DB_PATH)
    try:
        await db.execute(
            "INSERT INTO tts_clips (text, voice_id, voice_name, audio_path, audio_format) VALUES (?, ?, ?, ?, ?)",
            (text, voice["id"], voice["name"], output_path, audio_format),
        )
        await db.commit()
    finally:
        await db.close()

    filename = Path(output_path).name
    audio_url = f"/audio/output/{filename}"
    mime_types = {"wav": "audio/wav", "mp3": "audio/mpeg", "m4a": "audio/mp4", "ogg": "audio/ogg"}
    mime = mime_types.get(audio_format.lower(), "audio/wav")

    html = f"""
    <div class="mt-4 p-4 bg-kj-card border border-kj-border rounded-lg">
        <div class="flex items-center justify-between mb-2">
            <span class="text-kj-text font-medium">Generated Audio</span>
            <a href="{audio_url}" download="{filename}"
               class="text-kj-accent hover:text-kj-accent2 text-sm">
                Download {audio_format.upper()}
            </a>
        </div>
        <audio controls class="w-full" autoplay>
            <source src="{audio_url}" type="{mime}">
            Your browser does not support the audio element.
        </audio>
    </div>
    """

    return HTMLResponse(html, headers={
        "HX-Trigger": json.dumps({
            "refreshHistory": True,
            "showToast": {"message": "Audio generated successfully", "type": "success"}
        }),
    })


@app.get("/api/tts/clips", response_class=HTMLResponse)
async def api_tts_clips():
    """HTML fragment: recent TTS clip history list."""
    db = await get_db(DB_PATH)
    try:
        clips = await db.execute_fetchall(
            "SELECT * FROM tts_clips ORDER BY created_at DESC LIMIT 20"
        )
    finally:
        await db.close()

    if not clips:
        return HTMLResponse('<p class="text-kj-muted text-sm text-center py-4">No clips yet.</p>')

    rows_html = ""
    for clip in clips:
        filename = Path(clip["audio_path"]).name
        preview = clip["text"][:80] + ("..." if len(clip["text"]) > 80 else "")
        ts = str(clip["created_at"])[:16]
        rows_html += f"""
        <div class="flex items-center gap-3 p-3 bg-kj-bg rounded-lg">
            <div class="flex-1 min-w-0">
                <p class="text-kj-text text-sm truncate">{preview}</p>
                <p class="text-kj-muted text-xs mt-0.5">{clip["voice_name"]} &middot; {clip["audio_format"].upper()} &middot; {ts}</p>
            </div>
            <audio controls preload="none" class="h-8 w-44 shrink-0">
                <source src="/audio/output/{filename}">
            </audio>
            <a href="/audio/output/{filename}" download="{filename}"
               class="text-kj-accent hover:text-kj-accent2 shrink-0 text-sm" title="Download">&#8595;</a>
            <button hx-delete="/api/tts/clips/{clip["id"]}"
                    hx-target="closest div.flex"
                    hx-swap="outerHTML swap:0.2s"
                    class="text-red-400 hover:text-red-300 shrink-0 text-xs font-bold" title="Delete">&#x2715;</button>
        </div>"""

    return HTMLResponse(f'<div class="space-y-2">{rows_html}</div>')


@app.delete("/api/tts/clips/{clip_id}")
async def api_tts_clip_delete(clip_id: int):
    """Delete a TTS clip record and its audio file."""
    db = await get_db(DB_PATH)
    try:
        rows = await db.execute_fetchall(
            "SELECT audio_path FROM tts_clips WHERE id = ?", (clip_id,)
        )
        if rows and rows[0]["audio_path"]:
            Path(rows[0]["audio_path"]).unlink(missing_ok=True)
        await db.execute("DELETE FROM tts_clips WHERE id = ?", (clip_id,))
        await db.commit()
    finally:
        await db.close()
    return HTMLResponse("", status_code=200)


@app.get("/api/tts/voice-preview", response_class=HTMLResponse)
async def api_tts_voice_preview(voice_id: int):
    """Return an audio player fragment for the selected voice sample."""
    db = await get_db(DB_PATH)
    try:
        rows = await db.execute_fetchall(
            "SELECT sample_audio_path FROM voices WHERE id = ?", (voice_id,)
        )
    finally:
        await db.close()
    if not rows or not rows[0]["sample_audio_path"]:
        return HTMLResponse("")
    filename = Path(rows[0]["sample_audio_path"]).name
    return HTMLResponse(
        f'<audio controls preload="none" class="w-full mt-1">\n'
        f'  <source src="/audio/voices/{filename}" type="audio/wav">\n'
        f'</audio>'
    )


@app.post("/api/voices/design")
async def api_voice_design(
    name: str = Form(...),
    description: str = Form(...),
    speaking_style: str = Form(""),
):
    """Create a voice by design. Generates a sample, saves to DB."""
    if not name.strip():
        return HTMLResponse("Voice name cannot be blank", status_code=422)

    base_slug = re.sub(r"[^\w]", "_", name.lower()).strip("_") or "voice"

    # Check for unique slug in DB
    db = await get_db(DB_PATH)
    try:
        slug = await _unique_slug(db, base_slug)
    finally:
        await db.close()

    # Generate a sample clip with the voice design
    sample_text = "Hello, this is a sample of my voice. I hope you enjoy it."
    result = generate_tts.delay(
        text=sample_text,
        voice_id=0,
        voice_type="designed",
        voice_description=description,
    )

    try:
        output = result.get(timeout=120)
    except Exception as exc:
        return HTMLResponse(f"Voice sample generation failed: {exc}", status_code=500)

    # Move sample to voice directory
    src = Path(output["output_path"])
    sample_path = VOICE_DIR / f"{slug}_sample.wav"
    src.rename(sample_path)

    db = await get_db(DB_PATH)
    try:
        await db.execute(
            """INSERT INTO voices (name, slug, description, voice_type, sample_audio_path, speaking_style)
               VALUES (?, ?, ?, 'designed', ?, ?)""",
            (name, slug, description, str(sample_path), speaking_style),
        )
        await db.commit()
    finally:
        await db.close()

    return HTMLResponse("", status_code=204, headers={
        "HX-Redirect": "/voices",
        "HX-Trigger": json.dumps({"showToast": {"message": "Voice created successfully", "type": "success"}}),
    })


@app.post("/api/voices/clone")
async def api_voice_clone(
    name: str = Form(...),
    description: str = Form(""),
    ref_text: str = Form(...),
    ref_audio: UploadFile = File(...),
):
    """Create a voice by cloning. Saves ref audio, generates sample, saves to DB."""
    if not name.strip():
        return HTMLResponse("Voice name cannot be blank", status_code=422)

    base_slug = re.sub(r"[^\w]", "_", name.lower()).strip("_") or "voice"

    # Check for unique slug in DB
    db = await get_db(DB_PATH)
    try:
        slug = await _unique_slug(db, base_slug)
    finally:
        await db.close()

    # Save uploaded reference audio
    ref_path = VOICE_DIR / f"{slug}_ref.wav"
    content = await ref_audio.read()
    ref_path.write_bytes(content)

    # Generate a sample clip using voice cloning
    sample_text = "Hello, this is a sample of my cloned voice."
    result = generate_tts.delay(
        text=sample_text,
        voice_id=0,
        voice_type="cloned",
        voice_description=description,
        ref_audio_path=str(ref_path),
        ref_text=ref_text,
    )

    try:
        output = result.get(timeout=120)
    except Exception as exc:
        return HTMLResponse(f"Voice sample generation failed: {exc}", status_code=500)

    # Move sample to voice directory
    src = Path(output["output_path"])
    sample_path = VOICE_DIR / f"{slug}_sample.wav"
    src.rename(sample_path)

    db = await get_db(DB_PATH)
    try:
        await db.execute(
            """INSERT INTO voices (name, slug, description, voice_type, sample_audio_path,
               ref_audio_path, ref_text)
               VALUES (?, ?, ?, 'cloned', ?, ?, ?)""",
            (name, slug, description, str(sample_path), str(ref_path), ref_text),
        )
        await db.commit()
    finally:
        await db.close()

    return HTMLResponse("", status_code=204, headers={
        "HX-Redirect": "/voices",
        "HX-Trigger": json.dumps({"showToast": {"message": "Voice cloned successfully", "type": "success"}}),
    })


@app.post("/api/voices/{voice_id}/update")
async def api_voice_update(
    voice_id: int,
    name: str = Form(...),
    description: str = Form(""),
    speaking_style: str = Form(""),
):
    """Update name, description, and speaking_style for a cloned or designed voice."""
    db = await get_db(DB_PATH)
    try:
        rows = await db.execute_fetchall("SELECT voice_type FROM voices WHERE id = ?", (voice_id,))
        if not rows:
            return HTMLResponse("Voice not found", status_code=404)
        if rows[0]["voice_type"] == "ephergent":
            return HTMLResponse("Ephergent voices cannot be edited", status_code=403)
        if not name.strip():
            return HTMLResponse("Voice name cannot be blank", status_code=422)
        await db.execute(
            "UPDATE voices SET name=?, description=?, speaking_style=? WHERE id=?",
            (name, description, speaking_style, voice_id),
        )
        await db.commit()
    finally:
        await db.close()
    return HTMLResponse("", status_code=204, headers={
        "HX-Redirect": "/voices",
        "HX-Trigger": json.dumps({"showToast": {"message": "Voice updated", "type": "success"}}),
    })


@app.delete("/api/voices/{voice_id}")
async def api_voice_delete(voice_id: int):
    """Delete a user-created voice. Ephergent voices are protected."""
    db = await get_db(DB_PATH)
    try:
        rows = await db.execute_fetchall("SELECT * FROM voices WHERE id = ?", (voice_id,))
        if not rows:
            return HTMLResponse("Voice not found", status_code=404)
        voice = rows[0]
        if voice["voice_type"] == "ephergent":
            return HTMLResponse("Ephergent voices cannot be deleted", status_code=403)
        for col in ("sample_audio_path", "ref_audio_path"):
            p = voice[col]
            if p and Path(p).exists():
                Path(p).unlink(missing_ok=True)
        await db.execute("DELETE FROM voices WHERE id = ?", (voice_id,))
        await db.commit()
    finally:
        await db.close()
    return HTMLResponse("", status_code=200, headers={
        "HX-Trigger": json.dumps({"showToast": {"message": "Voice deleted", "type": "success"}}),
    })


@app.get("/api/voices")
async def api_voices_list():
    """JSON list of all voices ordered by name."""
    db = await get_db(DB_PATH)
    try:
        rows = await db.execute_fetchall("SELECT * FROM voices ORDER BY name")
    finally:
        await db.close()
    return [dict(r) for r in rows]


@app.get("/api/voices/{voice_id}")
async def api_voice_get(voice_id: int):
    """JSON detail for a single voice."""
    db = await get_db(DB_PATH)
    try:
        rows = await db.execute_fetchall("SELECT * FROM voices WHERE id = ?", (voice_id,))
    finally:
        await db.close()
    if not rows:
        return HTMLResponse("Voice not found", status_code=404)
    return dict(rows[0])


@app.get("/api/jobs")
async def api_jobs_list():
    """JSON list of all jobs newest first, with voice_name joined."""
    db = await get_db(DB_PATH)
    try:
        rows = await db.execute_fetchall(
            """SELECT j.*, v.name AS voice_name
               FROM jobs j LEFT JOIN voices v ON j.voice_id = v.id
               ORDER BY j.created_at DESC"""
        )
    finally:
        await db.close()
    return [dict(r) for r in rows]


@app.get("/api/jobs/{job_id}")
async def api_job_get(job_id: int):
    """JSON detail for a single job with voice_name joined."""
    db = await get_db(DB_PATH)
    try:
        rows = await db.execute_fetchall(
            """SELECT j.*, v.name AS voice_name
               FROM jobs j LEFT JOIN voices v ON j.voice_id = v.id
               WHERE j.id = ?""",
            (job_id,),
        )
    finally:
        await db.close()
    if not rows:
        return HTMLResponse("Job not found", status_code=404)
    return dict(rows[0])


@app.post("/api/narrate/preview", response_class=HTMLResponse)
async def api_narrate_preview(document: UploadFile = File(...)):
    """Parse uploaded document and return chapter checklist HTML fragment."""
    suffix = Path(document.filename or "file").suffix.lower()
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await document.read())
        tmp_path = Path(tmp.name)
    try:
        chapters = parse_document(tmp_path)
    except Exception as e:
        return HTMLResponse(f'<p class="text-red-400 text-sm">Parse error: {e}</p>')
    finally:
        tmp_path.unlink(missing_ok=True)

    MIN_WORDS = 50
    rows = ""
    for i, ch in enumerate(chapters):
        auto_skip = ch.word_count < MIN_WORDS
        checked = "" if auto_skip else "checked"
        muted = "opacity-40" if auto_skip else ""
        note = f" — skipped by default ({ch.word_count} words)" if auto_skip else f" ({ch.word_count:,} words)"
        rows += f"""
        <label class="flex items-center gap-2 text-sm {muted}">
          <input type="checkbox" name="include_chapter_idx" value="{i}" {checked}
                 class="accent-kj-accent">
          <span>{ch.title or f"Chapter {i}"}{note}</span>
        </label>"""

    total_words = sum(ch.word_count for ch in chapters)
    return HTMLResponse(f"""
    <div class="mt-3 p-4 bg-kj-bg border border-kj-border rounded-lg space-y-2">
      <div class="flex items-center justify-between mb-2">
        <p class="text-sm font-medium text-kj-muted">
          {len(chapters)} chapters detected &middot; {total_words:,} words total
        </p>
        <div class="flex gap-3 text-xs text-kj-muted">
          <button type="button" onclick="this.closest('.space-y-2').querySelectorAll('input[type=checkbox]').forEach(c=>c.checked=true)">All</button>
          <button type="button" onclick="this.closest('.space-y-2').querySelectorAll('input[type=checkbox]').forEach(c=>c.checked=false)">None</button>
        </div>
      </div>
      {rows}
    </div>""")


@app.post("/api/narrate")
async def api_narrate(
    voice_id: int = Form(...),
    scope: str = Form("document"),
    scope_index: int | None = Form(None),
    audio_format: str = Form(AUDIO_FORMAT),
    document: UploadFile = File(...),
    author: str = Form(""),
    cover_art: UploadFile | None = None,
    include_chapter_idx: list[int] = Form([]),
):
    """Start a narration job. Parses document, creates job in DB, dispatches Celery task."""
    # Save uploaded document
    doc_filename = document.filename or "document"
    doc_path = UPLOAD_DIR / f"{uuid.uuid4().hex}_{doc_filename}"
    content = await document.read()
    doc_path.write_bytes(content)

    # Save cover art if provided
    cover_path = ""
    if cover_art and cover_art.filename:
        cover_ext = Path(cover_art.filename).suffix.lower()
        if cover_ext in (".jpg", ".jpeg", ".png"):
            cover_filename = f"cover_{uuid.uuid4().hex}{cover_ext}"
            cover_save_path = UPLOAD_DIR / cover_filename
            cover_save_path.write_bytes(await cover_art.read())
            cover_path = str(cover_save_path)

    # Parse document into chapters
    chapters = parse_document(doc_path)
    if not chapters:
        return HTMLResponse("No content could be extracted from the document.", status_code=400)

    # Load voice info
    db = await get_db(DB_PATH)
    try:
        rows = await db.execute_fetchall("SELECT * FROM voices WHERE id = ?", (voice_id,))
        voice = rows[0] if rows else None
        if not voice:
            return HTMLResponse("Voice not found", status_code=404)

        # Determine which chapters to process based on scope
        if scope == "chapter" and scope_index is not None:
            if not (0 <= scope_index < len(chapters)):
                return HTMLResponse(
                    f"Invalid chapter index {scope_index}",
                    status_code=400,
                    headers={
                        "HX-Trigger": json.dumps({
                            "showToast": {
                                "message": f"Invalid chapter index. Document has {len(chapters)} chapter(s).",
                                "type": "error"
                            }
                        })
                    }
                )

        # Build chunks per chapter to track boundaries for per-chapter audio
        all_chunks: list[str] = []
        chapter_boundaries: list[dict] = []

        if scope == "chapter" and scope_index is not None:
            chapters_with_orig_idx = [(scope_index, chapters[scope_index])]
        else:
            chapters_with_orig_idx = list(enumerate(chapters))

        # Filter to user-selected chapters (only when preview was used and scope != chapter)
        if include_chapter_idx and scope != "chapter":
            selected = set(include_chapter_idx)
            chapters_with_orig_idx = [(i, ch) for i, ch in chapters_with_orig_idx if i in selected]
            if not chapters_with_orig_idx:
                return HTMLResponse(
                    "No chapters selected.",
                    status_code=400,
                    headers={"HX-Trigger": json.dumps({"showToast": {"message": "No chapters selected.", "type": "error"}})},
                )

        for orig_idx, ch in chapters_with_orig_idx:
            ch_chunks = split_into_chunks(ch.text, CHUNK_SIZE_WORDS)
            start = len(all_chunks)
            all_chunks.extend(ch_chunks)
            chapter_boundaries.append({
                "orig_idx": orig_idx,
                "title": ch.title,
                "start_chunk": start,
                "end_chunk": len(all_chunks),
            })
        chunks = all_chunks

        # Create job record
        cursor = await db.execute(
            """INSERT INTO jobs (title, voice_id, source_path, audio_format, total_chunks, scope, scope_index, author, cover_path)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (doc_filename, voice_id, str(doc_path), audio_format, len(chunks), scope, scope_index, author, cover_path),
        )
        job_id = cursor.lastrowid

        # Insert chapter records (only for chapters being narrated)
        for ch_info in chapter_boundaries:
            orig_idx = ch_info["orig_idx"]
            ch = chapters[orig_idx]
            await db.execute(
                "INSERT INTO chapters (job_id, idx, title, word_count, text) VALUES (?, ?, ?, ?, ?)",
                (job_id, orig_idx, ch.title, ch.word_count, ch.text),
            )

        await db.commit()

        # Dispatch Celery task
        task = narrate_document.delay(
            job_id=job_id,
            chunks=chunks,
            voice_type=voice["voice_type"],
            voice_description=voice["description"] or "",
            ref_audio_path=voice["ref_audio_path"] or "",
            ref_text=voice["ref_text"] or "",
            audio_format=audio_format,
            job_title=doc_filename,
            chapter_boundaries=chapter_boundaries,
            author=author,
            cover_path=cover_path,
        )

        # Store Celery task ID
        await db.execute(
            "UPDATE jobs SET celery_task_id = ? WHERE id = ?",
            (task.id, job_id),
        )
        await db.commit()
    finally:
        await db.close()

    return HTMLResponse("", status_code=202, headers={
        "HX-Trigger": json.dumps({
            "showToast": {"message": "Narration job queued. Redirecting...", "type": "info"},
            "redirectTo": {"url": f"/jobs/{job_id}"}
        })
    })


@app.post("/api/jobs/{job_id}/cancel")
async def api_job_cancel(request: Request, job_id: int):
    """Cancel a running job. Revokes Celery task and updates DB."""
    db = await get_db(DB_PATH)
    try:
        rows = await db.execute_fetchall(
            "SELECT celery_task_id, status FROM jobs WHERE id = ?", (job_id,)
        )
        if not rows:
            return HTMLResponse("Job not found", status_code=404)

        job = rows[0]
        if job["status"] not in ("queued", "running"):
            return RedirectResponse(f"/jobs/{job_id}", status_code=303)

        # Revoke the Celery task
        celery_task_id = job["celery_task_id"]
        if celery_task_id:
            from weirding.tasks.tts_tasks import app as celery_app
            celery_app.control.revoke(celery_task_id, terminate=True)

        await db.execute(
            "UPDATE jobs SET status = 'cancelled' WHERE id = ?", (job_id,)
        )
        await db.commit()
    finally:
        await db.close()

    return RedirectResponse(f"/jobs/{job_id}", status_code=303)


@app.delete("/api/jobs/{job_id}")
async def api_job_delete(job_id: int):
    """Delete a job record and its output file. Active jobs must be cancelled first."""
    db = await get_db(DB_PATH)
    try:
        rows = await db.execute_fetchall(
            "SELECT status, output_path FROM jobs WHERE id = ?", (job_id,)
        )
        if not rows:
            return HTMLResponse("Job not found", status_code=404)
        job = rows[0]
        if job["status"] in ("queued", "running"):
            return HTMLResponse("Cancel the job before deleting", status_code=400)

        if job["output_path"] and Path(job["output_path"]).exists():
            Path(job["output_path"]).unlink(missing_ok=True)

        await db.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        await db.commit()
    finally:
        await db.close()

    return HTMLResponse("", status_code=200, headers={
        "HX-Redirect": "/",
        "HX-Trigger": json.dumps({"showToast": {"message": "Job deleted", "type": "success"}}),
    })


@app.get("/api/jobs/{job_id}/progress")
async def api_job_progress(job_id: int) -> HTMLResponse:
    """Return HTML fragment with job progress bar and status."""
    db = await get_db(DB_PATH)
    try:
        job_rows = await db.execute_fetchall(
            "SELECT * FROM jobs WHERE id = ?", (job_id,)
        )
        if not job_rows:
            return HTMLResponse("Job not found", status_code=404)

        job = job_rows[0]
        completed = job["completed_chunks"] or 0
        total = job["total_chunks"] or 0
        status = job["status"]

        progress_pct = int((completed / total * 100) if total > 0 else 0)

        # Calculate ETA
        eta_text = ""
        if status == "running" and completed > 0 and total > completed:
            if job["created_at"]:
                try:
                    import datetime
                    created = datetime.datetime.fromisoformat(job["created_at"].replace("Z", "+00:00"))
                    elapsed_seconds = (datetime.datetime.now(datetime.timezone.utc) - created).total_seconds()
                    if elapsed_seconds > 0:
                        seconds_per_chunk = elapsed_seconds / completed
                        remaining_seconds = seconds_per_chunk * (total - completed)
                        remaining_mins = int(remaining_seconds / 60)
                        if remaining_mins > 0:
                            eta_text = f"~{remaining_mins}m remaining"
                except Exception:
                    pass

        status_color = {
            "queued": "bg-yellow-500/10 text-yellow-400 border-yellow-500/30",
            "running": "bg-teal-500/10 text-teal-400 border-teal-500/30",
            "completed": "bg-green-500/10 text-green-400 border-green-500/30",
            "failed": "bg-red-500/10 text-red-400 border-red-500/30",
        }.get(status, "bg-kj-card text-kj-text")

        status_label = {
            "queued": "Queued",
            "running": "Running",
            "completed": "Completed",
            "failed": "Failed",
        }.get(status, status.title())

        html = f"""
        <div class="progress-section">
          <div class="flex justify-between items-center mb-2">
            <span class="text-sm font-medium">
              <span class="inline-block px-2 py-1 rounded border {status_color}">
                {status_label}
              </span>
            </span>
            <span class="text-sm text-kj-muted">{completed} / {total} chunks</span>
          </div>
          <progress class="w-full h-2 rounded bg-kj-border" value="{completed}" max="{total}"></progress>
          <div class="flex justify-between items-center mt-2">
            <span class="text-xs text-kj-muted">{progress_pct}% complete</span>
            <span class="text-xs text-kj-muted">{eta_text}</span>
          </div>
        </div>
        """

        headers = {}
        # Emit HX-Trigger when job is complete or failed
        if status in ("completed", "failed"):
            headers["HX-Trigger"] = json.dumps({"job:complete": True})

        return HTMLResponse(html, headers=headers)
    finally:
        await db.close()


@app.get("/api/jobs/{job_id}/chapters/{chapter_id}/download")
async def api_chapter_download(job_id: int, chapter_id: int):
    """Download a single chapter's audio file."""
    db = await get_db(DB_PATH)
    try:
        rows = await db.execute_fetchall(
            "SELECT * FROM chapters WHERE id = ? AND job_id = ?", (chapter_id, job_id)
        )
    finally:
        await db.close()
    if not rows:
        return HTMLResponse("Chapter not found", status_code=404)
    chapter = rows[0]
    audio_path = chapter["audio_path"]
    if not audio_path or not Path(audio_path).exists():
        return HTMLResponse("Chapter audio not available", status_code=404)
    ext = Path(audio_path).suffix.lstrip(".")
    title = chapter["title"] or f"Chapter {chapter['idx'] + 1}"
    safe_title = re.sub(r"[^\w\s-]", "", title).strip() or "chapter"
    download_name = f"{chapter['idx']:03d}_{safe_title}.{ext}"
    media_types = {"mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg", "flac": "audio/flac"}
    return FileResponse(
        audio_path,
        media_type=media_types.get(ext, "application/octet-stream"),
        filename=download_name,
    )


@app.get("/api/jobs/{job_id}/download/zip")
async def api_job_download_zip(job_id: int):
    """Download all chapter audio files as a ZIP archive."""
    import io
    import zipfile
    db = await get_db(DB_PATH)
    try:
        job_rows = await db.execute_fetchall(
            "SELECT title, audio_format FROM jobs WHERE id = ?", (job_id,)
        )
        chapter_rows = await db.execute_fetchall(
            "SELECT * FROM chapters WHERE job_id = ? AND audio_path IS NOT NULL ORDER BY idx",
            (job_id,),
        )
    finally:
        await db.close()
    if not job_rows:
        return HTMLResponse("Job not found", status_code=404)
    chapters_with_audio = [c for c in chapter_rows if c["audio_path"] and Path(c["audio_path"]).exists()]
    if not chapters_with_audio:
        return HTMLResponse("No chapter audio files available", status_code=404)
    job = job_rows[0]
    ext = job["audio_format"] or "mp3"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for ch in chapters_with_audio:
            title = ch["title"] or f"Chapter {ch['idx'] + 1}"
            safe_title = re.sub(r"[^\w\s-]", "", title).strip() or "chapter"
            filename = f"{ch['idx']:03d}_{safe_title}.{ext}"
            zf.write(ch["audio_path"], filename)
    buf.seek(0)
    job_title = re.sub(r"[^\w\s-]", "", job["title"] or "audiobook").strip()
    zip_name = f"{job_title}_chapters.zip"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{zip_name}"'},
    )


@app.post("/api/jobs/{job_id}/rebuild-audiobook")
async def api_rebuild_audiobook(job_id: int):
    """Rebuild full audiobook from all current chapter audio files."""
    db = await get_db(DB_PATH)
    try:
        job_rows = await db.execute_fetchall(
            "SELECT * FROM jobs WHERE id = ?", (job_id,)
        )
        if not job_rows:
            return HTMLResponse("Job not found", status_code=404)
        job = job_rows[0]

        # Get all chapters with audio_path, ordered by idx
        ch_rows = await db.execute_fetchall(
            "SELECT * FROM chapters WHERE job_id = ? AND audio_path IS NOT NULL ORDER BY idx",
            (job_id,),
        )
        if not ch_rows:
            return HTMLResponse("No chapter audio files available", status_code=400)

        # Build a map of chapter idx -> path, verify files exist, and sort by idx
        chapter_idx_to_path = {}
        missing_chapters = []
        for ch in ch_rows:
            ch_path = Path(ch["audio_path"])
            ch_idx = ch["idx"]
            if ch_path.exists():
                chapter_idx_to_path[ch_idx] = ch_path
            else:
                missing_chapters.append(ch_idx)

        if missing_chapters:
            logger.warning(
                f"Job {job_id}: Missing chapter audio files for indices {missing_chapters}. "
                f"Continuing with available chapters."
            )

        if not chapter_idx_to_path:
            return HTMLResponse("No chapter audio files exist on disk", status_code=400)

        # Sort chapters by index to ensure sequential assembly
        chapter_files = [chapter_idx_to_path[idx] for idx in sorted(chapter_idx_to_path.keys())]
        logger.info(f"Job {job_id}: Assembling {len(chapter_files)} chapters in order: indices {sorted(chapter_idx_to_path.keys())}")
    finally:
        await db.close()

    # Rebuild full audiobook
    output_path = OUTPUT_DIR / f"job_{job_id}.{job['audio_format']}"
    from weirding.engine.assembler import assemble_chunks, tag_audio_file
    ok = assemble_chunks(chapter_files, output_path, job["audio_format"], AUDIO_BITRATE)

    if not ok:
        return HTMLResponse("Audiobook rebuild failed", status_code=500)

    # Write metadata tags
    if output_path.suffix.lower() in (".mp3", ".m4a"):
        from weirding.config import CREATOR_TAG
        tag_audio_file(
            output_path,
            title=job["title"] or f"Job {job_id}",
            creator_tag=CREATOR_TAG,
            author=job["author"] or "",
            cover_path=job["cover_path"] or None,
        )

    # Update DB: clear needs_rebuild flag and update output_path
    db = await get_db(DB_PATH)
    try:
        await db.execute(
            "UPDATE jobs SET needs_rebuild = 0, output_path = ? WHERE id = ?",
            (str(output_path), job_id),
        )
        await db.commit()
    finally:
        await db.close()

    logger.info(f"Audiobook rebuilt: job_id={job_id}, output_path={output_path}")

    return HTMLResponse(
        "",
        status_code=200,
        headers={
            "HX-Trigger": json.dumps({"showToast": {"message": "Audiobook rebuilt successfully", "type": "success"}, "reloadJobDetail": True})
        },
    )


@app.post("/api/jobs/{job_id}/chapters/regenerate-bulk")
async def api_regenerate_chapters_bulk(job_id: int, request: Request):
    """Start regeneration of multiple chapters via JSON indices."""
    body = await request.json()
    indices = body.get("indices", [])

    if not indices or not isinstance(indices, list):
        return HTMLResponse("Invalid request: indices must be a non-empty list", status_code=400)

    db = await get_db(DB_PATH)
    try:
        # Verify job exists
        job_rows = await db.execute_fetchall("SELECT * FROM jobs WHERE id = ?", (job_id,))
        if not job_rows:
            return HTMLResponse("Job not found", status_code=404)
        job = job_rows[0]

        # Verify all chapters exist
        for idx in indices:
            ch_rows = await db.execute_fetchall(
                "SELECT * FROM chapters WHERE job_id = ? AND idx = ?", (job_id, idx)
            )
            if not ch_rows:
                return HTMLResponse(f"Chapter {idx} not found", status_code=404)

        # Get voice info
        voice_rows = await db.execute_fetchall(
            "SELECT * FROM voices WHERE id = ?", (job["voice_id"],)
        )
        if not voice_rows:
            return HTMLResponse("Voice not found", status_code=404)
        voice = voice_rows[0]

        # Mark job as needing rebuild
        await db.execute("UPDATE jobs SET needs_rebuild = 1 WHERE id = ?", (job_id,))
        await db.commit()
    finally:
        await db.close()

    # Dispatch regenerate tasks (sequentially for safety)
    task_ids = []
    for idx in indices:
        task = regenerate_chapter.delay(
            job_id=job_id,
            chapter_idx=idx,
            voice_type=voice["voice_type"],
            voice_description=voice["description"] or "",
            ref_audio_path=voice["ref_audio_path"] or "",
            ref_text=voice["ref_text"] or "",
            audio_format=job["audio_format"],
            author=job["author"] or "",
            cover_path=job["cover_path"] or "",
        )
        task_ids.append(task.id)

    logger.info(f"Bulk regenerate tasks dispatched: job_id={job_id}, chapters={indices}, task_ids={task_ids}")

    return HTMLResponse(
        "",
        status_code=202,
        headers={
            "HX-Trigger": json.dumps({
                "regeneratingChapters": {"job_id": job_id, "task_ids": task_ids},
                "showToast": {"message": f"Regenerating {len(indices)} chapter(s)...", "type": "info"}
            })
        },
    )


@app.post("/api/jobs/{job_id}/chapters/{chapter_idx}/regenerate")
async def api_regenerate_chapter(job_id: int, chapter_idx: int):
    """Start regeneration of a single chapter."""
    db = await get_db(DB_PATH)
    try:
        # Verify job exists and is completed
        job_rows = await db.execute_fetchall(
            "SELECT * FROM jobs WHERE id = ?", (job_id,)
        )
        if not job_rows:
            return HTMLResponse("Job not found", status_code=404)
        job = job_rows[0]

        # Verify chapter exists
        ch_rows = await db.execute_fetchall(
            "SELECT * FROM chapters WHERE job_id = ? AND idx = ?", (job_id, chapter_idx)
        )
        if not ch_rows:
            return HTMLResponse("Chapter not found", status_code=404)
        chapter = ch_rows[0]

        # Get voice info
        voice_rows = await db.execute_fetchall(
            "SELECT * FROM voices WHERE id = ?", (job["voice_id"],)
        )
        if not voice_rows:
            return HTMLResponse("Voice not found", status_code=404)
        voice = voice_rows[0]

        # Mark job as needing rebuild
        await db.execute(
            "UPDATE jobs SET needs_rebuild = 1 WHERE id = ?", (job_id,)
        )
        await db.commit()
    finally:
        await db.close()

    # Dispatch regenerate task
    task = regenerate_chapter.delay(
        job_id=job_id,
        chapter_idx=chapter_idx,
        voice_type=voice["voice_type"],
        voice_description=voice["description"] or "",
        ref_audio_path=voice["ref_audio_path"] or "",
        ref_text=voice["ref_text"] or "",
        audio_format=job["audio_format"],
        author=job["author"] or "",
        cover_path=job["cover_path"] or "",
    )

    logger.info(f"Regenerate chapter task dispatched: job_id={job_id}, chapter_idx={chapter_idx}, task_id={task.id}")

    # Return with HX-Trigger to show spinner and toast
    return HTMLResponse(
        "",
        status_code=202,
        headers={
            "HX-Trigger": json.dumps({
                "regeneratingChapter": {"job_id": job_id, "chapter_idx": chapter_idx, "task_id": task.id},
                "showToast": {"message": "Chapter regenerating...", "type": "info"}
            })
        },
    )


@app.get("/api/jobs/{job_id}/download")
async def api_job_download(job_id: int):
    """Download completed audiobook."""
    db = await get_db(DB_PATH)
    try:
        rows = await db.execute_fetchall(
            "SELECT output_path, status, title, audio_format FROM jobs WHERE id = ?",
            (job_id,),
        )
    finally:
        await db.close()

    if not rows:
        return HTMLResponse("Job not found", status_code=404)

    job = rows[0]
    if job["status"] != "completed":
        return HTMLResponse("Job not yet completed", status_code=400)

    output_path = job["output_path"]
    if not output_path or not Path(output_path).exists():
        return HTMLResponse("Output file not found", status_code=404)

    ext = job["audio_format"] or "mp3"
    media_types = {
        "mp3": "audio/mpeg",
        "wav": "audio/wav",
        "ogg": "audio/ogg",
        "flac": "audio/flac",
    }
    download_name = f"{job['title']}.{ext}" if job["title"] else f"audiobook.{ext}"

    return FileResponse(
        output_path,
        media_type=media_types.get(ext, "application/octet-stream"),
        filename=download_name,
    )


# ---------------------------------------------------------------------------
# STT (Speech-to-Text) API Endpoints
# ---------------------------------------------------------------------------

@app.post("/api/stt/transcribe")
async def api_stt_transcribe(file: UploadFile = File(...)):
    """Upload audio file and queue transcription via Whisper."""
    import tempfile
    from pathlib import Path

    # Validate file type
    allowed_types = {"audio/mpeg", "audio/wav", "audio/ogg", "audio/mp4", "audio/x-m4a"}
    if file.content_type not in allowed_types:
        return HTMLResponse(
            "",
            status_code=400,
            headers={
                "HX-Trigger": json.dumps({
                    "showToast": {
                        "message": f"Invalid audio format. Supported: MP3, WAV, OGG, M4A",
                        "type": "error"
                    }
                })
            }
        )

    # Validate file size (max 100MB)
    file_size = len(await file.read())
    await file.seek(0)
    if file_size > 100 * 1024 * 1024:
        return HTMLResponse(
            "",
            status_code=400,
            headers={
                "HX-Trigger": json.dumps({
                    "showToast": {
                        "message": "File too large (max 100MB)",
                        "type": "error"
                    }
                })
            }
        )

    # Save uploaded file temporarily
    with tempfile.NamedTemporaryFile(delete=False, suffix=Path(file.filename).suffix) as tmp:
        contents = await file.read()
        tmp.write(contents)
        tmp_path = tmp.name

    # Dispatch Celery task
    task = transcribe_audio.delay(tmp_path)

    logger.info(f"STT task queued: {task.id} for {file.filename}")

    return HTMLResponse(
        "",
        status_code=202,
        headers={
            "HX-Trigger": json.dumps({
                "showToast": {
                    "message": "Transcription started...",
                    "type": "info"
                },
                "sttTaskStarted": {
                    "task_id": task.id
                }
            })
        }
    )


@app.get("/api/stt/result/{task_id}")
async def api_stt_result(task_id: str):
    """Get transcription result by task ID."""
    from weirding.tasks.tts_tasks import app as celery_app

    task_result = celery_app.AsyncResult(task_id)

    if task_result.state == "PENDING":
        return JSONResponse({"status": "pending"})
    elif task_result.state == "SUCCESS":
        return JSONResponse({
            "status": "success",
            "text": task_result.result.get("text", "")
        })
    elif task_result.state == "FAILURE":
        return JSONResponse({
            "status": "error",
            "message": str(task_result.info)
        })
    else:
        return JSONResponse({"status": task_result.state})


# ---------------------------------------------------------------------------
# Admin Pages
# ---------------------------------------------------------------------------

@app.get("/admin/storage")
async def page_admin_storage(request: Request):
    """Storage administration page."""
    files = []
    if OUTPUT_DIR.exists():
        for filepath in sorted(OUTPUT_DIR.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True):
            if filepath.is_file():
                stat = filepath.stat()
                files.append({
                    "name": filepath.name,
                    "size_mb": round(stat.st_size / (1024 * 1024), 2),
                    "created": datetime.datetime.fromtimestamp(stat.st_ctime).isoformat(),
                })

    total_size_mb = sum(f["size_mb"] for f in files)

    return templates.TemplateResponse("admin_storage.html", {
        "request": request,
        "files": files,
        "total_size_mb": total_size_mb,
        "file_count": len(files),
        "output_dir": str(OUTPUT_DIR),
    })


@app.delete("/api/storage/files/{filename}")
async def api_storage_file_delete(filename: str):
    """Delete a storage file."""
    filepath = OUTPUT_DIR / filename

    # Security: prevent path traversal
    if not filepath.resolve().is_relative_to(OUTPUT_DIR.resolve()):
        return HTMLResponse("Invalid filename", status_code=400)

    if not filepath.exists():
        return HTMLResponse("File not found", status_code=404)

    try:
        filepath.unlink()
        logger.info(f"Deleted file: {filename}")
        return HTMLResponse(
            "",
            status_code=200,
            headers={
                "HX-Trigger": json.dumps({
                    "showToast": {
                        "message": f"Deleted {filename}",
                        "type": "success"
                    },
                    "storageUpdated": True
                })
            }
        )
    except Exception as e:
        logger.error(f"Error deleting file {filename}: {e}")
        return HTMLResponse(
            "",
            status_code=500,
            headers={
                "HX-Trigger": json.dumps({
                    "showToast": {
                        "message": f"Error deleting file",
                        "type": "error"
                    }
                })
            }
        )


@app.post("/api/storage/cleanup-old")
async def api_storage_cleanup_old(days: int = 30):
    """Delete files older than N days."""
    import time

    cutoff_timestamp = time.time() - (days * 86400)
    deleted_count = 0
    deleted_size_mb = 0.0

    if OUTPUT_DIR.exists():
        for filepath in OUTPUT_DIR.glob("*"):
            if filepath.is_file() and filepath.stat().st_mtime < cutoff_timestamp:
                try:
                    size_mb = filepath.stat().st_size / (1024 * 1024)
                    filepath.unlink()
                    deleted_count += 1
                    deleted_size_mb += size_mb
                    logger.info(f"Auto-deleted old file: {filepath.name}")
                except Exception as e:
                    logger.error(f"Error deleting {filepath.name}: {e}")

    return HTMLResponse(
        "",
        status_code=200,
        headers={
            "HX-Trigger": json.dumps({
                "showToast": {
                    "message": f"Deleted {deleted_count} files ({deleted_size_mb:.2f} MB freed)",
                    "type": "success"
                },
                "storageUpdated": True
            })
        }
    )


# ---------------------------------------------------------------------------
# Voice Image Management
# ---------------------------------------------------------------------------

@app.post("/api/voices/{voice_id}/image")
async def api_voice_image_upload(voice_id: int, file: UploadFile = File(...)):
    """Upload profile image for voice."""
    import imghdr
    from PIL import Image

    db = await get_db(DB_PATH)
    try:
        # Get voice
        voice_rows = await db.execute_fetchall(
            "SELECT * FROM voices WHERE id = ?", (voice_id,)
        )
        if not voice_rows:
            return HTMLResponse("Voice not found", status_code=404)

        voice = voice_rows[0]

        # Protect ephergent voices
        if voice["voice_type"] == "ephergent":
            return HTMLResponse(
                "",
                status_code=403,
                headers={
                    "HX-Trigger": json.dumps({
                        "showToast": {
                            "message": "Cannot modify Ephergent voices",
                            "type": "error"
                        }
                    })
                }
            )

        # Validate file type
        file_bytes = await file.read()
        img_type = imghdr.what(None, h=file_bytes)
        if img_type not in ('png', 'jpeg'):
            await file.seek(0)
            return HTMLResponse(
                "",
                status_code=400,
                headers={
                    "HX-Trigger": json.dumps({
                        "showToast": {
                            "message": "Only PNG and JPG images supported",
                            "type": "error"
                        }
                    })
                }
            )

        # Validate file size (max 1MB)
        if len(file_bytes) > 1024 * 1024:
            return HTMLResponse(
                "",
                status_code=400,
                headers={
                    "HX-Trigger": json.dumps({
                        "showToast": {
                            "message": "Image too large (max 1MB)",
                            "type": "error"
                        }
                    })
                }
            )

        # Validate image dimensions with Pillow
        try:
            img = Image.open(io.BytesIO(file_bytes))
            if img.size[0] < 50 or img.size[1] < 50:
                return HTMLResponse(
                    "",
                    status_code=400,
                    headers={
                        "HX-Trigger": json.dumps({
                            "showToast": {
                                "message": "Image too small (min 50x50 pixels)",
                                "type": "error"
                            }
                        })
                    }
                )
        except Exception as e:
            logger.error(f"Image validation error: {e}")
            return HTMLResponse(
                "",
                status_code=400,
                headers={
                    "HX-Trigger": json.dumps({
                        "showToast": {
                            "message": "Invalid image file",
                            "type": "error"
                        }
                    })
                }
            )

        # Save image to VOICE_DIR/voice_{slug}_image.{ext}
        ext = 'png' if img_type == 'png' else 'jpg'
        image_filename = f"voice_{voice['slug']}_image.{ext}"
        image_path = VOICE_DIR / image_filename

        image_path.write_bytes(file_bytes)

        # Update DB
        await db.execute(
            "UPDATE voices SET image_path = ? WHERE id = ?",
            (str(image_path), voice_id)
        )
        await db.commit()

        logger.info(f"Voice {voice_id} image uploaded: {image_path}")

        return HTMLResponse(
            "",
            status_code=200,
            headers={
                "HX-Trigger": json.dumps({
                    "showToast": {
                        "message": "Voice image updated",
                        "type": "success"
                    }
                })
            }
        )
    finally:
        await db.close()


@app.delete("/api/voices/{voice_id}/image")
async def api_voice_image_delete(voice_id: int):
    """Delete profile image for voice."""
    db = await get_db(DB_PATH)
    try:
        voice_rows = await db.execute_fetchall(
            "SELECT * FROM voices WHERE id = ?", (voice_id,)
        )
        if not voice_rows:
            return HTMLResponse("Voice not found", status_code=404)

        voice = voice_rows[0]

        if voice["voice_type"] == "ephergent":
            return HTMLResponse(
                "",
                status_code=403,
                headers={
                    "HX-Trigger": json.dumps({
                        "showToast": {
                            "message": "Cannot modify Ephergent voices",
                            "type": "error"
                        }
                    })
                }
            )

        if voice["image_path"]:
            image_path = Path(voice["image_path"])
            image_path.unlink(missing_ok=True)

            await db.execute(
                "UPDATE voices SET image_path = NULL WHERE id = ?",
                (voice_id,)
            )
            await db.commit()

        return HTMLResponse(
            "",
            status_code=200,
            headers={
                "HX-Trigger": json.dumps({
                    "showToast": {
                        "message": "Voice image deleted",
                        "type": "success"
                    }
                })
            }
        )
    finally:
        await db.close()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    uvicorn.run(
        "weirding.app:app",
        host=HOST,
        port=PORT,
        reload=False,
        log_level="info",
    )
