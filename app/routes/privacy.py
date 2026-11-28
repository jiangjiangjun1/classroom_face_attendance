from __future__ import annotations

from flask import Blueprint, request, session
from sqlalchemy import text

from ..audit import redact_sensitive
from ..extensions import db
from ..models import (
    ClassGroup,
    ClassStudent,
    ConsentRecord,
    EnrollmentToken,
    FaceTemplate,
    PrivacyRequest,
    Student,
    Teacher,
    WechatIdentity,
    utcnow,
)
from ..responses import json_response
from ..services.privacy import revoke_consent_and_delete
from ..services.time import utc_isoformat


bp = Blueprint("privacy", __name__, url_prefix="/api/v1/privacy")


def _active_student() -> Student | None:
    student_id = session.get("student_id")
    openid = session.get("student_openid")
    if not student_id or not openid:
        return None
    identity = db.session.execute(
        db.select(WechatIdentity).filter_by(
            student_id=student_id,
            openid=openid,
        )
    ).scalar_one_or_none()
    if identity is None:
        return None
    student = db.session.get(Student, student_id)
    if student is None or student.status != "active":
        return None
    return student


def _privacy_student() -> Student | None:
    active = _active_student()
    if active is not None:
        return active
    scoped_id = session.get("privacy_student_id")
    if not scoped_id:
        return None
    student = db.session.get(Student, scoped_id)
    if student is None or student.status != "removed":
        return None
    return student


def _teacher() -> Teacher | None:
    teacher_id = session.get("teacher_id")
    if not teacher_id:
        return None
    teacher = db.session.get(Teacher, teacher_id)
    if teacher is None or not teacher.is_active:
        return None
    return teacher


def _teacher_can_view_student(teacher_id: int, student_id: int) -> bool:
    return (
        db.session.execute(
            db.select(ClassStudent.id)
            .join(ClassGroup, ClassStudent.class_id == ClassGroup.id)
            .filter(
                ClassStudent.student_id == student_id,
                ClassGroup.teacher_id == teacher_id,
            )
            .limit(1)
        ).scalar_one_or_none()
        is not None
    )


def _privacy_request_data(item: PrivacyRequest) -> dict:
    return {
        "id": item.id,
        "student_id": item.student_id,
        "request_type": item.request_type,
        "status": item.status,
        "templates_deleted": item.templates_deleted,
        "consent_revoked": item.consent_revoked,
        "identities_deleted": item.identities_deleted,
        "enrollment_tokens_deleted": item.enrollment_tokens_deleted,
        "requested_at": utc_isoformat(item.requested_at),
        "completed_at": utc_isoformat(item.completed_at),
    }


def _has_deletable_privacy_data(student_id: int) -> bool:
    checks = (
        db.select(ConsentRecord.id)
        .filter_by(student_id=student_id, revoked_at=None)
        .limit(1),
        db.select(FaceTemplate.id)
        .filter_by(student_id=student_id)
        .limit(1),
        db.select(WechatIdentity.id)
        .filter_by(student_id=student_id)
        .limit(1),
        db.select(EnrollmentToken.id)
        .filter_by(student_id=student_id)
        .limit(1),
    )
    return any(
        db.session.execute(statement).scalar_one_or_none() is not None
        for statement in checks
    )


def _begin_deletion_transaction() -> None:
    db.session.rollback()
    if db.session.get_bind().dialect.name == "sqlite":
        db.session.execute(text("BEGIN IMMEDIATE"))
    else:
        db.session.begin()


