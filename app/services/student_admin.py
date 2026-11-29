from __future__ import annotations

from contextlib import contextmanager

from flask import current_app, g
from sqlalchemy import and_, delete, or_

from ..audit import write_audit
from ..extensions import db
from ..models import (
    AuditLog,
    ClassGroup,
    ClassStudent,
    ConsentRecord,
    EnrollmentToken,
    FaceTemplate,
    WechatIdentity,
)
from .time import utc_isoformat
from .tokens import issue_enrollment_token


MAX_ACTIVE_TEMPLATES_PER_MODEL_VERSION = 3


class StudentAdminNotFound(Exception):
    pass


class StudentAdminConflict(Exception):
    def __init__(self, code: int, message: str, http_status: int):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def _begin_immediate() -> None:
    db.session.rollback()
    if db.engine.dialect.name == "sqlite":
        db.session.execute(db.text("BEGIN IMMEDIATE"))
    else:
        db.session.begin()


@contextmanager
def _immediate_transaction():
    _begin_immediate()
    try:
        yield
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise


def _owned_student(
    teacher_id: int, class_id: int, student_id: int
) -> ClassStudent:
    link = db.session.execute(
        db.select(ClassStudent)
        .join(ClassGroup, ClassStudent.class_id == ClassGroup.id)
        .filter(
            ClassStudent.class_id == class_id,
            ClassStudent.student_id == student_id,
            ClassStudent.is_active.is_(True),
            ClassGroup.teacher_id == teacher_id,
            ClassGroup.is_active.is_(True),
        )
    ).scalar_one_or_none()
    if link is None:
        raise StudentAdminNotFound()
    return link


def _normalized_reason(reason: object) -> str:
    normalized = reason.strip() if isinstance(reason, str) else ""
    if not normalized or len(normalized) > 120:
        raise StudentAdminConflict(
            10001,
            "原因不能为空且不超过 120 字",
            400,
        )
    return normalized


def _owned_template(student_id: int, template_id: int) -> FaceTemplate:
    template = db.session.execute(
        db.select(FaceTemplate).filter_by(
            id=template_id,
            student_id=student_id,
        )
    ).scalar_one_or_none()
    if template is None:
        raise StudentAdminConflict(
            10004,
            "模板不存在或不可操作",
            404,
        )
    return template


def _deactivate_active_templates(student_id: int) -> None:
    templates = db.session.execute(
        db.select(FaceTemplate).filter_by(
            student_id=student_id,
            status="active",
        )
    ).scalars()
    for template in templates:
        template.status = "inactive"


def _template_audit_detail(
    student_id: int,
    class_id: int,
    reason: str,
    model_version: str,
) -> dict:
    return {
        "student_id": student_id,
        "class_id": class_id,
        "reason": reason,
        "model_version": model_version,
    }


def unbind_student(
    teacher_id: int,
    class_id: int,
    student_id: int,
    reason: str,
) -> dict:
    normalized_reason = _normalized_reason(reason)
    with _immediate_transaction():
        _owned_student(teacher_id, class_id, student_id)
        db.session.execute(
            delete(WechatIdentity).where(
                WechatIdentity.student_id == student_id
            )
        )
        db.session.execute(
            delete(EnrollmentToken).where(
                EnrollmentToken.student_id == student_id,
                EnrollmentToken.used_at.is_(None),
            )
        )
        _deactivate_active_templates(student_id)
        write_audit(
            "student.binding_removed",
            str(teacher_id),
            "student",
            str(student_id),
            "success",
            getattr(g, "request_id", None),
            {
                "reason": normalized_reason,
                "class_id": class_id,
            },
            actor_type="teacher",
        )
    return {"student_id": student_id, "bound": False}


def activate_template(
    teacher_id: int,
    class_id: int,
    student_id: int,
    template_id: int,
    reason: str,
) -> dict:
    normalized_reason = _normalized_reason(reason)
    with _immediate_transaction():
        _owned_student(teacher_id, class_id, student_id)
        template = _owned_template(student_id, template_id)
        notice_version = str(current_app.config["CONSENT_NOTICE_VERSION"])
        current_consent = db.session.execute(
            db.select(ConsentRecord.id)
            .filter_by(
                student_id=student_id,
                notice_version=notice_version,
                revoked_at=None,
            )
            .limit(1)
        ).scalar_one_or_none()
        if current_consent is None:
            raise StudentAdminConflict(
                30006,
                "学生未同意人脸处理",
                409,
            )
        current_model = str(current_app.config["FACE_MODEL_VERSION"])
        if template.model_version != current_model:
            raise StudentAdminConflict(
                30004,
                "模板模型版本不兼容",
                409,
            )
        if template.status != "active":
            active_ids = db.session.execute(
                db.select(FaceTemplate.id).filter_by(
                    student_id=student_id,
                    model_version=current_model,
                    status="active",
                )
            ).scalars().all()
            if len(active_ids) >= MAX_ACTIVE_TEMPLATES_PER_MODEL_VERSION:
                raise StudentAdminConflict(
                    30004,
                    "当前模型版本最多启用 3 个模板",
                    409,
                )
            template.status = "active"
        write_audit(
            "faces.template_activated",
            str(teacher_id),
            "face_template",
            str(template.id),
            "success",
            getattr(g, "request_id", None),
            _template_audit_detail(
                student_id,
                class_id,
                normalized_reason,
                template.model_version,
            ),
            actor_type="teacher",
        )
    return {"template_id": template_id, "status": "active"}


