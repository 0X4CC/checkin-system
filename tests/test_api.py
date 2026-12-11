from __future__ import annotations

import sqlite3
from datetime import timedelta

import pytest

from checkin import auth, create_app, db
from checkin.util import now, now_iso, today_str


@pytest.fixture
def app(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "test.db"),
            "SECRET_KEY": "test-secret",
            "RATE_LIMIT_ENABLED": False,
        }
    )
    with app.app_context():
        auth.set_admin_password("testpass")
        db.set_setting("class_name", "测试班")
        conn = db.get_db()
        for index, (name, student_no) in enumerate(
            [("张三", "001"), ("李四", "002"), ("王五", "003")], start=1
        ):
            conn.execute(
                "INSERT INTO students(name, student_no, active, sort_order, created_at) "
                "VALUES(?, ?, 1, ?, ?)",
                (name, student_no, index, now_iso()),
            )
        conn.commit()
    return app


@pytest.fixture
def client(app):
    return app.test_client()


def admin_login(client, headers=None):
    response = client.post(
        "/api/admin/login", json={"password": "testpass"}, headers=headers or {}
    )
    assert response.status_code == 200, response.get_json()
    return response


def open_round(client, headers=None):
    response = client.post("/api/admin/session/open", headers=headers or {})
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def verify_student(client, code, headers=None):
    response = client.post(
        "/api/student/verify-code", json={"code": code}, headers=headers or {}
    )
    assert response.status_code == 200, response.get_json()
    return response


def get_today(client, session_id=None, headers=None):
    path = "/api/admin/today"
    if session_id is not None:
        path += f"?session_id={session_id}"
    response = client.get(path, headers=headers or {})
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.get_json()["ok"] is True


def test_admin_login_required(client):
    assert client.get("/api/admin/today").status_code == 401
    assert client.post("/api/admin/login", json={"password": "wrong"}).status_code == 403


def test_open_session_and_student_checkin(app, client):
    admin = client
    student = app.test_client()
    admin_login(admin)
    payload = open_round(admin)
    session = payload["session"]
    assert session["is_open"] is True
    assert session["round_no"] == 1
    assert len(session["students"]) == 3
    code = session["code"]
    assert len(code) == 6 and code.isdigit()

    wrong = student.post("/api/student/verify-code", json={"code": "000000"})
    assert wrong.status_code == 403

    verify_student(student, code)
    roster = student.get("/api/student/roster").get_json()
    assert roster["session_id"] == session["id"]
    assert roster["class_name"] == "测试班"
    assert len(roster["students"]) == 3
    assert roster["is_open"] is True

    first = student.post(
        "/api/student/checkin",
        json={"student_id": 1, "device_id": "device-aaaa"},
    )
    assert first.status_code == 200
    assert first.get_json()["status"] == "present"

    duplicate = student.post(
        "/api/student/checkin",
        json={"student_id": 1, "device_id": "device-aaaa"},
    )
    assert duplicate.status_code == 409
    assert duplicate.get_json()["error"] == "already_checked_in"

    same_device = student.post(
        "/api/student/checkin",
        json={"student_id": 2, "device_id": "device-aaaa"},
    )
    assert same_device.status_code == 409
    assert same_device.get_json()["error"] == "device_used"

    second = student.post(
        "/api/student/checkin",
        json={"student_id": 2, "device_id": "device-bbbb"},
    )
    assert second.status_code == 200

    today = get_today(admin, session_id=session["id"])
    assert today["session"]["stats"]["total"] == 3
    assert today["session"]["stats"]["checked_in"] == 2
    assert today["session"]["stats"]["unsigned"] == 1


