from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import UniqueConstraint

from .extensions import db


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Teacher(db.Model):
    __tablename__ = "teacher"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    must_change_password = db.Column(db.Boolean, nullable=False, default=True)
    failed_login_count = db.Column(db.Integer, nullable=False, default=0)
    locked_until = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class ClassGroup(db.Model):
    __tablename__ = "class_group"

    id = db.Column(db.Integer, primary_key=True)
    class_code = db.Column(db.String(40), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    teacher_id = db.Column(
        db.Integer, db.ForeignKey("teacher.id"), nullable=False, index=True
    )
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    teacher = db.relationship("Teacher")


class Student(db.Model):
    __tablename__ = "student"

    id = db.Column(db.Integer, primary_key=True)
    student_no = db.Column(db.String(40), unique=True, nullable=False)
    name = db.Column(db.String(80), nullable=False)
    status = db.Column(db.String(24), nullable=False, default="active")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class ClassStudent(db.Model):
    __tablename__ = "class_student"
    __table_args__ = (UniqueConstraint("class_id", "student_id"),)

    id = db.Column(db.Integer, primary_key=True)
    class_id = db.Column(
        db.Integer, db.ForeignKey("class_group.id"), nullable=False, index=True
    )
    student_id = db.Column(
        db.Integer, db.ForeignKey("student.id"), nullable=False, index=True
    )
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    inactive_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    class_group = db.relationship("ClassGroup")
    student = db.relationship("Student")


class WechatIdentity(db.Model):
    __tablename__ = "student_identity"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(
        db.Integer, db.ForeignKey("student.id"), unique=True, nullable=False
    )
    openid = db.Column(db.String(128), unique=True, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    student = db.relationship("Student")


class EnrollmentToken(db.Model):
    __tablename__ = "enrollment_token"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(
        db.Integer, db.ForeignKey("student.id"), nullable=False, index=True
    )
    token_hash = db.Column(db.String(64), unique=True, nullable=False)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    used_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    student = db.relationship("Student")


class ConsentRecord(db.Model):
    __tablename__ = "consent_record"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(
        db.Integer, db.ForeignKey("student.id"), nullable=False, index=True
    )
    notice_version = db.Column(db.String(40), nullable=False)
    granted_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    revoked_at = db.Column(db.DateTime(timezone=True))

    student = db.relationship("Student")


class FaceTemplate(db.Model):
    __tablename__ = "face_template"
    __table_args__ = (
        UniqueConstraint("student_id", "model_version", "sample_no"),
    )

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(
        db.Integer, db.ForeignKey("student.id"), nullable=False, index=True
    )
    encrypted_blob = db.Column(db.Text, nullable=False)
    nonce = db.Column(db.String(64), nullable=False)
    tag = db.Column(db.String(64), nullable=False)
    model_version = db.Column(db.String(80), nullable=False)
    sample_no = db.Column(db.Integer, nullable=False, default=1)
    quality = db.Column(db.Float)
    status = db.Column(db.String(32), nullable=False, default="processing")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    student = db.relationship("Student")


class AttendanceTask(db.Model):
    __tablename__ = "attendance_task"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(64), unique=True, nullable=False)
    class_id = db.Column(
        db.Integer, db.ForeignKey("class_group.id"), nullable=False, index=True
    )
    teacher_id = db.Column(
        db.Integer, db.ForeignKey("teacher.id"), nullable=False, index=True
    )
    course_name = db.Column(db.String(120), nullable=False)
    start_at = db.Column(db.DateTime(timezone=True), nullable=False)
    end_at = db.Column(db.DateTime(timezone=True), nullable=False)
    closed_at = db.Column(db.DateTime(timezone=True))
    cancelled_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    class_group = db.relationship("ClassGroup")
    teacher = db.relationship("Teacher")


class AttendanceAttempt(db.Model):
    __tablename__ = "attendance_attempt"

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(
        db.Integer, db.ForeignKey("attendance_task.id"), nullable=False, index=True
    )
    student_id = db.Column(
        db.Integer, db.ForeignKey("student.id"), nullable=False, index=True
    )
    attempted_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow
    )
    result_status = db.Column(db.String(40), nullable=False)
    error_code = db.Column(db.Integer)
    similarity = db.Column(db.Float)
    request_id = db.Column(db.String(64), nullable=False)

    task = db.relationship("AttendanceTask")
    student = db.relationship("Student")


