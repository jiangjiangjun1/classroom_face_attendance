from __future__ import annotations

from sqlalchemy import delete

from ..audit import write_audit
from ..extensions import db
from ..models import (
    ClassStudent,
    ConsentRecord,
    EnrollmentToken,
    FaceTemplate,
    Student,
    WechatIdentity,
    utcnow,
)


def _student(student_id: int) -> Student:
    student = db.session.get(Student, student_id)
    if student is None:
        raise ValueError("student does not exist")
    return student


def revoke_active_consent(student_id: int) -> dict[str, int | str]:
    """Withdraw consent immediately and disable every reusable template."""
    student = _student(student_id)
    now = utcnow()
    consents = db.session.execute(
        db.select(ConsentRecord).filter_by(
            student_id=student.id,
            revoked_at=None,
        )
    ).scalars().all()
    for consent in consents:
        consent.revoked_at = now

    templates = db.session.execute(
        db.select(FaceTemplate).filter_by(student_id=student.id)
    ).scalars().all()
    revoked_templates = 0
    for template in templates:
        if template.status != "deleted":
            template.status = "revoked"
            revoked_templates += 1

    write_audit(
        "privacy.consent_revoked",
        str(student.id),
        "student",
        str(student.id),
        "success",
        None,
        {
            "consent_revoked": len(consents),
            "templates_revoked": revoked_templates,
        },
        actor_type="student",
    )
    db.session.commit()
    return {
        "consent_revoked": len(consents),
        "templates_revoked": revoked_templates,
        "revoked_at": now,
    }


def revoke_consent_and_delete(student_id: int, *, commit: bool = True) -> None:
    """Delete online biometric identifiers while anonymizing retained history."""
    student = _student(student_id)
    now = utcnow()

    consents = db.session.execute(
        db.select(ConsentRecord).filter_by(
            student_id=student.id,
            revoked_at=None,
        )
    ).scalars().all()
    for consent in consents:
        consent.revoked_at = now

    template_count = db.session.execute(
        db.select(db.func.count(FaceTemplate.id)).filter_by(
            student_id=student.id
        )
    ).scalar_one()
    db.session.execute(
        delete(FaceTemplate).where(FaceTemplate.student_id == student.id)
    )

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
    db.session.execute(
        delete(WechatIdentity).where(WechatIdentity.student_id == student.id)
    )
    db.session.execute(
        delete(EnrollmentToken).where(EnrollmentToken.student_id == student.id)
    )

    student.status = "removed"
    student.student_no = f"deleted-{student.id}"
    student.name = "已删除学生"
    memberships = db.session.execute(
        db.select(ClassStudent).filter_by(student_id=student.id)
    ).scalars().all()
    for membership in memberships:
        membership.is_active = False
        if membership.inactive_at is None:
            membership.inactive_at = now

    write_audit(
        "privacy.consent_revoked",
        str(student.id),
        "student",
        str(student.id),
        "success",
        None,
        {"consent_revoked": len(consents)},
        actor_type="student",
    )
    write_audit(
        "privacy.templates_deleted",
        str(student.id),
        "student",
        str(student.id),
        "success",
        None,
        {"templates_deleted": int(template_count)},
        actor_type="student",
    )
    write_audit(
        "privacy.identity_deleted",
        str(student.id),
        "student",
        str(student.id),
        "success",
        None,
        {
            "identities_deleted": int(identity_count),
            "enrollment_tokens_deleted": int(token_count),
            "memberships_deactivated": len(memberships),
        },
        actor_type="student",
    )
    # Attendance, attempts, adjustments, and idempotency rows intentionally
    # remain linked to this anonymized student so historical facts and their
    # foreign keys survive deletion.
    if commit:
        db.session.commit()
