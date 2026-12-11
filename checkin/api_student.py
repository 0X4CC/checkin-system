from __future__ import annotations

import hmac
import ipaddress
import re
import sqlite3
from datetime import timedelta

from flask import Blueprint, jsonify, request, session

from .auth import (
    client_ip,
    current_student_session,
    is_rate_limited,
    reset_rate_limit,
    student_required,
    student_session_state,
)
from .db import (
    dynamic_code,
    expected_code,
    get_db,
    get_open_session,
    get_setting,
    session_round_no,
)
from .util import end_of_today_iso, now, now_iso, parse_iso

bp = Blueprint("student", __name__, url_prefix="/api/student")

DEVICE_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
CIDR_SPLIT_RE = re.compile(r"[,，\n;]+")


def _class_name() -> str:
    return get_setting("class_name", "班级早读签到") or "班级早读签到"


def _network_allowed(student_ip: str, admin_ip: str | None) -> bool:
    if not admin_ip:
        return True
    try:
        student_addr = ipaddress.ip_address(student_ip)
    except ValueError:
        return False

    admin_addr = None
    try:
        admin_addr = ipaddress.ip_address(admin_ip)
    except ValueError:
        pass

    if admin_addr is not None:
        if student_addr == admin_addr:
            return True
        # The same public /24 is treated as the same campus network. Public
        # egress addresses from one NAT pool often differ only in the last
        # octet, which used to produce false "网络外" flags.
        if admin_addr.version == 4 and student_addr.version == 4:
            if student_addr in ipaddress.ip_network(
                f"{admin_addr}/24", strict=False
            ):
                return True

    raw = get_setting("network_allowed_cidrs", "") or ""
    for entry in CIDR_SPLIT_RE.split(raw):
        entry = entry.strip()
        if not entry:
            continue
        try:
            if student_addr in ipaddress.ip_network(entry, strict=False):
                return True
        except ValueError:
            continue
    return False


def _student_expires_in() -> int | None:
    expires_at = parse_iso(session.get("student_expires_at"))
    if not expires_at:
        return None
    return max(0, int((expires_at - now()).total_seconds()))


@bp.post("/verify-code")
def verify_code():
    if is_rate_limited("code_limiter"):
        return jsonify(error="rate_limited"), 429

    data = request.get_json(silent=True) or {}
    code = re.sub(r"\s+", "", str(data.get("code", ""))).strip()
    if not code or len(code) > 20:
        return jsonify(error="invalid_code"), 400

    session_row = get_open_session()
    if not session_row:
        return jsonify(error="not_open"), 403

    mode = get_setting("code_mode", "daily")
    if mode == "dynamic":
        current_code, period = dynamic_code(session_row, 0)
        previous_code, _ = dynamic_code(session_row, -1)
        code_ok = hmac.compare_digest(code, current_code) or hmac.compare_digest(
            code, previous_code
        )
        expires = now() + timedelta(seconds=period + 60)
        stored_code = code
    else:
        current_code = expected_code(session_row)
        code_ok = bool(current_code) and hmac.compare_digest(code, current_code)
        expires = parse_iso(end_of_today_iso())
        stored_code = current_code

    if not code_ok:
        return jsonify(error="wrong_code"), 403

    reset_rate_limit("code_limiter")
    session.permanent = True
    session["student_date"] = session_row["date"]
    session["student_session_id"] = session_row["id"]
    session["student_code"] = stored_code
    session["student_expires_at"] = expires.isoformat(timespec="seconds")
    session["student_mode"] = mode
    return jsonify(
        ok=True,
        session_id=session_row["id"],
        round_no=session_round_no(session_row),
        class_name=_class_name(),
        date=session_row["date"],
        is_open=bool(session_row["is_open"]),
        code_mode=mode,
        expires_in=_student_expires_in(),
    )


