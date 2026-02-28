"""Database helpers for WeirDing using aiosqlite."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import aiosqlite

SCHEMA = """\
CREATE TABLE IF NOT EXISTS voices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    voice_type TEXT NOT NULL CHECK(voice_type IN ('designed', 'cloned', 'ephergent')),
    sample_audio_path TEXT,
    ref_audio_path TEXT,
    ref_text TEXT,
    speaking_style TEXT NOT NULL DEFAULT '',
    emotional_range TEXT NOT NULL DEFAULT '[]',
    image_path TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    voice_id INTEGER NOT NULL REFERENCES voices(id),
    status TEXT NOT NULL DEFAULT 'queued' CHECK(status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
    source_path TEXT NOT NULL,
    output_path TEXT,
    audio_format TEXT NOT NULL DEFAULT 'mp3',
    total_chunks INTEGER NOT NULL DEFAULT 0,
    completed_chunks INTEGER NOT NULL DEFAULT 0,
    scope TEXT NOT NULL DEFAULT 'document' CHECK(scope IN ('document', 'chapter')),
    scope_index INTEGER,
    error_message TEXT,
    celery_task_id TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP,
    needs_rebuild BOOLEAN DEFAULT 0,
    author TEXT NOT NULL DEFAULT '',
    cover_path TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS chapters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    idx INTEGER NOT NULL,
    title TEXT NOT NULL,
    word_count INTEGER NOT NULL DEFAULT 0,
    text TEXT NOT NULL DEFAULT '',
    audio_path TEXT
);

CREATE TABLE IF NOT EXISTS tts_clips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    voice_id INTEGER,
    voice_name TEXT NOT NULL DEFAULT '',
    audio_path TEXT NOT NULL,
    audio_format TEXT NOT NULL DEFAULT 'wav',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""


async def get_db(db_path: str | Path) -> aiosqlite.Connection:
    """Return an aiosqlite connection with row_factory and WAL mode enabled."""
    db = await aiosqlite.connect(str(db_path))
    db.row_factory = aiosqlite.Row
    await db.execute("PRAGMA journal_mode=WAL")
    await db.execute("PRAGMA foreign_keys=ON")
    return db


async def init_db(db_path: str | Path) -> None:
    """Create all tables if they do not already exist."""
    db = await get_db(db_path)
    try:
        await db.executescript(SCHEMA)
        # Migration: add audio_path column to chapters if it doesn't exist yet
        try:
            await db.execute("ALTER TABLE chapters ADD COLUMN audio_path TEXT")
            await db.commit()
        except Exception:
            pass  # Column already exists
        # Migration: add needs_rebuild column to jobs if it doesn't exist yet
        try:
            await db.execute("ALTER TABLE jobs ADD COLUMN needs_rebuild BOOLEAN DEFAULT 0")
            await db.commit()
        except Exception:
            pass  # Column already exists
        # Migration: add author and cover_path columns to jobs
        for col_sql in (
            "ALTER TABLE jobs ADD COLUMN author TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE jobs ADD COLUMN cover_path TEXT NOT NULL DEFAULT ''",
        ):
            try:
                await db.execute(col_sql)
                await db.commit()
            except Exception:
                pass  # Column already exists
        # Migration: Add image_path column to voices table (idempotent)
        try:
            await db.execute("ALTER TABLE voices ADD COLUMN image_path TEXT")
            await db.commit()
        except sqlite3.OperationalError as e:
            if "duplicate column" not in str(e):
                raise
            await db.rollback()
    finally:
        await db.close()
