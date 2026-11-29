from __future__ import annotations

import os
import logging
import re
import secrets
import time
import uuid

from flask import Flask, g, request
from werkzeug.exceptions import HTTPException

from .config import Config
from .extensions import db
from .responses import json_response


_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def create_app(config: dict | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(Config)
    if config:
        app.config.update(config)

    if not app.config.get("SECRET_KEY"):
        if app.config.get("TESTING"):
            app.config["SECRET_KEY"] = secrets.token_hex(32)
        else:
            raise RuntimeError(
                "SECRET_KEY must be set outside testing environments"
            )

    os.makedirs(app.instance_path, exist_ok=True)
    db.init_app(app)
    log_level = getattr(
        logging,
        str(app.config.get("LOG_LEVEL", "INFO")).upper(),
        logging.INFO,
    )
    app.logger.setLevel(log_level)
    app.logger.propagate = True

    from .routes.auth import bp as auth_bp
    from .routes.attendance import bp as attendance_bp
    from .routes.audit import bp as audit_bp
    from .routes.classes import bp as classes_bp
    from .routes.faces import bp as faces_bp
    from .routes.privacy import bp as privacy_bp
    from .routes.roster import bp as roster_bp
    from .routes.student import bp as student_bp
    from .routes.student_admin import bp as student_admin_bp
    from .routes.tasks import bp as tasks_bp
    from .routes.tokens import bp as enrollment_tokens_bp
    from .web import bp as web_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(attendance_bp)
    app.register_blueprint(audit_bp)
    app.register_blueprint(classes_bp)
    app.register_blueprint(faces_bp)
    app.register_blueprint(privacy_bp)
    app.register_blueprint(roster_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(student_admin_bp)
    app.register_blueprint(tasks_bp)
    app.register_blueprint(enrollment_tokens_bp)
    app.register_blueprint(web_bp)

    @app.before_request
    def attach_request_id():
        supplied = request.headers.get("X-Request-ID", "").strip()
        g.request_id = (
            supplied
            if _SAFE_REQUEST_ID.fullmatch(supplied)
            else uuid.uuid4().hex
        )
        g.request_started = time.monotonic()

    @app.after_request
    def expose_request_id_and_log(response):
        if hasattr(g, "request_id"):
            response.headers["X-Request-ID"] = g.request_id
            duration_ms = (
                time.monotonic() - getattr(g, "request_started", time.monotonic())
            ) * 1000
            app.logger.info(
                "request completed %s %s status=%s "
                "duration_ms=%.2f request_id=%s",
                request.method,
                request.path,
                response.status_code,
                duration_ms,
                g.request_id,
            )
        return response

    @app.errorhandler(HTTPException)
    def handle_http_error(error: HTTPException):
        if error.code == 413 and request.path in {
            "/api/v1/checkin",
            "/api/v1/faces/enroll",
        }:
            code = 40001
            message = "图片不能超过 5 MB"
        else:
            code = 10004 if error.code == 404 else 10001
            message = error.description
        return json_response(
            code=code,
            message=message,
            http_status=error.code or 500,
        )

    @app.get("/api/v1/health")
    def health():
        from .services.health import health_snapshot

        snapshot = health_snapshot(app.config)
        if snapshot["status"] == "unavailable":
            return json_response(
                50001,
                "数据库或迁移暂不可用",
                data=snapshot,
                http_status=503,
            )
        return json_response(data=snapshot)

    @app.errorhandler(Exception)
    def handle_unexpected_error(error: Exception):
        app.logger.error(
            "request failed method=%s path=%s request_id=%s error_type=%s",
            request.method,
            request.path,
            getattr(g, "request_id", None),
            type(error).__name__,
        )
        return json_response(50002, "服务器内部错误", http_status=500)

    if app.config.get("AUTO_CREATE_DB") and not app.config.get("TESTING"):
        with app.app_context():
            from . import models  # noqa: F401
            from .security import ensure_teacher

            db.create_all()
            if app.config.get("TEACHER_PASSWORD"):
                ensure_teacher(app)

    return app
