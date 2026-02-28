# WeirDing API Reference

Base URL: `http://localhost:8400`

All API endpoints are served by the FastAPI application. Endpoints prefixed with `/api/` return JSON or HTML fragments (for HTMX consumption). Page routes return full HTML pages.

---

## Health

### `GET /health`

Check service health. Verifies Redis and SQLite connectivity.

**Response** `200 OK`

```json
{
  "status": "ok",
  "redis": "ok",
  "db": "ok",
  "version": "0.0.2",
  "git_sha": "66e2c98"
}
```

If Redis or the database is unreachable, `status` becomes `"degraded"` and the failing component reports an error string.

---

## Voices

### `GET /api/voices`

List all voices ordered by name.

**Response** `200 OK` — JSON array

```json
[
  {
    "id": 1,
    "name": "Pixel Paradox",
    "slug": "pixel_paradox",
    "description": "A bright, curious voice...",
    "voice_type": "ephergent",
    "sample_audio_path": "/home/user/weirding/data/voices/pixel_paradox_sample.wav",
    "ref_audio_path": "/home/user/weirding/data/voices/pixel_paradox_ref.wav",
    "ref_text": "Hello, I'm Pixel...",
    "speaking_style": "",
    "emotional_range": "[]",
    "image_path": null,
    "created_at": "2025-01-15 12:00:00"
  }
]
```

### `GET /api/voices/{voice_id}`

Get a single voice by ID.

**Response** `200 OK` — JSON object (same shape as array element above)

**Errors:** `404` if voice not found.

### `POST /api/voices/design`

Create a voice from a text description. Generates a sample clip via the TTS engine.

**Content-Type:** `multipart/form-data`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes | Display name for the voice |
| `description` | string | yes | Text description of the desired voice characteristics |
| `speaking_style` | string | no | Additional speaking style notes |

**Response:** `204 No Content` with `HX-Redirect: /voices` header on success.

**Errors:** `422` if name is blank. `500` if TTS generation fails.

### `POST /api/voices/clone`

Create a voice by cloning from reference audio. Upload a short audio clip and its transcript.

**Content-Type:** `multipart/form-data`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes | Display name for the voice |
| `description` | string | no | Text description of the voice |
| `ref_text` | string | yes | Transcript of the reference audio |
| `ref_audio` | file | yes | Reference audio clip (WAV, 5-30 seconds recommended) |

**Response:** `204 No Content` with `HX-Redirect: /voices` header on success.

**Errors:** `422` if name is blank. `500` if TTS generation fails.

### `POST /api/voices/{voice_id}/update`

Update a voice's metadata. Ephergent voices cannot be edited.

**Content-Type:** `multipart/form-data`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes | Updated display name |
| `description` | string | no | Updated description |
| `speaking_style` | string | no | Updated speaking style |

**Response:** `204 No Content` with `HX-Redirect: /voices` header.

**Errors:** `404` if not found. `403` if ephergent. `422` if name is blank.

### `DELETE /api/voices/{voice_id}`

Delete a voice and its audio files. Ephergent voices are protected.

**Response:** `200 OK`

**Errors:** `404` if not found. `403` if ephergent.

### `POST /api/voices/{voice_id}/image`

Upload a profile image for a voice.

**Content-Type:** `multipart/form-data`

| Field | Type | Required | Description |
|---|---|---|---|
| `file` | file | yes | PNG or JPG image (max 1 MB, min 50x50 px) |

**Response:** `200 OK`

**Errors:** `404` if voice not found. `403` if ephergent. `400` if invalid image format, size, or dimensions.

### `DELETE /api/voices/{voice_id}/image`

Delete a voice's profile image.

**Response:** `200 OK`

**Errors:** `404` if not found. `403` if ephergent.

---

## Text-to-Speech

### `POST /api/tts`

Generate a single TTS audio clip. Dispatches a Celery task and blocks until complete (up to 120 seconds).

**Content-Type:** `multipart/form-data`

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `text` | string | yes | | Text to synthesize |
| `voice_id` | int | yes | | Voice ID to use |
| `audio_format` | string | no | `wav` | Output format: `wav`, `mp3`, `ogg` |

**Response:** `200 OK` — HTML fragment containing an `<audio>` player and download link (designed for HTMX swap).

The generated clip is also saved to the `tts_clips` table for history.

**Errors:** `404` if voice not found. `500` if generation fails or times out.

### `GET /api/tts/clips`

Get recent TTS clip history as an HTML fragment (up to 20 most recent).

**Response:** `200 OK` — HTML fragment with audio players for each clip.

### `DELETE /api/tts/clips/{clip_id}`

