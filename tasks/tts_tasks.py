"""Celery tasks for TTS generation."""
import logging
import shutil
import time
from pathlib import Path

import soundfile as sf
from celery import Celery

from weirding.config import (
    AUDIO_BITRATE, CHUNK_DIR, CREATOR_TAG, MAX_RETRIES, OUTPUT_DIR, REDIS_URL,
)
from weirding.engine.assembler import assemble_chunks, tag_audio_file
from weirding.engine.tts import TTSEngine

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

app = Celery("weirding", broker=REDIS_URL, backend=REDIS_URL)
app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_track_started=True,
    result_expires=86400,
    worker_concurrency=1,
    worker_prefetch_multiplier=1,
    task_default_queue="weirding",  # Route all tasks to 'weirding' queue
    task_default_exchange="weirding",
    task_default_routing_key="weirding",
)

_engine: TTSEngine | None = None

def get_engine() -> TTSEngine:
    global _engine
    logger.info("=== LAYER 3: Getting TTS engine ===")
    if _engine is None or not _engine.is_loaded:
        logger.info("  Engine not loaded, initializing...")
        _engine = TTSEngine()
        logger.info("  Loading models (this may take a while)...")
        _engine.load()
        logger.info(f"  Models loaded successfully (size={_engine._size})")
    else:
        logger.info("  Engine already loaded and ready")
    return _engine

@app.task(bind=True, name="weirding.generate_tts")
def generate_tts(self, text: str, voice_id: int, voice_type: str,
                 voice_description: str = "", ref_audio_path: str = "",
                 ref_text: str = "", audio_format: str = "wav") -> dict:
    """Generate a single TTS clip. Returns dict with output_path."""
    logger.info("=== LAYER 3: Worker received generate_tts task ===")
    logger.info(f"  Task ID: {self.request.id}")
    logger.info(f"  text length: {len(text)} chars")
    logger.info(f"  voice_id: {voice_id}")
    logger.info(f"  voice_type: {voice_type}")
    logger.info(f"  ref_audio_path: {ref_audio_path}")

    engine = get_engine()
    output_path = OUTPUT_DIR / f"tts_{self.request.id}.wav"
    logger.info(f"  Output path: {output_path}")

    logger.info("=== LAYER 4: Generating audio ===")
    if voice_type in ("cloned", "ephergent") and ref_audio_path:
        logger.info(f"  Using voice cloning with ref: {Path(ref_audio_path).name}")
        wav, sr = engine.generate_clone(text, Path(ref_audio_path), ref_text)
    else:
        logger.info(f"  Using voice design with description: {voice_description[:50]}...")
        wav, sr = engine.generate_design(text, voice_description)

    logger.info(f"  Audio generated: {len(wav)} samples @ {sr} Hz")

    logger.info("=== LAYER 5: Writing audio file ===")
    sf.write(str(output_path), wav, sr)
    logger.info(f"  File written successfully: {output_path.stat().st_size} bytes")

    # Convert to target format if not WAV
    if audio_format.lower() != "wav":
        from pydub import AudioSegment
        converted_path = OUTPUT_DIR / f"tts_{self.request.id}.{audio_format.lower()}"
        audio = AudioSegment.from_wav(str(output_path))
        audio.export(str(converted_path), format=audio_format.lower())
        output_path.unlink(missing_ok=True)
        output_path = converted_path
        logger.info(f"  Converted to {audio_format}: {output_path.stat().st_size} bytes")

    # Write metadata tags for non-WAV formats
    if output_path.suffix.lower() in (".mp3", ".m4a"):
        clip_title = text[:60] + ("..." if len(text) > 60 else "")
        tag_audio_file(output_path, title=clip_title, creator_tag=CREATOR_TAG)

    return {"output_path": str(output_path), "sample_rate": sr}

