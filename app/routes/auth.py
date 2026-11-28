from flask import Blueprint, g, request, session

from ..extensions import db
from ..models import Teacher
from ..responses import json_response
from ..security import login_required, verify_password


bp = Blueprint("auth", __name__, url_prefix="/api/v1/auth")


def teacher_data(teacher: Teacher) -> dict:
    return {
        "id": teacher.id,
        "username": teacher.username,
        "must_change_password": teacher.must_change_password,
    }


@bp.post("/login")
def login():
    payload = request.get_json(silent=True) or {}
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))
    if not username or not password:
        return json_response(10001, "账号和密码不能为空", http_status=400)
    teacher = db.session.execute(
        db.select(Teacher).filter_by(username=username)
    ).scalar_one_or_none()
    if not teacher or not teacher.is_active or not verify_password(
        teacher.password_hash, password
    ):
        return json_response(10002, "账号或密码错误", http_status=401)
    session.clear()
    session["teacher_id"] = teacher.id
    return json_response(data=teacher_data(teacher))


@bp.post("/logout")
@login_required
def logout():
    session.clear()
    return json_response()


@bp.get("/me")
@login_required
def me():
    return json_response(data=teacher_data(g.teacher))