@bp.get("/roster")
@student_required
def roster():
    session_row = current_student_session()
    if not session_row or not session_row["is_open"]:
        return jsonify(error="session_closed"), 401

    db = get_db()
    students = db.execute(
        "SELECT id, name, student_no FROM students WHERE active = 1 "
        "ORDER BY sort_order, id"
    ).fetchall()
    records = {
        row["student_id"]: row
        for row in db.execute(
            "SELECT * FROM attendance WHERE session_id = ?",
            (session_row["id"],),
        ).fetchall()
    }

    return jsonify(
        session_id=session_row["id"],
        round_no=session_round_no(session_row),
        class_name=_class_name(),
        date=session_row["date"],
        is_open=bool(session_row["is_open"]),
        opened_at=session_row["opened_at"],
        closed_at=session_row["closed_at"],
        late_after_minutes=int(session_row["late_after_minutes"] or 10),
        code_mode=get_setting("code_mode", "daily"),
        expires_in=_student_expires_in(),
        server_time=now_iso(),
        students=[
            {
                "id": student["id"],
                "name": student["name"],
                "student_no": student["student_no"],
                "status": records[student["id"]]["status"]
                if student["id"] in records
                else None,
                "checked_at": records[student["id"]]["checked_at"]
                if student["id"] in records
                else None,
            }
            for student in students
        ],
    )


@bp.post("/checkin")
@student_required
def checkin():
    session_row = current_student_session()
    if not session_row or not session_row["is_open"]:
        return jsonify(error="session_closed"), 403

    db = get_db()
    data = request.get_json(silent=True) or {}
    try:
        student_id = int(data.get("student_id"))
    except (TypeError, ValueError):
        return jsonify(error="invalid_student"), 400

    device_id = str(data.get("device_id", "")).strip()
    if not DEVICE_RE.fullmatch(device_id):
        return jsonify(error="invalid_device"), 400

    student = db.execute(
        "SELECT * FROM students WHERE id = ? AND active = 1", (student_id,)
    ).fetchone()
    if not student:
        return jsonify(error="student_not_found"), 404

    used = db.execute(
        "SELECT student_id FROM attendance WHERE session_id = ? AND device_id = ?",
        (session_row["id"], device_id),
    ).fetchone()
    if used and used["student_id"] != student_id:
        return jsonify(error="device_used"), 409

    existing = db.execute(
        "SELECT * FROM attendance WHERE session_id = ? AND student_id = ?",
        (session_row["id"], student_id),
    ).fetchone()
    if existing:
        return (
            jsonify(
                error="already_checked_in",
                status=existing["status"],
                checked_at=existing["checked_at"],
                network_flagged=bool(existing["network_flagged"]),
            ),
            409,
        )

    late_after = int(session_row["late_after_minutes"] or 10)
    opened_at = parse_iso(session_row["opened_at"])
    status = "present"
    if opened_at is not None and now() > opened_at + timedelta(minutes=late_after):
        status = "late"

    network_flagged = 0
    if get_setting("network_flag_enabled", "1") == "1":
        if not _network_allowed(client_ip(), session_row["admin_ip"]):
            network_flagged = 1

    checked_at = now_iso()
    try:
        db.execute(
            "INSERT INTO attendance"
            "(session_id, date, student_id, status, checked_at, source, ip, "
            " user_agent, device_id, network_flagged) "
            "VALUES(?, ?, ?, ?, ?, 'self', ?, ?, ?, ?)",
            (
                session_row["id"],
                session_row["date"],
                student_id,
                status,
                checked_at,
                client_ip(),
                request.headers.get("User-Agent", "")[:300],
                device_id,
                network_flagged,
            ),
        )
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        existing = db.execute(
            "SELECT * FROM attendance WHERE session_id = ? AND student_id = ?",
            (session_row["id"], student_id),
        ).fetchone()
        if existing:
            return (
                jsonify(
                    error="already_checked_in",
                    status=existing["status"],
                    checked_at=existing["checked_at"],
                    network_flagged=bool(existing["network_flagged"]),
                ),
                409,
            )
        return jsonify(error="device_used"), 409

    return jsonify(
        ok=True,
        session_id=session_row["id"],
        student_id=student_id,
        name=student["name"],
        status=status,
        checked_at=checked_at,
        network_flagged=bool(network_flagged),
    )


@bp.get("/me")
def me():
    valid, error = student_session_state()
    if not valid:
        return jsonify(verified=False, error=error)

    session_row = current_student_session()
    if not session_row or not session_row["is_open"]:
        return jsonify(verified=False, error="session_closed")

    return jsonify(
        verified=True,
        session_id=session_row["id"],
        round_no=session_round_no(session_row),
        class_name=_class_name(),
        date=session_row["date"],
        is_open=True,
        code_mode=get_setting("code_mode", "daily"),
        expires_in=_student_expires_in(),
    )
