from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import time

from flask import current_app, g

from .util import now_iso, today_str

SCHEMA = """
CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    student_no TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    code TEXT NOT NULL,
    is_open INTEGER NOT NULL DEFAULT 0,
    opened_at TEXT NOT NULL,
    closed_at TEXT,
    late_after_minutes INTEGER NOT NULL DEFAULT 10,
    dynamic_secret TEXT,
    admin_ip TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sessions_date ON sessions(date);
CREATE INDEX IF NOT EXISTS idx_sessions_open ON sessions(is_open);

CREATE TABLE IF NOT EXISTS attendance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    date TEXT NOT NULL,
    student_id INTEGER NOT NULL REFERENCES students(id),
    status TEXT NOT NULL CHECK (status IN ('present', 'late', 'leave', 'absent')),
    checked_at TEXT,
    source TEXT NOT NULL DEFAULT 'self',
    ip TEXT,
    user_agent TEXT,
    device_id TEXT,
    network_flagged INTEGER NOT NULL DEFAULT 0,
    note TEXT,
    UNIQUE (session_id, student_id)
);

CREATE INDEX IF NOT EXISTS idx_attendance_session ON attendance(session_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_attendance_device
    ON attendance(session_id, device_id) WHERE device_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DATABASE"], timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=10000")
        g.db = conn
    return g.db


def close_db(_exc=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def _table_exists(db: sqlite3.Connection, name: str) -> bool:
    return (
        db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (name,),
        ).fetchone()
        is not None
    )


def _columns(db: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}


def _prepare_legacy_tables(db: sqlite3.Connection) -> None:
    """Rename the single-session-per-day tables before creating the new schema."""
    has_sessions = _table_exists(db, "sessions")
    has_daily = _table_exists(db, "daily_sessions")
    has_attendance = _table_exists(db, "attendance")

    if not has_sessions and has_daily:
        db.execute("ALTER TABLE daily_sessions RENAME TO daily_sessions_legacy")
        if has_attendance and "session_id" not in _columns(db, "attendance"):
            db.execute("ALTER TABLE attendance RENAME TO attendance_legacy")
    elif has_sessions and has_attendance:
        if "session_id" not in _columns(db, "attendance"):
            if not _table_exists(db, "attendance_legacy"):
                db.execute("ALTER TABLE attendance RENAME TO attendance_legacy")
    db.commit()


def _migrate_legacy_rows(db: sqlite3.Connection) -> None:
    if not _table_exists(db, "daily_sessions_legacy"):
        return
    if db.execute("SELECT COUNT(*) AS n FROM sessions").fetchone()["n"] > 0:
        # Already used the new schema; keep the old tables only as a backup.
        return

    legacy_sessions = db.execute(
        "SELECT * FROM daily_sessions_legacy ORDER BY date"
    ).fetchall()
    legacy_session_cols = _columns(db, "daily_sessions_legacy")
    session_map: dict[str, int] = {}
    for row in legacy_sessions:
        opened_at = row["opened_at"] or row["created_at"] or now_iso()
        closed_at = row["closed_at"] if "closed_at" in legacy_session_cols else None
        dynamic_secret = (
            row["dynamic_secret"] if "dynamic_secret" in legacy_session_cols else None
        )
        admin_ip = row["admin_ip"] if "admin_ip" in legacy_session_cols else None
        cur = db.execute(
            "INSERT INTO sessions"
            "(date, code, is_open, opened_at, closed_at, late_after_minutes, "
            " dynamic_secret, admin_ip, created_at) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                row["date"],
                row["code"],
                row["is_open"],
                opened_at,
                closed_at,
                row["late_after_minutes"],
                dynamic_secret,
                admin_ip,
                row["created_at"] or opened_at,
            ),
        )
        session_map[row["date"]] = cur.lastrowid

    if not _table_exists(db, "attendance_legacy"):
        return
    legacy_attendance = db.execute("SELECT * FROM attendance_legacy").fetchall()
    legacy_attendance_cols = _columns(db, "attendance_legacy")
    for row in legacy_attendance:
        session_id = session_map.get(row["date"])
        if not session_id:
            continue
        db.execute(
            "INSERT OR IGNORE INTO attendance"
            "(session_id, date, student_id, status, checked_at, source, ip, "
            " user_agent, device_id, network_flagged, note) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                session_id,
                row["date"],
                row["student_id"],
                row["status"],
                row["checked_at"],
                row["source"],
                row["ip"],
                row["user_agent"],
                row["device_id"] if "device_id" in legacy_attendance_cols else None,
                row["network_flagged"]
                if "network_flagged" in legacy_attendance_cols
                else 0,
                row["note"] if "note" in legacy_attendance_cols else None,
            ),
        )


def _apply_session_indexes(db: sqlite3.Connection) -> None:
    # Only one open round per day. Close leftovers from old days and keep the
    # newest open row if a legacy database had duplicates.
    db.execute(
        "UPDATE sessions SET is_open = 0, "
        "closed_at = COALESCE(closed_at, opened_at) "
        "WHERE is_open = 1 AND date < ?",
        (today_str(),),
    )
    db.execute(
        "UPDATE sessions SET is_open = 0, "
        "closed_at = COALESCE(closed_at, opened_at) "
        "WHERE is_open = 1 AND id NOT IN "
        "(SELECT MAX(id) FROM sessions WHERE is_open = 1 GROUP BY date)"
    )
    db.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_one_open_per_date "
        "ON sessions(date) WHERE is_open = 1"
    )


def init_db() -> None:
    db = get_db()
    _prepare_legacy_tables(db)
    db.executescript(SCHEMA)
    _migrate_legacy_rows(db)
    _apply_session_indexes(db)
    db.commit()


def init_app(app) -> None:
    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()


def get_setting(key: str, default: str | None = None) -> str | None:
    row = get_db().execute(
        "SELECT value FROM settings WHERE key = ?", (key,)
    ).fetchone()
    return row["value"] if row else default


def set_setting(key: str, value) -> None:
    db = get_db()
    db.execute(
        "INSERT INTO settings(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )
    db.commit()


def get_open_session(date: str | None = None) -> sqlite3.Row | None:
    date = date or today_str()
    return get_db().execute(
        "SELECT * FROM sessions WHERE date = ? AND is_open = 1 "
        "ORDER BY id DESC LIMIT 1",
        (date,),
    ).fetchone()


def get_session(session_id: int) -> sqlite3.Row | None:
    return get_db().execute(
        "SELECT * FROM sessions WHERE id = ?", (session_id,)
    ).fetchone()


def get_latest_session(date: str | None = None) -> sqlite3.Row | None:
    date = date or today_str()
    return get_db().execute(
        "SELECT * FROM sessions WHERE date = ? ORDER BY id DESC LIMIT 1",
        (date,),
    ).fetchone()


def get_today_sessions(date: str | None = None) -> list[sqlite3.Row]:
    date = date or today_str()
    return get_db().execute(
        "SELECT * FROM sessions WHERE date = ? ORDER BY id", (date,)
    ).fetchall()


def create_session(date: str | None = None, admin_ip: str | None = None) -> sqlite3.Row:
    date = date or today_str()
    db = get_db()
    now = now_iso()
    late_after = int(get_setting("late_after_minutes", "10") or 10)
    code = f"{secrets.randbelow(900000) + 100000}"
    dynamic_secret = secrets.token_hex(16)

    db.execute(
        "UPDATE sessions SET is_open = 0, "
        "closed_at = COALESCE(closed_at, ?) WHERE date = ? AND is_open = 1",
        (now, date),
    )
    cur = db.execute(
        "INSERT INTO sessions"
        "(date, code, is_open, opened_at, late_after_minutes, "
        " dynamic_secret, admin_ip, created_at) "
        "VALUES(?, ?, 1, ?, ?, ?, ?, ?)",
        (date, code, now, late_after, dynamic_secret, admin_ip, now),
    )
    db.commit()
    return get_session(cur.lastrowid)


def close_session(session_id: int) -> sqlite3.Row | None:
    db = get_db()
    db.execute(
        "UPDATE sessions SET is_open = 0, closed_at = ? "
        "WHERE id = ? AND is_open = 1",
        (now_iso(), session_id),
    )
    db.commit()
    return get_session(session_id)


def session_round_no(session_row: sqlite3.Row) -> int:
    row = get_db().execute(
        "SELECT COUNT(*) AS n FROM sessions WHERE date = ? AND id <= ?",
        (session_row["date"], session_row["id"]),
    ).fetchone()
    return int(row["n"])


def expected_code(session_row: sqlite3.Row) -> str:
    if get_setting("code_mode", "daily") == "fixed":
        fixed = get_setting("fixed_code", "") or ""
        if fixed:
            return fixed
    return session_row["code"]


def dynamic_period() -> int:
    try:
        period = int(get_setting("dynamic_period_seconds", "60") or 60)
    except (TypeError, ValueError):
        period = 60
    return max(20, min(600, period))


def dynamic_code(session_row: sqlite3.Row, offset: int = 0) -> tuple[str, int]:
    secret = session_row["dynamic_secret"]
    if not secret:
        db = get_db()
        secret = secrets.token_hex(16)
        db.execute(
            "UPDATE sessions SET dynamic_secret = ? WHERE id = ?",
            (secret, session_row["id"]),
        )
        db.commit()
        session_row = get_session(session_row["id"])

    period = dynamic_period()
    window = int(time.time() // period) + offset
    message = f"{session_row['id']}:{window}".encode("utf-8")
    digest = hmac.new(
        secret.encode("utf-8"), message, hashlib.sha256
    ).hexdigest()
    value = int(digest[:8], 16) % 1000000
    return f"{value:06d}", period


def code_expires_in(period: int) -> int:
    return period - (int(time.time()) % period)
