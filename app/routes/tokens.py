from __future__ import annotations

from datetime import timedelta

from flask import Blueprint, current_app, g, request

from ..audit import write_audit
from ..extensions import db
from ..models import ClassGroup, ClassStudent, Student, utcnow
from ..responses import json_response
from ..security import csrf_required, login_required
from ..services.time import utc_isoformat
from ..services.tokens import issue_enrollment_token


bp = Blueprint("enrollment_tokens", __name__, url_prefix="/api/v1/enrollment-tokens")


@bp.post("")
@login_required
@csrf_required
def create_enrollment_token():
    payload = request.get_json(silent=True) or {}
    raw_student_id = payload.get("student_id")
    student = None
    if raw_student_id not in (None, ""):
        try:
            student = db.session.get(Student, int(raw_student_id))
        except (TypeError, ValueError):
            student = None
    if not student and payload.get("student_no"):
        student = db.session.execute(
            db.select(Student).filter_by(student_no=str(payload["student_no"]))
        ).scalar_one_or_none()
    if not student:
        return json_response(10004, "学生不存在", http_status=404)

    membership = db.session.execute(
        db.select(ClassStudent)
        .join(ClassGroup, ClassStudent.class_id == ClassGroup.id)
        .filter(
            ClassStudent.student_id == student.id,
            ClassStudent.is_active.is_(True),
            ClassGroup.teacher_id == g.teacher.id,
            ClassGroup.is_active.is_(True),
        )
    ).scalars().first()
    if not membership:
        return json_response(10004, "学生不在当前教师班级中", http_status=404)

    raw_token = issue_enrollment_token(str(student.id), commit=False)
    write_audit(
        "enrollment.token_issued",
        str(g.teacher.id),
        "student",
        str(student.id),
        "success",
        getattr(g, "request_id", None),
        {"expires_seconds": int(
            current_app.config.get("ENROLLMENT_TOKEN_TTL_SECONDS", 600)
        )},
        actor_type="teacher",
    )
    db.session.commit()
    ttl = int(current_app.config.get("ENROLLMENT_TOKEN_TTL_SECONDS", 600))
    response = json_response(
        data={
            "student_id": student.id,
            "token": raw_token,
            "expires_at": utc_isoformat(utcnow() + timedelta(seconds=ttl)),
        }
    )
    response[0].headers["Cache-Control"] = "no-store"
    return response
