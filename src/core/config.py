"""Runtime configuration resolved from environment with sane defaults."""
import os
from pathlib import Path


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


DATA_DIR = Path(os.getenv("APP_DATA_DIR", "/app/data"))
DB_PATH = DATA_DIR / "openwrt-mgr.db"
SECRET_KEY_PATH = DATA_DIR / ".secret.key"
PORT = _int("APP_PORT", 18080)
SCAN_TIMEOUT = _int("SCAN_TIMEOUT", 1)
SCAN_WORKERS = _int("SCAN_WORKERS", 64)

# Token cache TTL in seconds; LuCI tokens expire server-side.
TOKEN_TTL = 300

DATA_DIR.mkdir(parents=True, exist_ok=True)
