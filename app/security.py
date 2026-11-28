from __future__ import annotations

import hmac
import secrets
from functools import wraps

from flask import g, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db
from .models import Teacher
from .responses import json_response


def hash_password(password: str) -> str:
    return generate_password_hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    return check_password_hash(password_hash, password)


def get_csrf_token() -> str:
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def csrf_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        expected = session.get("csrf_token")
        supplied = request.headers.get("X-CSRF-Token", "")
        if not expected or not supplied or not hmac.compare_digest(expected, supplied):
            return json_response(10003, "CSRF 校验失败", http_status=403)
        return view(*args, **kwargs)

    return wrapped


def ensure_teacher(app) -> None:
    username = app.config.get("TEACHER_USERNAME")
    password = app.config.get("TEACHER_PASSWORD")
    if not username:
        return
    teacher = db.session.execute(
        db.select(Teacher).filter_by(username=username)
    ).scalar_one_or_none()
    if teacher:
        return
    if not password:
        raise RuntimeError(
            "TEACHER_PASSWORD is required when creating the initial teacher"
        )
    db.session.add(
        Teacher(
            username=username,
            password_hash=hash_password(password),
            must_change_password=bool(
                app.config.get("TEACHER_MUST_CHANGE_PASSWORD", True)
            ),
        )
    )
    db.session.commit()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        teacher_id = session.get("teacher_id")
        if not teacher_id:
            return json_response(10002, "未登录或登录失效", http_status=401)
        teacher = db.session.get(Teacher, teacher_id)
        if not teacher or not teacher.is_active:
            session.clear()
            return json_response(10002, "未登录或登录失效", http_status=401)
        g.teacher = teacher
        allowed_when_password_change = {
            "auth.me",
            "auth.change_password",
            "auth.logout",
        }
        if (
            teacher.must_change_password
            and request.endpoint not in allowed_when_password_change
        ):
            return json_response(
                10003, "请先修改初始密码", http_status=403
            )
        return view(*args, **kwargs)

    return wrapped