class AttendanceIdempotency(db.Model):
    __tablename__ = "attendance_idempotency"
    __table_args__ = (
        UniqueConstraint("task_id", "student_id", "idempotency_key"),
    )

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(
        db.Integer,
        db.ForeignKey("attendance_task.id"),
        nullable=False,
        index=True,
    )
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("student.id"),
        nullable=False,
        index=True,
    )
    idempotency_key = db.Column(db.String(64), nullable=False)
    state = db.Column(db.String(16), nullable=False, default="pending")
    attempt_id = db.Column(db.Integer, db.ForeignKey("attendance_attempt.id"))
    response_code = db.Column(db.Integer)
    response_message = db.Column(db.Text)
    response_status = db.Column(db.String(40))
    response_http_status = db.Column(db.Integer)
    response_duplicate = db.Column(db.Boolean)
    checked_at = db.Column(db.DateTime(timezone=True))
    similarity = db.Column(db.Float)
    model_version = db.Column(db.String(80))
    source = db.Column(db.String(32))
    lease_token = db.Column(db.String(64))
    lease_expires_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    completed_at = db.Column(db.DateTime(timezone=True))

    task = db.relationship("AttendanceTask")
    student = db.relationship("Student")
    attempt = db.relationship("AttendanceAttempt")


class AttendanceRecord(db.Model):
    __tablename__ = "attendance_record"
    __table_args__ = (UniqueConstraint("task_id", "student_id"),)

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(
        db.Integer, db.ForeignKey("attendance_task.id"), nullable=False, index=True
    )
    student_id = db.Column(
        db.Integer, db.ForeignKey("student.id"), nullable=False, index=True
    )
    checked_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    similarity = db.Column(db.Float)
    model_version = db.Column(db.String(80))
    status = db.Column(db.String(32), nullable=False, default="present")
    source = db.Column(db.String(32), nullable=False, default="face_match")

    task = db.relationship("AttendanceTask")
    student = db.relationship("Student")


class ManualAdjustment(db.Model):
    __tablename__ = "manual_adjustment"

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(
        db.Integer, db.ForeignKey("attendance_task.id"), nullable=False, index=True
    )
    student_id = db.Column(
        db.Integer, db.ForeignKey("student.id"), nullable=False, index=True
    )
    old_status = db.Column(db.String(40))
    new_status = db.Column(db.String(40), nullable=False)
    reason = db.Column(db.Text, nullable=False)
    teacher_id = db.Column(
        db.Integer, db.ForeignKey("teacher.id"), nullable=False, index=True
    )
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    task = db.relationship("AttendanceTask")
    student = db.relationship("Student")
    teacher = db.relationship("Teacher")


class AuditLog(db.Model):
    __tablename__ = "audit_log"

    id = db.Column(db.Integer, primary_key=True)
    event_type = db.Column(db.String(80), nullable=False)
    actor_type = db.Column(db.String(32), nullable=False)
    actor_id = db.Column(db.String(80), nullable=False)
    resource_type = db.Column(db.String(80), nullable=False)
    resource_id = db.Column(db.String(80), nullable=False)
    result = db.Column(db.String(40), nullable=False)
    request_id = db.Column(db.String(64))
    detail_json = db.Column(db.Text)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


class PrivacyRequest(db.Model):
    __tablename__ = "privacy_request"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(
        db.Integer, db.ForeignKey("student.id"), nullable=False, index=True
    )
    request_type = db.Column(db.String(32), nullable=False, default="deletion")
    status = db.Column(db.String(24), nullable=False, default="pending", index=True)
    reason = db.Column(db.String(500))
    templates_deleted = db.Column(db.Integer, nullable=False, default=0)
    consent_revoked = db.Column(db.Integer, nullable=False, default=0)
    identities_deleted = db.Column(db.Integer, nullable=False, default=0)
    enrollment_tokens_deleted = db.Column(
        db.Integer, nullable=False, default=0
    )
    requested_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )
    completed_at = db.Column(db.DateTime(timezone=True))

    student = db.relationship("Student")