@app.task(bind=True, name="weirding.narrate_document")
def narrate_document(self, job_id: int, chunks: list[str],
                     voice_type: str, voice_description: str = "",
                     ref_audio_path: str = "", ref_text: str = "",
                     audio_format: str = "mp3", job_title: str = "",
                     chapter_boundaries: list | None = None,
                     author: str = "", cover_path: str = "") -> dict:
    """Process narration job chunk by chunk with progress updates."""
    import sqlite3
    from weirding.config import DB_PATH

    engine = get_engine()
    job_chunk_dir = CHUNK_DIR / str(job_id)
    job_chunk_dir.mkdir(parents=True, exist_ok=True)

    total = len(chunks)
    completed = 0

    db = sqlite3.connect(str(DB_PATH))
    db.execute("UPDATE jobs SET status='running', total_chunks=? WHERE id=?", (total, job_id))
    db.commit()

    wav_files = []

    # Pre-build voice clone prompt once (avoids redundant GPU op per chunk)
    voice_clone_prompt = None
    if voice_type in ("cloned", "ephergent") and ref_audio_path:
        logger.info("Pre-building voice clone prompt (runs once per narration job)")
        voice_clone_prompt = engine.create_clone_prompt(Path(ref_audio_path), ref_text)

    for i, chunk_text in enumerate(chunks):
        chunk_path = job_chunk_dir / f"chunk_{i:05d}.wav"

        if chunk_path.exists():
            wav_files.append(chunk_path)
            completed += 1
            continue

        success = False
        for attempt in range(MAX_RETRIES):
            try:
                if voice_type in ("cloned", "ephergent") and voice_clone_prompt is not None:
                    wav, sr = engine.generate_clone_with_prompt(chunk_text, voice_clone_prompt)
                else:
                    wav, sr = engine.generate_design(chunk_text, voice_description)
                    import numpy as np
                    peak_amp = float(np.max(np.abs(wav)))
                    logger.info(
                        "Designed voice chunk %d/%d peak amplitude: %.4f (%.1f dBFS)",
                        i + 1, total, peak_amp,
                        20 * np.log10(peak_amp) if peak_amp > 0 else -96.0,
                    )

                sf.write(str(chunk_path), wav, sr)
                wav_files.append(chunk_path)
                success = True

                # Clear VRAM cache and log usage after each chunk
                # (For designed voices, monitor "Designed voice chunk N/M peak amplitude" lines above)
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
                    alloc_gb = torch.cuda.memory_allocated() / (1024 ** 3)
                    reserved_gb = torch.cuda.memory_reserved() / (1024 ** 3)
                    logger.info(
                        "Chunk %d/%d done. VRAM: %.2fGB alloc / %.2fGB reserved",
                        i + 1, total, alloc_gb, reserved_gb,
                    )
                break
            except Exception as e:
                if attempt < MAX_RETRIES - 1:
                    wait = 3 * (2 ** attempt)
                    logger.warning("Chunk %d attempt %d failed: %s. Retry in %ds", i, attempt + 1, e, wait)
                    time.sleep(wait)
                else:
                    logger.error("Chunk %d failed after %d attempts: %s", i, MAX_RETRIES, e)

        if success:
            completed += 1

        db.execute("UPDATE jobs SET completed_chunks=? WHERE id=?", (completed, job_id))
        db.commit()
        self.update_state(state="PROGRESS", meta={"completed": completed, "total": total})

    # Assemble per-chapter audio files (before full assembly, while chunks still exist)
    if chapter_boundaries:
        for ch_boundary in chapter_boundaries:
            ch_start = ch_boundary["start_chunk"]
            ch_end = ch_boundary["end_chunk"]
            ch_orig_idx = ch_boundary["orig_idx"]
            ch_wav_files = wav_files[ch_start:ch_end]
            if not ch_wav_files:
                continue
            ch_output_path = OUTPUT_DIR / f"job_{job_id}_ch_{ch_orig_idx:03d}.{audio_format}"
            ch_ok = assemble_chunks(ch_wav_files, ch_output_path, audio_format, AUDIO_BITRATE)
            if ch_ok:
                if ch_output_path.suffix.lower() in (".mp3", ".m4a"):
                    ch_title = ch_boundary.get("title") or f"Chapter {ch_orig_idx + 1}"
                    tag_audio_file(ch_output_path, title=ch_title, creator_tag=CREATOR_TAG,
                                   author=author, cover_path=cover_path or None)
                db.execute(
                    "UPDATE chapters SET audio_path=? WHERE job_id=? AND idx=?",
                    (str(ch_output_path), job_id, ch_orig_idx),
                )
                logger.info("Chapter %d assembled: %s", ch_orig_idx, ch_output_path)
            else:
                logger.warning("Chapter %d assembly failed", ch_orig_idx)
        db.commit()

    # Assemble full audiobook
    output_path = OUTPUT_DIR / f"job_{job_id}.{audio_format}"
    ok = assemble_chunks(wav_files, output_path, audio_format, AUDIO_BITRATE)

    if ok:
        # Write metadata tags for non-WAV formats
        if output_path.suffix.lower() in (".mp3", ".m4a"):
            tag_audio_file(output_path, title=job_title or f"Job {job_id}", creator_tag=CREATOR_TAG,
                           author=author, cover_path=cover_path or None)
        db.execute("UPDATE jobs SET status='completed', output_path=?, completed_at=CURRENT_TIMESTAMP WHERE id=?",
                   (str(output_path), job_id))
    else:
        db.execute("UPDATE jobs SET status='failed', error_message='Assembly failed' WHERE id=?", (job_id,))
    db.commit()
    db.close()

    shutil.rmtree(job_chunk_dir, ignore_errors=True)
    return {"status": "completed" if ok else "failed", "output_path": str(output_path) if ok else None}

