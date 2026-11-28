from __future__ import annotations

import os
import secrets
import uuid

from flask import Flask, g, request
from werkzeug.exceptions import HTTPException

from .config import Config
from .extensions import db
from .responses import json_response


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

    from .routes.auth import bp as auth_bp
    from .routes.attendance import bp as attendance_bp
    from .routes.classes import bp as classes_bp
    from .routes.faces import bp as faces_bp
    from .routes.roster import bp as roster_bp
    from .routes.student import bp as student_bp
    from .routes.tasks import bp as tasks_bp
    from .routes.tokens import bp as enrollment_tokens_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(attendance_bp)
    app.register_blueprint(classes_bp)
    app.register_blueprint(faces_bp)
    app.register_blueprint(roster_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(tasks_bp)
    app.register_blueprint(enrollment_tokens_bp)

    @app.before_request
    def attach_request_id():
        g.request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex

    @app.after_request
    def expose_request_id(response):
        if hasattr(g, "request_id"):
            response.headers["X-Request-ID"] = g.request_id
        return response

    @app.errorhandler(HTTPException)
    def handle_http_error(error: HTTPException):
        code = 10004 if error.code == 404 else 10001
        return json_response(
            code=code,
            message=error.description,
            http_status=error.code or 500,
        )

    @app.get("/api/v1/health")
    def health():
        return json_response(data={"status": "healthy"})

    if app.config.get("AUTO_CREATE_DB") and not app.config.get("TESTING"):
        with app.app_context():
            from . import models  # noqa: F401
            from .security import ensure_teacher

            db.create_all()
            if app.config.get("TEACHER_PASSWORD"):
                ensure_teacher(app)

    return app
