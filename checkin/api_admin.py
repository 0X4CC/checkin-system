from __future__ import annotations

import csv
import io
import ipaddress
import re
import secrets
from datetime import datetime

from flask import Blueprint, Response, jsonify, request, session

from .auth import (
    admin_configured,
    admin_required,
    check_admin_password,
    client_ip,
    is_rate_limited,
    reset_rate_limit,
    set_admin_password,
)
from .db import (
    close_session,
    code_expires_in,
    create_session,
    dynamic_code,
    dynamic_period,
    expected_code,
    get_db,
    get_latest_session,
    get_open_session,
    get_session,
    get_setting,
    get_today_sessions,
    session_round_no,
    set_setting,
)
from .util import now_iso, today_str

bp = Blueprint("admin", __name__, url_prefix="/api/admin")

STATUSES = {"present", "late", "leave", "absent"}
STATUS_LABELS = {"present": "已到", "late": "迟到", "leave": "请假", "absent": "缺勤"}
SOURCE_LABELS = {"self": "学生自助", "admin": "管理员"}
CIDR_SPLIT_RE = re.compile(r"[,，\n;]+")


def _json() -> dict:
    return request.get_json(silent=True) or {}


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "on", "yes")


def _class_name() -> str:
    return get_setting("class_name", "班级早读签到") or "班级早读签到"


def _student_payload(row, record=None) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "student_no": row["student_no"],
        "active": bool(row["active"]),
        "sort_order": row["sort_order"],
        "status": record["status"] if record else None,
        "checked_at": record["checked_at"] if record else None,
        "source": record["source"] if record else None,
        "note": record["note"] if record else None,
        "network_flagged": bool(record["network_flagged"]) if record else False,
    }


def _session_students(db, session_row) -> list[dict]:
    students = db.execute(
        "SELECT * FROM students WHERE active = 1 OR id IN "
        "(SELECT student_id FROM attendance WHERE session_id = ?) "
        "ORDER BY sort_order, id",
        (session_row["id"],),
    ).fetchall()
    records = {
        row["student_id"]: row
        for row in db.execute(
            "SELECT * FROM attendance WHERE session_id = ?",
            (session_row["id"],),
        ).fetchall()
    }
    return [_student_payload(s, records.get(s["id"])) for s in students]


def _session_counts(db, session_row) -> dict:
    status_rows = db.execute(
        "SELECT status, COUNT(*) AS n FROM attendance "
        "WHERE session_id = ? GROUP BY status",
        (session_row["id"],),
    ).fetchall()
    counts = {"present": 0, "late": 0, "leave": 0, "absent": 0}
    for row in status_rows:
        if row["status"] in counts:
            counts[row["status"]] = int(row["n"])
    recorded = sum(counts.values())
    total = db.execute(
        "SELECT COUNT(*) AS n FROM students WHERE active = 1 OR id IN "
        "(SELECT student_id FROM attendance WHERE session_id = ?)",
        (session_row["id"],),
    ).fetchone()["n"]
    total = max(int(total), recorded)
    network_flagged = db.execute(
        "SELECT COUNT(*) AS n FROM attendance "
        "WHERE session_id = ? AND network_flagged = 1",
        (session_row["id"],),
    ).fetchone()["n"]
    return {
        "total": total,
        "checked_in": counts["present"] + counts["late"],
        "present": counts["present"],
        "late": counts["late"],
        "leave": counts["leave"],
        "absent": counts["absent"],
        "unsigned": max(0, total - recorded),
        "network_flagged": int(network_flagged),
    }


def _session_summary(db, session_row) -> dict:
    counts = _session_counts(db, session_row)
    return {
        "id": session_row["id"],
        "date": session_row["date"],
        "round_no": session_round_no(session_row),
        "is_open": bool(session_row["is_open"]),
        "opened_at": session_row["opened_at"],
        "closed_at": session_row["closed_at"],
        **counts,
    }