def test_multiple_rounds_per_day(app, client):
    admin = client
    student = app.test_client()
    admin_login(admin)

    first = open_round(admin)["session"]
    verify_student(student, first["code"])
    response = student.post(
        "/api/student/checkin",
        json={"student_id": 1, "device_id": "round-device-01"},
    )
    assert response.status_code == 200

    closed = admin.post(f"/api/admin/session/{first['id']}/close").get_json()
    assert closed["session"]["is_open"] is False

    second = open_round(admin)["session"]
    assert second["id"] != first["id"]
    assert second["round_no"] == 2
    assert second["is_open"] is True

    # The same student and even the same device can check in again in a new round.
    verify_student(student, second["code"])
    again = student.post(
        "/api/student/checkin",
        json={"student_id": 1, "device_id": "round-device-01"},
    )
    assert again.status_code == 200
    other = student.post(
        "/api/student/checkin",
        json={"student_id": 2, "device_id": "round-device-02"},
    )
    assert other.status_code == 200

    second_view = get_today(admin, session_id=second["id"])
    assert second_view["session"]["stats"]["checked_in"] == 2
    assert len(second_view["sessions_today"]) == 2

    first_view = get_today(admin, session_id=first["id"])
    assert first_view["session"]["stats"]["checked_in"] == 1
    assert first_view["sessions_today"][0]["round_no"] == 1

    history = admin.get("/api/admin/history/sessions").get_json()["sessions"]
    assert len(history) == 2
    assert history[0]["round_no"] == 2

    stats = admin.get("/api/admin/stats").get_json()
    assert stats["total_sessions"] == 2
    zhang = next(s for s in stats["students"] if s["name"] == "张三")
    assert zhang["present"] == 2


def test_new_round_resets_late_timer(app, client):
    admin = client
    student1 = app.test_client()
    admin_login(admin)

    first = open_round(admin)["session"]
    with app.app_context():
        conn = db.get_db()
        conn.execute(
            "UPDATE sessions SET opened_at = ? WHERE id = ?",
            (
                (now() - timedelta(minutes=30)).isoformat(timespec="seconds"),
                first["id"],
            ),
        )
        conn.commit()
    verify_student(student1, first["code"])
    late = student1.post(
        "/api/student/checkin",
        json={"student_id": 1, "device_id": "timer-round-1"},
    )
    assert late.status_code == 200
    assert late.get_json()["status"] == "late"

    admin.post(f"/api/admin/session/{first['id']}/close")
    second = open_round(admin)["session"]
    assert second["id"] != first["id"]

    # The new round starts its own timer, so a fresh check-in is on time.
    student2 = app.test_client()
    verify_student(student2, second["code"])
    present = student2.post(
        "/api/student/checkin",
        json={"student_id": 2, "device_id": "timer-round-2"},
    )
    assert present.status_code == 200
    assert present.get_json()["status"] == "present"


def test_late_checkin(app, client):
    admin = client
    student = app.test_client()
    admin_login(admin)
    session = open_round(admin)["session"]

    with app.app_context():
        conn = db.get_db()
        conn.execute(
            "UPDATE sessions SET opened_at = ? WHERE id = ?",
            (
                (now() - timedelta(minutes=30)).isoformat(timespec="seconds"),
                session["id"],
            ),
        )
        conn.commit()

    verify_student(student, session["code"])
    response = student.post(
        "/api/student/checkin",
        json={"student_id": 3, "device_id": "late-device-01"},
    )
    assert response.status_code == 200
    assert response.get_json()["status"] == "late"


def test_closed_session_rejects_checkin(app, client):
    admin = client
    student = app.test_client()
    admin_login(admin)
    session = open_round(admin)["session"]
    verify_student(student, session["code"])

    assert admin.post(f"/api/admin/session/{session['id']}/close").status_code == 200

    response = student.post(
        "/api/student/checkin",
        json={"student_id": 1, "device_id": "closed-device-01"},
    )
    assert response.status_code == 401
    assert response.get_json()["error"] == "session_closed"

    no_open = student.post(
        "/api/student/verify-code", json={"code": session["code"]}
    )
    assert no_open.status_code == 403
    assert no_open.get_json()["error"] == "not_open"

    # The teacher can still add a make-up record to the closed round.
    marked = admin.post(
        "/api/admin/attendance/1",
        json={"status": "leave", "session_id": session["id"]},
    )
    assert marked.status_code == 200