Delete a TTS clip record and its audio file from disk.

**Response:** `200 OK`

### `GET /api/tts/voice-preview?voice_id={id}`

Get an audio player fragment for a voice's sample audio.

| Parameter | Type | Required | Description |
|---|---|---|---|
| `voice_id` | int | yes | Voice ID to preview |

**Response:** `200 OK` — HTML `<audio>` element, or empty string if no sample exists.

---

## Narration (Audiobook Jobs)

### `POST /api/narrate/preview`

Parse an uploaded document and return a chapter checklist HTML fragment. Use this before starting narration to let users select which chapters to include.

**Content-Type:** `multipart/form-data`

| Field | Type | Required | Description |
|---|---|---|---|
| `document` | file | yes | EPUB or TXT file |

**Response:** `200 OK` — HTML fragment with checkboxes for each detected chapter, word counts, and select all/none controls. Chapters under 50 words are unchecked by default.

### `POST /api/narrate`

Start a narration job. Parses the document, creates a job record, and dispatches a background Celery task.

**Content-Type:** `multipart/form-data`

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `voice_id` | int | yes | | Voice to narrate with |
| `document` | file | yes | | EPUB or TXT file to narrate |
| `scope` | string | no | `document` | `document` (full book) or `chapter` (single chapter) |
| `scope_index` | int | no | | Chapter index (required when `scope=chapter`) |
| `audio_format` | string | no | config default | Output format: `mp3`, `wav`, `ogg`, `flac` |
| `author` | string | no | | Author name for audio metadata tags |
| `cover_art` | file | no | | Cover image for metadata (JPG or PNG) |
| `include_chapter_idx` | list[int] | no | all | Chapter indices to include (from preview checklist) |

**Response:** `202 Accepted` with HTMX headers to redirect to the job detail page.

**Errors:** `400` if no content extracted, no chapters selected, or invalid chapter index. `404` if voice not found.

---

## Jobs

### `GET /api/jobs`

List all jobs, newest first, with voice name joined.

**Response** `200 OK` — JSON array

```json
[
  {
    "id": 1,
    "title": "my_book.epub",
    "voice_id": 3,
    "voice_name": "Pixel Paradox",
    "status": "completed",
    "source_path": "/home/user/weirding/data/uploads/abc123_my_book.epub",
    "output_path": "/home/user/weirding/data/output/job_1.mp3",
    "audio_format": "mp3",
    "total_chunks": 42,
    "completed_chunks": 42,
    "scope": "document",
    "scope_index": null,
    "error_message": null,
    "celery_task_id": "abc-def-123",
    "created_at": "2025-01-15 14:30:00",
    "completed_at": "2025-01-15 15:00:00",
    "needs_rebuild": 0,
    "author": "Jane Author",
    "cover_path": ""
  }
]
```

### `GET /api/jobs/{job_id}`

Get a single job by ID with voice name joined.

**Response** `200 OK` — JSON object (same shape as array element above).

**Errors:** `404` if not found.

### `GET /api/jobs/{job_id}/progress`

Get job progress as an HTML fragment with a progress bar, status badge, chunk counter, and ETA estimate. Designed for HTMX polling (every 3 seconds from the job detail page).

**Response:** `200 OK` — HTML fragment. Emits `HX-Trigger: job:complete` header when the job finishes or fails.

### `POST /api/jobs/{job_id}/cancel`

Cancel a running or queued job. Revokes the Celery task and sets status to `cancelled`.

**Response:** `303 See Other` redirect to job detail page.

**Errors:** `404` if not found. Redirects if job is already finished.

### `DELETE /api/jobs/{job_id}`

Delete a job record and its output audio file. Active jobs must be cancelled first.

**Response:** `200 OK` with `HX-Redirect: /` header.

**Errors:** `404` if not found. `400` if job is still queued or running.

### `GET /api/jobs/{job_id}/download`

Download the completed audiobook file.

**Response:** File download with appropriate `Content-Type` (`audio/mpeg`, `audio/wav`, etc.).

**Errors:** `404` if not found or output file missing. `400` if job not yet completed.

### `GET /api/jobs/{job_id}/download/zip`

Download all chapter audio files as a ZIP archive.

**Response:** ZIP file download containing individually named chapter files (`000_Chapter_Title.mp3`, etc.).

**Errors:** `404` if job not found or no chapter audio available.

### `GET /api/jobs/{job_id}/chapters/{chapter_id}/download`

Download a single chapter's audio file.

**Response:** File download with content disposition filename like `001_Chapter_Title.mp3`.

**Errors:** `404` if chapter not found or audio not available.

### `POST /api/jobs/{job_id}/chapters/{chapter_idx}/regenerate`