def deactivate_template(
    teacher_id: int,
    class_id: int,
    student_id: int,
    template_id: int,
    reason: str,
) -> dict:
    normalized_reason = _normalized_reason(reason)
    with _immediate_transaction():
        _owned_student(teacher_id, class_id, student_id)
        template = _owned_template(student_id, template_id)
        template.status = "inactive"
        write_audit(
            "faces.template_deactivated",
            str(teacher_id),
            "face_template",
            str(template.id),
            "success",
            getattr(g, "request_id", None),
            _template_audit_detail(
                student_id,
                class_id,
                normalized_reason,
                template.model_version,
            ),
            actor_type="teacher",
        )
    return {"template_id": template_id, "status": "inactive"}


def request_re_enrollment(
    teacher_id: int,
    class_id: int,
    student_id: int,
    reason: str,
) -> str:
    normalized_reason = _normalized_reason(reason)
    with _immediate_transaction():
        _owned_student(teacher_id, class_id, student_id)
        _deactivate_active_templates(student_id)
        db.session.execute(
            delete(EnrollmentToken).where(
                EnrollmentToken.student_id == student_id,
                EnrollmentToken.used_at.is_(None),
            )
        )
        raw_token = issue_enrollment_token(
            str(student_id),
            commit=False,
        )
        write_audit(
            "student.re_enrollment_requested",
            str(teacher_id),
            "student",
            str(student_id),
            "success",
            getattr(g, "request_id", None),
            {
                "reason": normalized_reason,
                "class_id": class_id,
            },
            actor_type="teacher",
        )
    return raw_token


def student_detail(
    teacher_id: int, class_id: int, student_id: int
) -> dict:
    link = _owned_student(teacher_id, class_id, student_id)
    student = link.student
    notice_version = str(current_app.config["CONSENT_NOTICE_VERSION"])
    identity = db.session.execute(
        db.select(WechatIdentity).filter_by(student_id=student.id)
    ).scalar_one_or_none()
    consent = (
        db.session.execute(
            db.select(ConsentRecord)
            .filter_by(
                student_id=student.id,
                notice_version=notice_version,
                revoked_at=None,
            )
            .order_by(ConsentRecord.granted_at.desc())
        )
        .scalars()
        .first()
    )
    templates = (
        db.session.execute(
            db.select(FaceTemplate)
            .filter_by(student_id=student.id)
            .order_by(FaceTemplate.id.desc())
        )
        .scalars()
        .all()
    )
    audit_resources = [
        and_(
            AuditLog.resource_type == "student",
            AuditLog.resource_id == str(student.id),
        )
    ]
    if templates:
        audit_resources.append(
            and_(
                AuditLog.resource_type == "face_template",
                AuditLog.resource_id.in_(
                    [str(template.id) for template in templates]
                ),
            )
        )
    audits = (
        db.session.execute(
            db.select(AuditLog)
            .filter(
                or_(*audit_resources),
                or_(
                    and_(
                        AuditLog.actor_type == "student",
                        AuditLog.actor_id == str(student.id),
                    ),
                    and_(
                        AuditLog.actor_type == "teacher",
                        AuditLog.actor_id == str(teacher_id),
                    ),
                ),
            )
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(50)
        )
        .scalars()
        .all()
    )
    classes = (
        db.session.execute(
            db.select(ClassGroup)
            .join(ClassStudent, ClassStudent.class_id == ClassGroup.id)
            .filter(
                ClassStudent.student_id == student.id,
                ClassStudent.is_active.is_(True),
                ClassGroup.teacher_id == teacher_id,
                ClassGroup.is_active.is_(True),
            )
            .order_by(ClassGroup.name)
        )
        .scalars()
        .all()
    )
    return {
        "student_id": student.id,
        "student_no": student.student_no,
        "name": student.name,
        "classes": [
            {"id": item.id, "class_code": item.class_code, "name": item.name}
            for item in classes
        ],
        "binding": {"bound": identity is not None},
        "consent": {
            "granted": consent is not None,
            "notice_version": consent.notice_version if consent else None,
        },
        "templates": [
            {
                "id": item.id,
                "status": item.status,
                "model_version": item.model_version,
                "sample_no": item.sample_no,
                "created_at": utc_isoformat(item.created_at),
            }
            for item in templates
        ],
        "timeline": [
            {
                "event_type": item.event_type,
                "result": item.result,
                "created_at": utc_isoformat(item.created_at),
            }
            for item in audits
        ],
    }
