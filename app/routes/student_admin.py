from flask import Blueprint, g, request

from ..responses import json_response
from ..security import csrf_required, login_required
from ..services.student_admin import (
    StudentAdminConflict,
    StudentAdminNotFound,
    activate_template,
    deactivate_template,
    request_re_enrollment,
    student_detail,
    unbind_student,
)


bp = Blueprint("student_admin", __name__, url_prefix="/api/v1/classes")


def _json_payload():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return None, json_response(
            10001,
            "请求体必须为 JSON 对象",
            http_status=400,
        )
    return payload, None


def _reason_from(payload: dict) -> str | None:
    value = payload.get("reason")
    if not isinstance(value, str):
        return None
    reason = value.strip()
    if not reason or len(reason) > 120:
        return None
    return reason


def _template_id_from(payload: dict) -> int | None:
    value = payload.get("template_id")
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        template_id = value
    elif isinstance(value, str) and value.strip().isdigit():
        template_id = int(value.strip())
    else:
        return None
    return template_id if template_id > 0 else None


def _invalid_reason_response():
    return json_response(
        10001,
        "原因不能为空且不超过 120 字",
        http_status=400,
    )


def _invalid_template_response():
    return json_response(10001, "模板 ID 无效", http_status=400)


def _admin_error_response(
    error: StudentAdminNotFound | StudentAdminConflict,
):
    if isinstance(error, StudentAdminConflict):
        return json_response(
            error.code,
            error.message,
            http_status=error.http_status,
        )
    return json_response(
        10004,
        "学生不在当前教师班级中",
        http_status=404,
    )


@bp.get("/<int:class_id>/students/<int:student_id>")
@login_required
def get_student(class_id: int, student_id: int):
    try:
        data = student_detail(g.teacher.id, class_id, student_id)
    except StudentAdminNotFound:
        return json_response(
            10004, "学生不在当前教师班级中", http_status=404
        )
    return json_response(data=data)


@bp.post("/<int:class_id>/students/<int:student_id>/unbind")
@login_required
@csrf_required
def unbind_student_action(class_id: int, student_id: int):
    payload, error = _json_payload()
    if error:
        return error
    reason = _reason_from(payload)
    if reason is None:
        return _invalid_reason_response()
    try:
        data = unbind_student(
            g.teacher.id,
            class_id,
            student_id,
            reason,
        )
    except (StudentAdminNotFound, StudentAdminConflict) as exc:
        return _admin_error_response(exc)
    return json_response(data=data)


@bp.post("/<int:class_id>/students/<int:student_id>/templates/activate")
@login_required
@csrf_required
def activate_template_action(class_id: int, student_id: int):
    payload, error = _json_payload()
    if error:
        return error
    reason = _reason_from(payload)
    if reason is None:
        return _invalid_reason_response()
    template_id = _template_id_from(payload)
    if template_id is None:
        return _invalid_template_response()
    try:
        data = activate_template(
            g.teacher.id,
            class_id,
            student_id,
            template_id,
            reason,
        )
    except (StudentAdminNotFound, StudentAdminConflict) as exc:
        return _admin_error_response(exc)
    return json_response(data=data)


@bp.post("/<int:class_id>/students/<int:student_id>/templates/deactivate")
@login_required
@csrf_required
def deactivate_template_action(class_id: int, student_id: int):
    payload, error = _json_payload()
    if error:
        return error
    reason = _reason_from(payload)
    if reason is None:
        return _invalid_reason_response()
    template_id = _template_id_from(payload)
    if template_id is None:
        return _invalid_template_response()
    try:
        data = deactivate_template(
            g.teacher.id,
            class_id,
            student_id,
            template_id,
            reason,
        )
    except (StudentAdminNotFound, StudentAdminConflict) as exc:
        return _admin_error_response(exc)
    return json_response(data=data)


@bp.post("/<int:class_id>/students/<int:student_id>/re-enrollment")
@login_required
@csrf_required
def request_re_enrollment_action(class_id: int, student_id: int):
    payload, error = _json_payload()
    if error:
        return error
    reason = _reason_from(payload)
    if reason is None:
        return _invalid_reason_response()
    try:
        raw_token = request_re_enrollment(
            g.teacher.id,
            class_id,
            student_id,
            reason,
        )
    except (StudentAdminNotFound, StudentAdminConflict) as exc:
        return _admin_error_response(exc)
    response, status = json_response(
        data={
            "student_id": student_id,
            "enrollment_token": raw_token,
        }
    )
    response.headers["Cache-Control"] = "no-store"
    return response, status