def _session_payload(db, session_row) -> dict:
    mode = get_setting("code_mode", "daily")
    period = dynamic_period()
    if session_row["is_open"] and mode == "dynamic":
        code, period = dynamic_code(session_row)
        expires_in = code_expires_in(period)
    else:
        expires_in = None
        code = expected_code(session_row) if mode != "dynamic" else None

    students = _session_students(db, session_row)
    counts = _session_counts(db, session_row)
    return {
        "id": session_row["id"],
        "date": session_row["date"],
        "round_no": session_round_no(session_row),
        "is_open": bool(session_row["is_open"]),
        "opened_at": session_row["opened_at"],
        "closed_at": session_row["closed_at"],
        "code": code,
        "code_mode": mode,
        "code_expires_in": expires_in,
        "dynamic_period_seconds": period,
        "admin_ip": session_row["admin_ip"],
        "late_after_minutes": int(session_row["late_after_minutes"] or 10),
        "students": students,
        "stats": counts,
    }


def _payload_for_session(session_row) -> dict:
    db = get_db()
    sessions = get_today_sessions(session_row["date"])
    return {
        "class_name": _class_name(),
        "date": session_row["date"],
        "student_url": request.host_url.rstrip("/") + "/",
        "session": _session_payload(db, session_row),
        "sessions_today": [_session_summary(db, s) for s in sessions],
        "code_mode": get_setting("code_mode", "daily"),
        "dynamic_period_seconds": dynamic_period(),
        "network_flag_enabled": get_setting("network_flag_enabled", "1") == "1",
        "network_allowed_cidrs": get_setting("network_allowed_cidrs", "") or "",
        "late_after_minutes": int(get_setting("late_after_minutes", "10") or 10),
    }


def _today_payload(session_id: int | None = None) -> dict | None:
    db = get_db()
    if session_id is not None:
        session_row = get_session(session_id)
        if not session_row:
            return None
        return _payload_for_session(session_row)

    session_row = get_open_session() or get_latest_session()
    if session_row:
        return _payload_for_session(session_row)

    return {
        "class_name": _class_name(),
        "date": today_str(),
        "student_url": request.host_url.rstrip("/") + "/",
        "session": None,
        "sessions_today": [],
        "code_mode": get_setting("code_mode", "daily"),
        "dynamic_period_seconds": dynamic_period(),
        "network_flag_enabled": get_setting("network_flag_enabled", "1") == "1",
        "network_allowed_cidrs": get_setting("network_allowed_cidrs", "") or "",
        "late_after_minutes": int(get_setting("late_after_minutes", "10") or 10),
    }