def test_admin_mark_leave_and_export(app, client):
    admin = client
    admin_login(admin)
    session = open_round(admin)["session"]
    response = admin.post(
        "/api/admin/attendance/1",
        json={
            "status": "leave",
            "note": "病假",
            "session_id": session["id"],
        },
    )
    assert response.status_code == 200

    today = get_today(admin, session_id=session["id"])
    assert today["session"]["stats"]["leave"] == 1

    export = admin.get(f"/api/admin/export.csv?session_id={session['id']}")
    assert export.status_code == 200
    text = export.data.decode("utf-8-sig")
    assert "请假" in text
    assert "病假" in text
    assert "未签" in text
    assert "第1轮" in text


def test_regenerate_code_invalidates_old_student_session(app, client):
    admin = client
    student = app.test_client()
    admin_login(admin)
    session = open_round(admin)["session"]
    verify_student(student, session["code"])
    assert student.get("/api/student/roster").status_code == 200

    regenerated = admin.post(
        f"/api/admin/session/{session['id']}/regenerate-code"
    )
    assert regenerated.status_code == 200
    new_code = regenerated.get_json()["session"]["code"]
    assert new_code != session["code"]

    assert student.get("/api/student/roster").status_code == 401
    verify_student(student, new_code)
    assert student.get("/api/student/roster").status_code == 200