Regenerate a single chapter's audio. Dispatches a Celery task using the job's original voice. Sets `needs_rebuild` flag on the job.

**Response:** `202 Accepted` with HTMX trigger headers.

**Errors:** `404` if job, chapter, or voice not found.

### `POST /api/jobs/{job_id}/chapters/regenerate-bulk`

Regenerate multiple chapters at once.

**Content-Type:** `application/json`

```json
{
  "indices": [0, 3, 5]
}
```

**Response:** `202 Accepted` with HTMX trigger headers.

**Errors:** `400` if indices is empty or invalid. `404` if job, chapter, or voice not found.

### `POST /api/jobs/{job_id}/rebuild-audiobook`

Rebuild the full audiobook file by concatenating all current chapter audio files. Use after regenerating individual chapters to produce an updated combined file.

**Response:** `200 OK` with HTMX trigger to reload the job detail page.

**Errors:** `404` if job not found. `400` if no chapter audio files available. `500` if assembly fails.

---

## Speech-to-Text

### `POST /api/stt/transcribe`

Upload an audio file for transcription via Whisper. Dispatches a background Celery task.

**Content-Type:** `multipart/form-data`

| Field | Type | Required | Description |
|---|---|---|---|
| `file` | file | yes | Audio file (MP3, WAV, OGG, or M4A, max 100 MB) |

**Response:** `202 Accepted` with `sttTaskStarted` HTMX trigger containing the `task_id`.

**Errors:** `400` if invalid format or file too large.

### `GET /api/stt/result/{task_id}`

Poll for transcription result by Celery task ID.

**Response** `200 OK` — JSON

```json
// Pending
{"status": "pending"}

// Success
{"status": "success", "text": "Transcribed text here..."}

// Failed
{"status": "error", "message": "Error details"}
```

---

## Storage Admin

### `GET /admin/storage`

Storage administration page (HTML). Lists all files in the output directory with sizes and creation dates.

### `DELETE /api/storage/files/{filename}`

Delete a single file from the output directory. Path traversal is prevented.

**Response:** `200 OK`

**Errors:** `400` if path traversal detected. `404` if file not found. `500` on deletion error.

### `POST /api/storage/cleanup-old?days={n}`

Delete files older than N days from the output directory.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `days` | int | 30 | Age threshold in days |

**Response:** `200 OK` with toast message reporting files deleted and space freed.

---

## Static File Mounts

| Mount Path | Serves | Description |
|---|---|---|
| `/static` | `static/` directory | CSS, JS, vendored HTMX |
| `/static/voice-images` | `VOICE_DIR` | Voice profile images |
| `/audio/voices` | `VOICE_DIR` | Voice sample and reference audio |
| `/audio/output` | `OUTPUT_DIR` | Generated TTS clips and audiobook files |

---

## Page Routes

These serve full HTML pages (not API responses). Listed for completeness.

| Method | Path | Description |
|---|---|---|
| `GET` | `/` | Dashboard with recent jobs and voice stats |
| `GET` | `/tts` | Quick TTS generation form |
| `GET` | `/stt` | Speech-to-text page |
| `GET` | `/voices` | Voice library grid |
| `GET` | `/voices/add` | Voice creation form (design + clone) |
| `GET` | `/voices/{voice_id}/edit` | Voice edit form (redirects for ephergent voices) |
| `GET` | `/narrate` | Document upload and narration form |
| `GET` | `/jobs/{job_id}` | Job detail with progress polling |
| `GET` | `/admin/storage` | Storage administration |

---

## Error Handling

- `404` and `500` errors return styled HTML error pages for browser requests.
- API errors return `HTMLResponse` with appropriate status codes and `HX-Trigger` headers containing toast messages for the HTMX UI.
- Many endpoints return empty bodies with status codes and HTMX headers (`HX-Redirect`, `HX-Trigger`) to drive client-side behavior.

## HTMX Headers

Several endpoints communicate with the frontend via custom HTMX response headers:

| Header | Purpose |
|---|---|
| `HX-Redirect` | Redirect the browser to a new page |
| `HX-Trigger: showToast` | Display a toast notification (`message` + `type`) |
| `HX-Trigger: redirectTo` | Client-side redirect via JS listener |
| `HX-Trigger: refreshHistory` | Reload TTS clip history |
| `HX-Trigger: job:complete` | Signal job completion to stop polling |
| `HX-Trigger: reloadJobDetail` | Reload job detail page content |
| `HX-Trigger: regeneratingChapter` | Signal chapter regeneration in progress |
| `HX-Trigger: storageUpdated` | Refresh storage file list |