@app.task(bind=True, name="weirding.regenerate_chapter")
def regenerate_chapter(
    self,
    job_id: int,
    chapter_idx: int,
    voice_type: str,
    voice_description: str = "",
    ref_audio_path: str = "",
    ref_text: str = "",
    audio_format: str = "mp3",
    author: str = "",
    cover_path: str = "",
) -> dict:
    """Regenerate a single chapter's audio file without re-narrating the entire audiobook."""
    import sqlite3
    from weirding.config import DB_PATH, CHUNK_SIZE_WORDS
    from weirding.engine.chunker import split_into_chunks

    logger.info(f"=== Regenerating chapter {chapter_idx} for job {job_id} ===")
    logger.info(f"  voice_type: {voice_type}")
    logger.info(f"  audio_format: {audio_format}")

    engine = get_engine()
    db = sqlite3.connect(str(DB_PATH))

    try:
        # Fetch chapter text from DB
        cursor = db.execute(
            "SELECT title, text FROM chapters WHERE job_id=? AND idx=?",
            (job_id, chapter_idx),
        )
        row = cursor.fetchone()
        if not row:
            logger.error(f"Chapter {chapter_idx} not found for job {job_id}")
            return {"status": "error", "message": f"Chapter {chapter_idx} not found"}

        chapter_title, chapter_text = row
        logger.info(f"  Chapter title: {chapter_title}")
        logger.info(f"  Chapter text length: {len(chapter_text)} chars")

        # Split chapter text into chunks
        chunks = split_into_chunks(chapter_text, CHUNK_SIZE_WORDS)
        if not chunks:
            logger.error(f"Chapter {chapter_idx} yielded no chunks")
            return {"status": "error", "message": f"Chapter {chapter_idx} is empty"}

        logger.info(f"  Split into {len(chunks)} chunks")

        # Create a temporary directory for chapter chunks
        chapter_chunk_dir = CHUNK_DIR / str(job_id) / f"ch_{chapter_idx:03d}_regenerate"
        chapter_chunk_dir.mkdir(parents=True, exist_ok=True)

        wav_files = []

        # Pre-build voice clone prompt once (avoids redundant GPU op per chunk)
        voice_clone_prompt = None
        if voice_type in ("cloned", "ephergent") and ref_audio_path:
            logger.info("Pre-building voice clone prompt for chapter regeneration")
            voice_clone_prompt = engine.create_clone_prompt(Path(ref_audio_path), ref_text)

        # Generate TTS for all chunks with retry logic
        for i, chunk_text in enumerate(chunks):
            chunk_path = chapter_chunk_dir / f"chunk_{i:05d}.wav"

            success = False
            for attempt in range(MAX_RETRIES):
                try:
                    if voice_type in ("cloned", "ephergent") and voice_clone_prompt is not None:
                        wav, sr = engine.generate_clone_with_prompt(chunk_text, voice_clone_prompt)
                    else:
                        wav, sr = engine.generate_design(chunk_text, voice_description)
                        import numpy as np
                        peak_amp = float(np.max(np.abs(wav)))
                        logger.info(
                            "Designed voice chunk %d/%d peak amplitude: %.4f (%.1f dBFS)",
                            i + 1, len(chunks), peak_amp,
                            20 * np.log10(peak_amp) if peak_amp > 0 else -96.0,
                        )

                    sf.write(str(chunk_path), wav, sr)
                    wav_files.append(chunk_path)
                    success = True

                    # Clear VRAM cache and log usage after each chunk
                    # (For designed voices, monitor "Designed voice chunk N/M peak amplitude" lines above)
                    import torch
                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
                        alloc_gb = torch.cuda.memory_allocated() / (1024 ** 3)
                        reserved_gb = torch.cuda.memory_reserved() / (1024 ** 3)
                        logger.info(
                            "Chapter %d chunk %d/%d done. VRAM: %.2fGB alloc / %.2fGB reserved",
                            chapter_idx, i + 1, len(chunks), alloc_gb, reserved_gb,
                        )
                    break
                except Exception as e:
                    if attempt < MAX_RETRIES - 1:
                        wait = 3 * (2 ** attempt)
                        logger.warning(
                            "Chapter %d chunk %d attempt %d failed: %s. Retry in %ds",
                            chapter_idx, i, attempt + 1, e, wait
                        )
                        time.sleep(wait)
                    else:
                        logger.error(
                            "Chapter %d chunk %d failed after %d attempts: %s",
                            chapter_idx, i, MAX_RETRIES, e
                        )

            if not success:
                shutil.rmtree(chapter_chunk_dir, ignore_errors=True)
                return {"status": "error", "message": f"TTS generation failed for chapter {chapter_idx}"}

        # Assemble chunks into chapter audio file
        output_path = OUTPUT_DIR / f"job_{job_id}_ch_{chapter_idx:03d}.{audio_format}"
        ok = assemble_chunks(wav_files, output_path, audio_format, AUDIO_BITRATE)

        if not ok:
            shutil.rmtree(chapter_chunk_dir, ignore_errors=True)
            return {"status": "error", "message": f"Assembly failed for chapter {chapter_idx}"}

        # Write metadata tags for MP3/M4A
        if output_path.suffix.lower() in (".mp3", ".m4a"):
            tag_audio_file(output_path, title=chapter_title, creator_tag=CREATOR_TAG,
                           author=author, cover_path=cover_path or None)

        # Update chapters table with audio_path
        db.execute(
            "UPDATE chapters SET audio_path=? WHERE job_id=? AND idx=?",
            (str(output_path), job_id, chapter_idx),
        )
        db.commit()

        logger.info(f"Chapter {chapter_idx} regenerated successfully: {output_path}")

        # Clean up temporary chunk directory
        shutil.rmtree(chapter_chunk_dir, ignore_errors=True)

        return {
            "status": "success",
            "chapter_idx": chapter_idx,
            "output_path": str(output_path),
        }

    except Exception as e:
        logger.error(f"Unexpected error regenerating chapter {chapter_idx}: {e}", exc_info=True)
        return {"status": "error", "message": f"Unexpected error: {str(e)}"}
    finally:
        db.close()

_whisper_model = None

def get_whisper_model():
    """Lazy-load and cache Whisper base model."""
    global _whisper_model
    if _whisper_model is None:
        import whisper
        logger.info("Loading Whisper base model...")
        _whisper_model = whisper.load_model("base")
        logger.info("Whisper model loaded")
    return _whisper_model


@app.task(bind=True, name="weirding.transcribe_audio")
def transcribe_audio(self, audio_path: str) -> dict:
    """Transcribe audio file using Whisper Base model (Python API)."""
    from pathlib import Path

    logger.info(f"=== Transcribing audio: {audio_path} ===")

    audio_file = Path(audio_path)
    if not audio_file.exists():
        logger.error(f"Audio file not found: {audio_path}")
        return {"status": "error", "message": "Audio file not found"}

    try:
        model = get_whisper_model()
        result = model.transcribe(str(audio_file))
        transcribed_text = result["text"].strip()
        logger.info(f"Transcription successful: {len(transcribed_text)} chars")
        return {
            "status": "success",
            "text": transcribed_text,
            "length": len(transcribed_text),
        }
    except Exception as e:
        logger.error(f"Unexpected error transcribing {audio_path}: {e}", exc_info=True)
        return {"status": "error", "message": f"Transcription error: {str(e)}"}