@bp.post("/requests")
def create_privacy_request():
    student = _privacy_student()
    if student is None:
        return json_response(10002, "学生身份未绑定", http_status=401)
    student_id = student.id
    _begin_deletion_transaction()
    student = db.session.get(Student, student_id)
    if student is None:
        return json_response(10004, "学生不存在", http_status=404)

    if _has_deletable_privacy_data(student.id):
        latest = db.session.execute(
            db.select(PrivacyRequest)
            .filter_by(student_id=student.id, request_type="deletion")
            .order_by(PrivacyRequest.id.desc())
        ).scalars().first()
        if latest is None or latest.status == "completed":
            payload = request.get_json(silent=True) or {}
            reason = redact_sensitive(str(payload.get("reason", "")).strip())
            latest = PrivacyRequest(
                student_id=student.id,
                request_type="deletion",
                status="pending",
                reason=str(reason)[:500] if reason else None,
            )
            db.session.add(latest)
            db.session.commit()

        template_count = db.session.execute(
            db.select(db.func.count(FaceTemplate.id)).filter_by(
                student_id=student.id
            )
        ).scalar_one()
        consent_count = db.session.execute(
            db.select(db.func.count(ConsentRecord.id)).filter_by(
                student_id=student.id,
                revoked_at=None,
            )
        ).scalar_one()
        identity_count = db.session.execute(
            db.select(db.func.count(WechatIdentity.id)).filter_by(
                student_id=student.id
            )
        ).scalar_one()
        token_count = db.session.execute(
            db.select(db.func.count(EnrollmentToken.id)).filter_by(
                student_id=student.id
            )
        ).scalar_one()

        revoke_consent_and_delete(student.id, commit=False)
        session["privacy_student_id"] = student.id
        latest = db.session.get(PrivacyRequest, latest.id)
        latest.status = "completed"
        latest.completed_at = utcnow()
        latest.templates_deleted = int(template_count)
        latest.consent_revoked = int(consent_count)
        latest.identities_deleted = int(identity_count)
        latest.enrollment_tokens_deleted = int(token_count)
        db.session.commit()
    else:
        latest = db.session.execute(
            db.select(PrivacyRequest)
            .filter_by(student_id=student.id, request_type="deletion")
            .order_by(PrivacyRequest.id.desc())
        ).scalars().first()
        if latest is None:
            latest = PrivacyRequest(
                student_id=student.id,
                request_type="deletion",
                status="completed",
                requested_at=utcnow(),
                completed_at=utcnow(),
            )
            db.session.add(latest)
            db.session.commit()
        elif latest.status != "completed":
            latest.status = "completed"
            latest.completed_at = utcnow()
        db.session.commit()
        session["privacy_student_id"] = student.id

    return json_response(data=_privacy_request_data(latest))


@bp.get("/requests")
def list_privacy_requests():
    student = _privacy_student()
    if student is not None:
        requests = db.session.execute(
            db.select(PrivacyRequest)
            .filter_by(student_id=student.id)
            .order_by(PrivacyRequest.requested_at.desc(), PrivacyRequest.id.desc())
        ).scalars().all()
        return json_response(data=[_privacy_request_data(item) for item in requests])

    teacher = _teacher()
    if teacher is None:
        return json_response(10002, "未登录或会话失效", http_status=401)
    if teacher.must_change_password:
        return json_response(10003, "请先修改初始密码", http_status=403)
    requests = db.session.execute(
        db.select(PrivacyRequest)
        .join(Student, PrivacyRequest.student_id == Student.id)
        .join(ClassStudent, ClassStudent.student_id == Student.id)
        .join(ClassGroup, ClassStudent.class_id == ClassGroup.id)
        .filter(ClassGroup.teacher_id == teacher.id)
        .distinct()
        .order_by(PrivacyRequest.requested_at.desc(), PrivacyRequest.id.desc())
    ).scalars().all()
    return json_response(data=[_privacy_request_data(item) for item in requests])


@bp.get("/requests/<int:request_id>")
def get_privacy_request(request_id: int):
    item = db.session.get(PrivacyRequest, request_id)
    if item is None:
        return json_response(10004, "隐私请求不存在", http_status=404)

    student = _privacy_student()
    if student is not None:
        if student.id != item.student_id:
            return json_response(10004, "隐私请求不存在", http_status=404)
        return json_response(data=_privacy_request_data(item))

    teacher = _teacher()
    if teacher is None:
        return json_response(10002, "未登录或会话失效", http_status=401)
    if teacher.must_change_password:
        return json_response(10003, "请先修改初始密码", http_status=403)
    if not _teacher_can_view_student(teacher.id, item.student_id):
        return json_response(10004, "隐私请求不存在", http_status=404)
    return json_response(data=_privacy_request_data(item))
