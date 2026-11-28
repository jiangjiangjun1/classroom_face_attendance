from __future__ import annotations

from flask import current_app
from sqlalchemy import and_, or_

from ..extensions import db
from ..models import (
    AuditLog,
    ClassGroup,
    ClassStudent,
    ConsentRecord,
    FaceTemplate,
    WechatIdentity,
)
from .time import utc_isoformat


class StudentAdminNotFound(Exception):
    pass


class StudentAdminConflict(Exception):
    def __init__(self, code: int, message: str, http_status: int):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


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
            .filter(or_(*audit_resources))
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