def _csv_response(text: str, filename: str) -> Response:
    return Response(
        "﻿" + text,
        content_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _parse_student_lines(text: str) -> list[tuple[str, str | None]]:
    items: list[tuple[str, str | None]] = []
    for raw in text.splitlines():
        line = raw.strip().lstrip("﻿")
        if not line:
            continue
        if "姓名" in line or "学号" in line:
            continue
        name = ""
        student_no: str | None = None
        parts = re.split(r"[,，\t]+", line)
        if len(parts) >= 2:
            first = parts[0].strip()
            second = parts[1].strip()
            first_is_code = bool(re.fullmatch(r"[A-Za-z0-9_-]{1,32}", first))
            second_is_code = bool(re.fullmatch(r"[A-Za-z0-9_-]{1,32}", second))
            if first_is_code and not second_is_code:
                student_no, name = first, second
            elif not first_is_code and second_is_code:
                name, student_no = first, second
            else:
                name = second
                if first_is_code:
                    student_no = first
        else:
            match = re.match(r"^([A-Za-z0-9_-]{1,32})\s+(.+)$", line)
            if match:
                student_no, name = match.group(1), match.group(2).strip()
            else:
                match = re.match(r"^(.+?)\s+([A-Za-z0-9_-]{1,32})$", line)
                if match:
                    name, student_no = match.group(1).strip(), match.group(2)
                else:
                    name = line
        name = name.strip()[:50]
        if name:
            items.append((name, student_no[:32] if student_no else None))
    return items


@bp.post("/login")
def login():
    if is_rate_limited("login_limiter"):
        return jsonify(error="rate_limited"), 429
    if not admin_configured():
        return jsonify(error="not_configured"), 503

    data = _json()
    password = str(data.get("password", ""))
    if not password or not check_admin_password(password):
        return jsonify(error="wrong_password"), 403

    reset_rate_limit("login_limiter")
    session.clear()
    session.permanent = True
    session["admin"] = True
    session["admin_at"] = now_iso()
    return jsonify(ok=True)


@bp.post("/logout")
@admin_required
def logout():
    session.clear()
    return jsonify(ok=True)


@bp.get("/me")
def me():
    return jsonify(
        logged_in=bool(session.get("admin")),
        configured=admin_configured(),
        class_name=_class_name(),
    )


@bp.get("/today")
@admin_required
def today():
    session_id = request.args.get("session_id", type=int)
    payload = _today_payload(session_id)
    if payload is None:
        return jsonify(error="session_not_found"), 404
    return jsonify(payload)


@bp.get("/session/<int:session_id>")
@admin_required
def session_detail(session_id: int):
    session_row = get_session(session_id)
    if not session_row:
        return jsonify(error="session_not_found"), 404
    return jsonify(_payload_for_session(session_row))


@bp.get("/sessions/today")
@admin_required
def sessions_today():
    db = get_db()
    return jsonify(
        sessions=[_session_summary(db, s) for s in get_today_sessions()]
    )


@bp.get("/history/sessions")
@admin_required
def history_sessions():
    limit = request.args.get("limit", default=180, type=int)
    limit = max(1, min(500, limit))
    db = get_db()
    rows = db.execute(
        "SELECT * FROM sessions ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return jsonify(sessions=[_session_summary(db, s) for s in rows])


@bp.post("/session/open")
@admin_required
def open_session():
    new_session = create_session(admin_ip=client_ip())
    return jsonify(_payload_for_session(new_session))


@bp.post("/session/<int:session_id>/close")
@admin_required
def close_session_endpoint(session_id: int):
    session_row = get_session(session_id)
    if not session_row:
        return jsonify(error="session_not_found"), 404
    updated = close_session(session_id)
    return jsonify(_payload_for_session(updated))


@bp.post("/session/<int:session_id>/refresh-ip")
@admin_required
def refresh_ip(session_id: int):
    session_row = get_session(session_id)
    if not session_row:
        return jsonify(error="session_not_found"), 404
    db = get_db()
    db.execute(
        "UPDATE sessions SET admin_ip = ? WHERE id = ?",
        (client_ip(), session_id),
    )
    db.commit()
    return jsonify(_payload_for_session(get_session(session_id)))


@bp.post("/session/<int:session_id>/regenerate-code")
@admin_required
def regenerate_code(session_id: int):
    session_row = get_session(session_id)
    if not session_row:
        return jsonify(error="session_not_found"), 404
    mode = get_setting("code_mode", "daily")
    if mode == "fixed":
        return jsonify(error="fixed_mode"), 400
    if mode == "dynamic":
        return jsonify(error="dynamic_mode"), 400
    new_code = f"{secrets.randbelow(900000) + 100000}"
    db = get_db()
    db.execute(
        "UPDATE sessions SET code = ? WHERE id = ?", (new_code, session_id)
    )
    db.commit()
    return jsonify(_payload_for_session(get_session(session_id)))


@bp.post("/attendance/<int:student_id>")
@admin_required
def mark_attendance(student_id: int):
    data = _json()
    status = data.get("status")
    if status not in STATUSES:
        return jsonify(error="invalid_status"), 400
    note = str(data.get("note", ""))[:200]

    session_id = data.get("session_id")
    try:
        session_id = int(session_id) if session_id is not None else None
    except (TypeError, ValueError):
        return jsonify(error="invalid_session"), 400
    session_row = get_session(session_id) if session_id else (
        get_open_session() or get_latest_session()
    )
    if not session_row:
        return jsonify(error="session_not_found"), 404

    db = get_db()
    student = db.execute(
        "SELECT * FROM students WHERE id = ?", (student_id,)
    ).fetchone()
    if not student:
        return jsonify(error="student_not_found"), 404

    checked_at = now_iso()
    db.execute(
        "INSERT INTO attendance"
        "(session_id, date, student_id, status, checked_at, source, note) "
        "VALUES(?, ?, ?, ?, ?, 'admin', ?) "
        "ON CONFLICT(session_id, student_id) DO UPDATE SET "
        "status = excluded.status, checked_at = excluded.checked_at, "
        "source = 'admin', note = excluded.note",
        (
            session_row["id"],
            session_row["date"],
            student_id,
            status,
            checked_at,
            note,
        ),
    )
    db.commit()
    return jsonify(
        ok=True,
        session_id=session_row["id"],
        student_id=student_id,
        status=status,
        checked_at=checked_at,
    )


@bp.delete("/attendance/<int:student_id>")
@admin_required
def delete_attendance(student_id: int):
    session_id = request.args.get("session_id", type=int)
    if not session_id:
        return jsonify(error="session_id_required"), 400
    session_row = get_session(session_id)
    if not session_row:
        return jsonify(error="session_not_found"), 404
    db = get_db()
    cur = db.execute(
        "DELETE FROM attendance WHERE session_id = ? AND student_id = ?",
        (session_id, student_id),
    )
    db.commit()
    if cur.rowcount == 0:
        return jsonify(error="not_found"), 404
    return jsonify(ok=True)


@bp.get("/students")
@admin_required
def list_students():
    rows = get_db().execute(
        "SELECT * FROM students ORDER BY active DESC, sort_order, id"
    ).fetchall()
    return jsonify(
        students=[
            {
                "id": r["id"],
                "name": r["name"],
                "student_no": r["student_no"],
                "active": bool(r["active"]),
                "sort_order": r["sort_order"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]
    )


@bp.post("/students")
@admin_required
def add_student():
    data = _json()
    name = str(data.get("name", "")).strip()
    student_no = str(data.get("student_no", "")).strip() or None
    if not name or len(name) > 50:
        return jsonify(error="invalid_name"), 400
    if student_no and len(student_no) > 32:
        return jsonify(error="invalid_student_no"), 400

    db = get_db()
    max_order = db.execute(
        "SELECT COALESCE(MAX(sort_order), 0) AS m FROM students"
    ).fetchone()["m"]
    cur = db.execute(
        "INSERT INTO students(name, student_no, active, sort_order, created_at) "
        "VALUES(?, ?, 1, ?, ?)",
        (name, student_no, max_order + 1, now_iso()),
    )
    db.commit()
    return jsonify(ok=True, id=cur.lastrowid)


@bp.put("/students/<int:student_id>")
@admin_required
def update_student(student_id: int):
    data = _json()
    db = get_db()
    student = db.execute(
        "SELECT * FROM students WHERE id = ?", (student_id,)
    ).fetchone()
    if not student:
        return jsonify(error="student_not_found"), 404

    name = str(data.get("name", student["name"])).strip()
    if not name or len(name) > 50:
        return jsonify(error="invalid_name"), 400

    raw_no = data.get("student_no", student["student_no"])
    student_no = (str(raw_no).strip() or None) if raw_no is not None else None
    if student_no and len(student_no) > 32:
        return jsonify(error="invalid_student_no"), 400

    active = 1 if data.get("active", bool(student["active"])) else 0
    try:
        sort_order = int(data.get("sort_order", student["sort_order"]))
    except (TypeError, ValueError):
        sort_order = student["sort_order"]

    db.execute(
        "UPDATE students SET name = ?, student_no = ?, active = ?, sort_order = ? "
        "WHERE id = ?",
        (name, student_no, active, sort_order, student_id),
    )
    db.commit()
    return jsonify(ok=True)


@bp.delete("/students/<int:student_id>")
@admin_required
def delete_student(student_id: int):
    db = get_db()
    student = db.execute(
        "SELECT * FROM students WHERE id = ?", (student_id,)
    ).fetchone()
    if not student:
        return jsonify(error="student_not_found"), 404

    has_records = db.execute(
        "SELECT 1 FROM attendance WHERE student_id = ? LIMIT 1", (student_id,)
    ).fetchone()
    if has_records:
        db.execute("UPDATE students SET active = 0 WHERE id = ?", (student_id,))
        db.commit()
        return jsonify(ok=True, soft_deleted=True)

    db.execute("DELETE FROM students WHERE id = ?", (student_id,))
    db.commit()
    return jsonify(ok=True, soft_deleted=False)


@bp.post("/students/import")
@admin_required
def import_students():
    data = _json()
    text = str(data.get("text", ""))
    if not text.strip():
        return jsonify(error="empty_text"), 400
    if len(text) > 20000:
        return jsonify(error="text_too_long"), 400

    items = _parse_student_lines(text)
    db = get_db()
    existing = {
        (row["name"], row["student_no"] or "")
        for row in db.execute("SELECT name, student_no FROM students").fetchall()
    }
    existing_names = {name for name, _ in existing}
    max_order = db.execute(
        "SELECT COALESCE(MAX(sort_order), 0) AS m FROM students"
    ).fetchone()["m"]

    added = 0
    skipped = 0
    for name, student_no in items:
        key = (name, student_no or "")
        if key in existing or (student_no is None and name in existing_names):
            skipped += 1
            continue
        max_order += 1
        db.execute(
            "INSERT INTO students(name, student_no, active, sort_order, created_at) "
            "VALUES(?, ?, 1, ?, ?)",
            (name, student_no, max_order, now_iso()),
        )
        existing.add(key)
        existing_names.add(name)
        added += 1
    db.commit()
    return jsonify(ok=True, added=added, skipped=skipped, total=len(items))


@bp.get("/export-students.csv")
@admin_required
def export_students():
    rows = get_db().execute(
        "SELECT name, student_no, active, created_at FROM students "
        "ORDER BY active DESC, sort_order, id"
    ).fetchall()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["姓名", "学号", "状态", "添加时间"])
    for row in rows:
        writer.writerow(
            [
                row["name"],
                row["student_no"] or "",
                "在读" if row["active"] else "已停用",
                row["created_at"],
            ]
        )
    return _csv_response(buf.getvalue(), "students.csv")


@bp.get("/stats")
@admin_required
def stats():
    db = get_db()
    session_rows = db.execute(
        "SELECT id, date FROM sessions ORDER BY date, id"
    ).fetchall()
    students = db.execute(
        "SELECT * FROM students WHERE active = 1 ORDER BY sort_order, id"
    ).fetchall()
    records = db.execute(
        "SELECT session_id, student_id, status FROM attendance"
    ).fetchall()
    by_student: dict[int, dict[int, str]] = {}
    for row in records:
        by_student.setdefault(row["student_id"], {})[row["session_id"]] = row[
            "status"
        ]

    result = []
    for student in students:
        created_date = (student["created_at"] or "")[:10]
        valid_sessions = [
            s for s in session_rows if s["date"] >= created_date
        ]
        counts = {"present": 0, "late": 0, "leave": 0, "absent": 0, "unsigned": 0}
        for session_row in valid_sessions:
            status = by_student.get(student["id"], {}).get(session_row["id"])
            if status in counts:
                counts[status] += 1
            else:
                counts["unsigned"] += 1
        total = len(valid_sessions)
        rate = (
            round((counts["present"] + counts["late"]) / total * 100, 1)
            if total
            else 0.0
        )
        result.append(
            {
                "id": student["id"],
                "name": student["name"],
                "student_no": student["student_no"],
                "total_sessions": total,
                **counts,
                "attendance_rate": rate,
            }
        )
    return jsonify(total_sessions=len(session_rows), students=result)


@bp.get("/export.csv")
@admin_required
def export_csv():
    session_id = request.args.get("session_id", type=int)
    session_row = get_session(session_id) if session_id else (
        get_open_session() or get_latest_session()
    )
    if not session_row:
        return jsonify(error="session_not_found"), 404

    db = get_db()
    rows = db.execute(
        "SELECT s.id, s.name, s.student_no, "
        "a.status, a.checked_at, a.source, a.note, a.network_flagged "
        "FROM students s "
        "LEFT JOIN attendance a ON a.student_id = s.id AND a.session_id = ? "
        "WHERE s.active = 1 OR a.id IS NOT NULL "
        "ORDER BY s.sort_order, s.id",
        (session_row["id"],),
    ).fetchall()

    round_no = session_round_no(session_row)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["日期", "轮次", "学号", "姓名", "状态", "记录时间", "来源", "网络", "备注"]
    )
    for row in rows:
        status = row["status"]
        status_label = STATUS_LABELS.get(status, "未签")
        checked_time = ""
        if row["checked_at"]:
            try:
                checked_time = datetime.fromisoformat(row["checked_at"]).strftime(
                    "%H:%M:%S"
                )
            except ValueError:
                checked_time = row["checked_at"]
        writer.writerow(
            [
                session_row["date"],
                f"第{round_no}轮",
                row["student_no"] or "",
                row["name"],
                status_label,
                checked_time,
                SOURCE_LABELS.get(row["source"], "") if row["source"] else "",
                "网络外" if row["network_flagged"] else "",
                row["note"] or "",
            ]
        )
    return _csv_response(
        buf.getvalue(),
        f"checkin-{session_row['date']}-r{round_no}.csv",
    )


@bp.get("/settings")
@admin_required
def get_settings():
    return jsonify(
        class_name=_class_name(),
        late_after_minutes=int(get_setting("late_after_minutes", "10") or 10),
        code_mode=get_setting("code_mode", "daily"),
        fixed_code=get_setting("fixed_code", "") or "",
        dynamic_period_seconds=dynamic_period(),
        network_flag_enabled=get_setting("network_flag_enabled", "1") == "1",
        network_allowed_cidrs=get_setting("network_allowed_cidrs", "") or "",
        student_url=request.host_url.rstrip("/") + "/",
    )


@bp.put("/settings")
@admin_required
def update_settings():
    data = _json()
    updates: dict[str, object] = {}

    if "class_name" in data:
        class_name = str(data["class_name"]).strip()
        if not class_name or len(class_name) > 50:
            return jsonify(error="invalid_class_name"), 400
        updates["class_name"] = class_name

    if "late_after_minutes" in data:
        try:
            late_after = int(data["late_after_minutes"])
        except (TypeError, ValueError):
            return jsonify(error="invalid_late_after"), 400
        if late_after < 0 or late_after > 120:
            return jsonify(error="invalid_late_after"), 400
        updates["late_after_minutes"] = late_after

    if "code_mode" in data:
        code_mode = str(data["code_mode"])
        if code_mode not in ("daily", "dynamic", "fixed"):
            return jsonify(error="invalid_code_mode"), 400
        if code_mode == "fixed":
            fixed_code = str(
                data.get("fixed_code", get_setting("fixed_code", ""))
            ).strip()
            if not re.fullmatch(r"\d{6}", fixed_code):
                return jsonify(error="invalid_fixed_code"), 400
            updates["fixed_code"] = fixed_code
        updates["code_mode"] = code_mode

    if "dynamic_period_seconds" in data:
        try:
            period = int(data["dynamic_period_seconds"])
        except (TypeError, ValueError):
            return jsonify(error="invalid_dynamic_period"), 400
        if period < 20 or period > 600:
            return jsonify(error="invalid_dynamic_period"), 400
        updates["dynamic_period_seconds"] = period

    if "network_flag_enabled" in data:
        updates["network_flag_enabled"] = "1" if _as_bool(
            data["network_flag_enabled"]
        ) else "0"

    if "network_allowed_cidrs" in data:
        raw = str(data["network_allowed_cidrs"]).strip()
        entries = [entry.strip() for entry in CIDR_SPLIT_RE.split(raw) if entry.strip()]
        for entry in entries:
            try:
                ipaddress.ip_network(entry, strict=False)
            except ValueError:
                return jsonify(error="invalid_network"), 400
        updates["network_allowed_cidrs"] = "\n".join(entries)

    current_password = data.get("current_password")
    new_password = data.get("new_password")
    if new_password:
        if not current_password or not check_admin_password(str(current_password)):
            return jsonify(error="wrong_password"), 403
        if len(str(new_password)) < 6:
            return jsonify(error="password_too_short"), 400

    for key, value in updates.items():
        set_setting(key, value)
    if new_password:
        set_admin_password(str(new_password))

    return jsonify(ok=True)
