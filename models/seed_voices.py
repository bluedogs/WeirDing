"""Seed the database with Ephergent character voices."""
import json
import shutil
import sqlite3
import sys
from pathlib import Path

# Allow importing characters_data from the repo root
sys.path.insert(0, str(Path(__file__).parent.parent))
from characters_data import CHARACTERS as EPHERGENT_CHARACTERS


def seed_voices(db_path: Path, ephergent_repo: Path, voice_dir: Path):
    """Insert Ephergent characters into voices table if not already present."""
    db = sqlite3.connect(str(db_path))

    for slug, char in EPHERGENT_CHARACTERS.items():
        row = db.execute("SELECT id FROM voices WHERE slug=?", (slug,)).fetchone()
        if row:
            continue

        ref_src = ephergent_repo / char.ref_audio_path
        sample_dst = voice_dir / f"{slug}_sample.wav"
        ref_dst = voice_dir / f"{slug}_ref.wav"

        if ref_src.exists():
            shutil.copy2(ref_src, sample_dst)
            shutil.copy2(ref_src, ref_dst)
        else:
            sample_dst = None
            ref_dst = None

        db.execute(
            """INSERT INTO voices (name, slug, description, voice_type, sample_audio_path,
               ref_audio_path, ref_text, speaking_style, emotional_range)
               VALUES (?, ?, ?, 'ephergent', ?, ?, ?, ?, ?)""",
            (
                char.name, slug, char.voice_description,
                str(sample_dst) if sample_dst else None,
                str(ref_dst) if ref_dst else None,
                char.ref_text, char.speaking_style,
                json.dumps(char.emotional_range),
            ),
        )

    db.commit()
    db.close()
