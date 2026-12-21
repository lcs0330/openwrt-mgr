"""SQLite persistence for devices and settings.

Uses a single connection per request with WAL mode for concurrent reads.
"""
import sqlite3
from contextlib import contextmanager
from typing import Any, Dict, List

from .config import DB_PATH


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS devices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                host TEXT NOT NULL,
                port INTEGER NOT NULL DEFAULT 80,
                username TEXT NOT NULL DEFAULT 'root',
                password_enc TEXT NOT NULL DEFAULT '',
                ssh_port INTEGER NOT NULL DEFAULT 22,
                use_https INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                UNIQUE(host, port)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        conn.commit()


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    d["use_https"] = bool(d.get("use_https"))
    return d


def list_devices() -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM devices ORDER BY id").fetchall()
    return [row_to_dict(r) for r in rows]


def get_device(device_id: int) -> Dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone()
    return row_to_dict(row) if row else None


def create_device(data: Dict[str, Any]) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO devices
               (name, host, port, username, password_enc, ssh_port, use_https)
               VALUES (?,?,?,?,?,?,?)""",
            (data["name"], data["host"], data.get("port", 80),
             data.get("username", "root"), data.get("password_enc", ""),
             data.get("ssh_port", 22), int(data.get("use_https", False))),
        )
        return cur.lastrowid


def update_device(device_id: int, data: Dict[str, Any]) -> bool:
    allowed = {"name", "host", "port", "username", "password_enc", "ssh_port", "use_https"}
    fields = [k for k in data if k in allowed]
    if not fields:
        return False
    sets = ", ".join(f"{k}=?" for k in fields)
    values = [int(data[k]) if k == "use_https" else data[k] for k in fields]
    with get_conn() as conn:
        cur = conn.execute(
            f"UPDATE devices SET {sets} WHERE id=?", (*values, device_id)
        )
        return cur.rowcount > 0


def delete_device(device_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM devices WHERE id=?", (device_id,))
        return cur.rowcount > 0


def get_setting(key: str, default: str = "") -> str:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
