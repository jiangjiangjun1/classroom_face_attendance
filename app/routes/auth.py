from datetime import timedelta

from flask import Blueprint, g, request, session

from ..extensions import db
from ..models import Teacher, utcnow
from ..responses import json_response
from ..security import (
    csrf_required,
    get_csrf_token,
    hash_password,
    login_required,
    verify_password,
)


bp = Blueprint("auth", __name__, url_prefix="/api/v1/auth")


def teacher_data(teacher: Teacher) -> dict:
    return {
        "id": teacher.id,
        "username": teacher.username,
        "must_change_password": teacher.must_change_password,
    }


@bp.get("/csrf")
def csrf():
    return json_response(data={"csrf_token": get_csrf_token()})


@bp.post("/login")
@csrf_required
def login():
    payload = request.get_json(silent=True) or {}
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))
    if not username or not password:
        return json_response(10001, "账号和密码不能为空", http_status=400)
    teacher = db.session.execute(
        db.select(Teacher).filter_by(username=username)
    ).scalar_one_or_none()
    now = utcnow()
    if teacher and teacher.locked_until and teacher.locked_until > now:
        return json_response(40002, "登录尝试过于频繁，请稍后再试", http_status=429)
    if not teacher or not teacher.is_active or not verify_password(teacher.password_hash, password):
        if teacher:
            teacher.failed_login_count += 1
            if teacher.failed_login_count >= 5:
                teacher.locked_until = now + timedelta(minutes=10)
                teacher.failed_login_count = 0
            db.session.commit()
        return json_response(10002, "账号或密码错误", http_status=401)
    teacher.failed_login_count = 0
    teacher.locked_until = None
    db.session.commit()
    csrf_token = session.get("csrf_token")
    session.clear()
    session["teacher_id"] = teacher.id
    if csrf_token:
        session["csrf_token"] = csrf_token
    else:
        get_csrf_token()
    return json_response(data=teacher_data(teacher))


@bp.post("/logout")
@login_required
@csrf_required
def logout():
    session.clear()
    return json_response()


@bp.get("/me")
@login_required
def me():
    return json_response(data=teacher_data(g.teacher))


@bp.post("/change-password")
@login_required
@csrf_required
def change_password():
    payload = request.get_json(silent=True) or {}
    current_password = str(payload.get("current_password", ""))
    new_password = str(payload.get("new_password", ""))
    if not verify_password(g.teacher.password_hash, current_password):
        return json_response(10002, "当前密码不正确", http_status=401)
    if len(new_password) < 12:
        return json_response(10001, "新密码至少需要 12 个字符", http_status=400)
    if new_password == current_password:
        return json_response(10001, "新密码不能与当前密码相同", http_status=400)
    g.teacher.password_hash = hash_password(new_password)
    g.teacher.must_change_password = False
    g.teacher.failed_login_count = 0
    g.teacher.locked_until = None
    db.session.commit()
    return json_response(data=teacher_data(g.teacher))
