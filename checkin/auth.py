from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from functools import wraps

from flask import current_app, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from .db import expected_code, get_session, get_setting, set_setting
from .util import now, parse_iso, today_str


class RateLimiter:
    """Small in-memory sliding-window limiter.

    Two Gunicorn workers each keep their own window, which is fine for this
    scale. The limits are deliberately conservative rather than exact.
    """

    def __init__(self, limit: int = 10, window_seconds: int = 600):
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            bucket = self._hits[key]
            while bucket and now - bucket[0] > self.window:
                bucket.popleft()
            if len(bucket) >= self.limit:
                return False
            bucket.append(now)
            return True

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)


def init_app(app) -> None:
    app.extensions["code_limiter"] = RateLimiter(
        limit=int(app.config.get("CODE_RATE_LIMIT", 100)),
        window_seconds=int(app.config.get("CODE_RATE_WINDOW", 600)),
    )
    app.extensions["login_limiter"] = RateLimiter(
        limit=int(app.config.get("LOGIN_RATE_LIMIT", 20)),
        window_seconds=int(app.config.get("LOGIN_RATE_WINDOW", 600)),
    )


def client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        # Nginx is the only trusted proxy. It overwrites this header with
        # $remote_addr; taking the last value also ignores client-supplied
        # left-hand entries if an extra proxy is ever added.
        return forwarded.split(",")[-1].strip()
    return request.remote_addr or "unknown"


def is_rate_limited(name: str) -> bool:
    if not current_app.config.get("RATE_LIMIT_ENABLED", True):
        return False
    limiter = current_app.extensions.get(name)
    if limiter is None:
        return False
    return not limiter.allow(client_ip())


def reset_rate_limit(name: str) -> None:
    limiter = current_app.extensions.get(name)
    if limiter is not None:
        limiter.reset(client_ip())


def admin_configured() -> bool:
    return bool(get_setting("admin_password_hash"))


def set_admin_password(password: str) -> None:
    set_setting("admin_password_hash", generate_password_hash(password))


def check_admin_password(password: str) -> bool:
    stored = get_setting("admin_password_hash")
    if not stored:
        return False
    return check_password_hash(stored, password)


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("admin"):
            return jsonify(error="admin_required"), 401
        return fn(*args, **kwargs)

    return wrapper


def _clear_student_session() -> None:
    session.pop("student_date", None)
    session.pop("student_code", None)
    session.pop("student_expires_at", None)
    session.pop("student_mode", None)
    session.pop("student_session_id", None)


def current_student_session():
    session_id = session.get("student_session_id")
    if not session_id:
        return None
    try:
        return get_session(int(session_id))
    except (TypeError, ValueError):
        return None


def student_session_state() -> tuple[bool, str | None]:
    date = today_str()
    if session.get("student_date") != date:
        return False, "code_required"

    session_row = current_student_session()
    if (
        not session_row
        or not session_row["is_open"]
        or session_row["date"] != date
    ):
        _clear_student_session()
        return False, "session_closed"

    expires_at = parse_iso(session.get("student_expires_at"))
    if expires_at is None or now() > expires_at:
        _clear_student_session()
        return False, "code_expired"

    mode = get_setting("code_mode", "daily")
    if session.get("student_mode") != mode:
        _clear_student_session()
        return False, "code_required"

    if mode in ("daily", "fixed"):
        current_code = expected_code(session_row)
        if not session.get("student_code") or session.get("student_code") != current_code:
            _clear_student_session()
            return False, "code_required"

    return True, None


def student_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        valid, error = student_session_state()
        if not valid:
            return jsonify(error=error or "code_required"), 401
        return fn(*args, **kwargs)

    return wrapper