def test_import_students(client):
    admin = client
    admin_login(admin)
    response = admin.post(
        "/api/admin/students/import",
        json={"text": "004,赵六\n005 孙七\n周八,006\n张三\n\n学号,姓名\n"},
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["added"] == 3
    assert payload["skipped"] == 1

    students = admin.get("/api/admin/students").get_json()["students"]
    names = {student["name"] for student in students}
    assert {"张三", "李四", "王五", "赵六", "孙七", "周八"} <= names
    zhou = next(student for student in students if student["name"] == "周八")
    assert zhou["student_no"] == "006"


def test_settings_and_password_change(client):
    admin = client
    admin_login(admin)

    response = admin.put(
        "/api/admin/settings",
        json={
            "class_name": "高一（2）班",
            "late_after_minutes": 15,
            "code_mode": "daily",
        },
    )
    assert response.status_code == 200
    settings = admin.get("/api/admin/settings").get_json()
    assert settings["class_name"] == "高一（2）班"
    assert settings["late_after_minutes"] == 15

    wrong = admin.put(
        "/api/admin/settings",
        json={"current_password": "bad", "new_password": "newpass1"},
    )
    assert wrong.status_code == 403

    changed = admin.put(
        "/api/admin/settings",
        json={"current_password": "testpass", "new_password": "newpass1"},
    )
    assert changed.status_code == 200
    admin.post("/api/admin/logout")
    assert admin.post("/api/admin/login", json={"password": "testpass"}).status_code == 403
    assert admin.post("/api/admin/login", json={"password": "newpass1"}).status_code == 200


def test_history_and_stats(app, client):
    admin = client
    student = app.test_client()
    admin_login(admin)
    session = open_round(admin)["session"]
    verify_student(student, session["code"])
    student.post(
        "/api/student/checkin",
        json={"student_id": 1, "device_id": "history-device-01"},
    )

    history = admin.get("/api/admin/history/sessions").get_json()["sessions"]
    assert len(history) == 1
    assert history[0]["id"] == session["id"]
    assert history[0]["date"] == today_str()

    detail = admin.get(f"/api/admin/session/{session['id']}").get_json()
    assert detail["session"]["id"] == session["id"]
    assert len(detail["session"]["students"]) == 3

    stats = admin.get("/api/admin/stats").get_json()
    assert stats["total_sessions"] == 1
    first = next(s for s in stats["students"] if s["name"] == "张三")
    assert first["present"] == 1
    assert first["attendance_rate"] == 100.0


def test_dynamic_code_and_expiry(app, client):
    admin = client
    admin_login(admin)
    with app.app_context():
        db.set_setting("code_mode", "dynamic")
        db.set_setting("dynamic_period_seconds", 60)

    session = open_round(admin)["session"]
    assert session["code_mode"] == "dynamic"
    assert len(session["code"]) == 6 and session["code"].isdigit()
    assert 0 < session["code_expires_in"] <= 60

    student = app.test_client()
    verify_student(student, session["code"])
    roster = student.get("/api/student/roster").get_json()
    assert roster["code_mode"] == "dynamic"
    assert roster["expires_in"] > 0

    response = student.post(
        "/api/student/checkin",
        json={"student_id": 1, "device_id": "dynamic-device-01"},
    )
    assert response.status_code == 200

    with app.app_context():
        session_row = db.get_session(session["id"])
        previous_code, _ = db.dynamic_code(session_row, -1)
    second = app.test_client()
    verify_student(second, previous_code)
    with second.session_transaction() as sess:
        sess["student_expires_at"] = "2000-01-01T00:00:00+08:00"
    expired = second.get("/api/student/roster")
    assert expired.status_code == 401
    assert expired.get_json()["error"] == "code_expired"


def test_dynamic_mode_regenerate_rejected(app, client):
    admin = client
    admin_login(admin)
    with app.app_context():
        db.set_setting("code_mode", "dynamic")
    session = open_round(admin)["session"]
    response = admin.post(f"/api/admin/session/{session['id']}/regenerate-code")
    assert response.status_code == 400
    assert response.get_json()["error"] == "dynamic_mode"


def test_network_flag(app, client):
    admin = client
    admin_ip = "203.0.113.10"
    admin_headers = {"X-Forwarded-For": admin_ip}
    admin_login(admin, headers=admin_headers)

    with app.app_context():
        db.set_setting("code_mode", "daily")
        db.set_setting("network_flag_enabled", "1")
        db.set_setting("network_allowed_cidrs", "")

    session = open_round(admin, headers=admin_headers)["session"]
    assert session["admin_ip"] == admin_ip
    code = session["code"]

    # Same /24 is treated as the same network (last octet may differ).
    same = app.test_client()
    same_headers = {"X-Forwarded-For": "203.0.113.20"}
    verify_student(same, code, headers=same_headers)
    response = same.post(
        "/api/student/checkin",
        json={"student_id": 1, "device_id": "net-same-1"},
        headers=same_headers,
    )
    assert response.status_code == 200
    assert response.get_json()["network_flagged"] is False

    outside = app.test_client()
    outside_headers = {"X-Forwarded-For": "198.51.100.20"}
    verify_student(outside, code, headers=outside_headers)
    response = outside.post(
        "/api/student/checkin",
        json={"student_id": 2, "device_id": "net-out-1"},
        headers=outside_headers,
    )
    assert response.status_code == 200
    assert response.get_json()["network_flagged"] is True

    today = get_today(admin, session_id=session["id"], headers=admin_headers)
    assert today["session"]["stats"]["network_flagged"] == 1
    by_name = {student["name"]: student for student in today["session"]["students"]}
    assert by_name["李四"]["network_flagged"] is True
    assert by_name["张三"]["network_flagged"] is False

    refreshed = admin.post(
        f"/api/admin/session/{session['id']}/refresh-ip",
        headers={"X-Forwarded-For": "198.51.100.20"},
    )
    assert refreshed.status_code == 200
    assert refreshed.get_json()["session"]["admin_ip"] == "198.51.100.20"

    with app.app_context():
        db.set_setting("network_allowed_cidrs", "198.51.100.0/24")
    third = app.test_client()
    third_headers = {"X-Forwarded-For": "198.51.100.30"}
    verify_student(third, code, headers=third_headers)
    response = third.post(
        "/api/student/checkin",
        json={"student_id": 3, "device_id": "net-cidr-1"},
        headers=third_headers,
    )
    assert response.status_code == 200
    assert response.get_json()["network_flagged"] is False


def test_dynamic_and_network_settings(client):
    admin = client
    admin_login(admin)
    response = admin.put(
        "/api/admin/settings",
        json={
            "code_mode": "dynamic",
            "dynamic_period_seconds": 30,
            "network_flag_enabled": True,
            "network_allowed_cidrs": "198.51.100.0/24\n203.0.113.0/24",
        },
    )
    assert response.status_code == 200
    settings = admin.get("/api/admin/settings").get_json()
    assert settings["code_mode"] == "dynamic"
    assert settings["dynamic_period_seconds"] == 30
    assert settings["network_flag_enabled"] is True
    assert "198.51.100.0/24" in settings["network_allowed_cidrs"]

    bad_network = admin.put(
        "/api/admin/settings", json={"network_allowed_cidrs": "not-a-cidr"}
    )
    assert bad_network.status_code == 400
    assert bad_network.get_json()["error"] == "invalid_network"

    bad_period = admin.put(
        "/api/admin/settings", json={"dynamic_period_seconds": 5}
    )
    assert bad_period.status_code == 400
    assert bad_period.get_json()["error"] == "invalid_dynamic_period"


def test_legacy_database_migrates(tmp_path):
    legacy_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(legacy_path)
    conn.executescript(
        """
        CREATE TABLE students (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            student_no TEXT,
            active INTEGER NOT NULL DEFAULT 1,
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE daily_sessions (
            date TEXT PRIMARY KEY,
            code TEXT NOT NULL,
            is_open INTEGER NOT NULL DEFAULT 0,
            opened_at TEXT,
            closed_at TEXT,
            late_after_minutes INTEGER NOT NULL DEFAULT 10,
            dynamic_secret TEXT,
            admin_ip TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            student_id INTEGER NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('present','late','leave','absent')),
            checked_at TEXT,
            source TEXT NOT NULL DEFAULT 'self',
            ip TEXT,
            user_agent TEXT,
            device_id TEXT,
            network_flagged INTEGER NOT NULL DEFAULT 0,
            note TEXT,
            UNIQUE (date, student_id)
        );
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """
    )
    conn.execute(
        "INSERT INTO students(id, name, student_no, active, sort_order, created_at) "
        "VALUES(1, '张三', '001', 1, 1, '2026-11-17T07:00:00+08:00')"
    )
    conn.execute(
        "INSERT INTO daily_sessions"
        "(date, code, is_open, opened_at, closed_at, late_after_minutes, "
        " dynamic_secret, admin_ip, created_at) "
        "VALUES('2026-11-17', '123456', 0, '2026-11-17T07:00:00+08:00', "
        "'2026-11-17T07:40:00+08:00', 10, 'secret', '203.0.113.10', "
        "'2026-11-17T06:59:00+08:00')"
    )
    conn.execute(
        "INSERT INTO attendance"
        "(date, student_id, status, checked_at, source, ip, user_agent, "
        " device_id, network_flagged, note) "
        "VALUES('2026-11-17', 1, 'present', '2026-11-17T07:05:00+08:00', "
        "'self', '203.0.113.20', 'ua', 'device-legacy-1', 1, '')"
    )
    conn.commit()
    conn.close()

    app = create_app(
        {"TESTING": True, "DATABASE": str(legacy_path), "SECRET_KEY": "test"}
    )
    with app.app_context():
        dbc = db.get_db()
        sessions = dbc.execute("SELECT * FROM sessions").fetchall()
        assert len(sessions) == 1
        assert sessions[0]["date"] == "2026-11-17"
        assert sessions[0]["code"] == "123456"
        assert sessions[0]["opened_at"] == "2026-11-17T07:00:00+08:00"

        attendance = dbc.execute("SELECT * FROM attendance").fetchall()
        assert len(attendance) == 1
        assert attendance[0]["session_id"] == sessions[0]["id"]
        assert attendance[0]["student_id"] == 1
        assert attendance[0]["network_flagged"] == 1
        assert db._table_exists(dbc, "daily_sessions_legacy")
        assert db._table_exists(dbc, "attendance_legacy")


def test_rate_limit(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "rate.db"),
            "SECRET_KEY": "test-secret",
            "RATE_LIMIT_ENABLED": True,
            "CODE_RATE_LIMIT": 10,
        }
    )
    with app.app_context():
        auth.set_admin_password("testpass")
    client = app.test_client()
    for _ in range(10):
        assert (
            client.post(
                "/api/student/verify-code", json={"code": "000000"}
            ).status_code
            == 403
        )
    response = client.post("/api/student/verify-code", json={"code": "000000"})
    assert response.status_code == 429
    assert response.get_json()["error"] == "rate_limited"
