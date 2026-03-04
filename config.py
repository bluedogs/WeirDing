"""WeirDing configuration. Override with WEIRDING_ prefixed env vars."""
import os
from pathlib import Path

APP_VERSION = "0.0.2"

WORK_DIR = Path(os.environ.get("WEIRDING_WORK_DIR", str(Path.home() / "weirding")))
DATA_DIR = WORK_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
CHUNK_DIR = DATA_DIR / "chunks"
OUTPUT_DIR = DATA_DIR / "output"
VOICE_DIR = DATA_DIR / "voices"
DB_PATH = DATA_DIR / "weirding.db"

HOST = os.environ.get("WEIRDING_HOST", "0.0.0.0")
PORT = int(os.environ.get("WEIRDING_PORT", "8400"))
REDIS_URL = os.environ.get("WEIRDING_REDIS_URL", "redis://localhost:6379/1")
MODEL_SIZE = os.environ.get("WEIRDING_MODEL_SIZE", "auto")
DEVICE = os.environ.get("WEIRDING_DEVICE", "auto")  # auto/cuda/mps/cpu
AUDIO_FORMAT = os.environ.get("WEIRDING_AUDIO_FORMAT", "mp3")
AUDIO_BITRATE = os.environ.get("WEIRDING_AUDIO_BITRATE", "128k")
CHUNK_SIZE_WORDS = int(os.environ.get("WEIRDING_CHUNK_SIZE_WORDS", "200"))
MAX_RETRIES = int(os.environ.get("WEIRDING_MAX_RETRIES", "3"))
CREATOR_TAG = os.environ.get("WEIRDING_CREATOR_TAG", "Created by WeirDing")

EPHERGENT_REPO = Path(os.environ.get(
    "WEIRDING_EPHERGENT_REPO",
    str(Path(__file__).parent.parent.resolve())
))


def ensure_dirs():
    """Create all required data directories."""
    for d in (DATA_DIR, UPLOAD_DIR, CHUNK_DIR, OUTPUT_DIR, VOICE_DIR):
        d.mkdir(parents=True, exist_ok=True)
