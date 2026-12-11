from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

import click
from flask import Flask, jsonify, request

BASE_DIR = Path(__file__).resolve().parent.parent


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(
        __name__,
        static_folder=str(BASE_DIR / "static"),
        static_url_path="",
    )
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-change-me"),
        DATABASE=os.environ.get("CHECKIN_DB", str(BASE_DIR / "data" / "checkin.db")),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=False,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
        RATE_LIMIT_ENABLED=True,
        CODE_RATE_LIMIT=100,
        CODE_RATE_WINDOW=600,
        LOGIN_RATE_LIMIT=20,
        LOGIN_RATE_WINDOW=600,
    )
    if test_config:
        app.config.update(test_config)

    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)

    from . import auth, db

    db.init_app(app)
    auth.init_app(app)

    from .api_admin import bp as admin_bp
    from .api_student import bp as student_bp

    app.register_blueprint(student_bp)
    app.register_blueprint(admin_bp)

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.get("/admin")
    def admin_page():
        return app.send_static_file("admin.html")

    @app.get("/api/health")
    def health():
        try:
            db.get_db().execute("SELECT 1").fetchone()
        except Exception:
            return jsonify(ok=False), 503
        from .util import now_iso

        return jsonify(ok=True, time=now_iso())

    @app.after_request
    def add_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if response.mimetype == "application/json":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(404)
    def not_found(_err):
        if request.path.startswith("/api/"):
            return jsonify(error="not_found"), 404
        return "Not Found", 404

    @app.cli.command("init-db")
    def init_db_command():
        db.init_db()
        click.echo("Database initialized.")

    @app.cli.command("set-password")
    @click.option("--password", default=None, help="Admin password (or set ADMIN_PASSWORD).")
    def set_password_command(password: str | None):
        password = password or os.environ.get("ADMIN_PASSWORD")
        if not password:
            password = click.prompt(
                "New admin password", hide_input=True, confirmation_prompt=True
            )
        if len(password) < 6:
            raise click.ClickException("Password must be at least 6 characters.")
        auth.set_admin_password(password)
        click.echo("Admin password set.")

    return app
