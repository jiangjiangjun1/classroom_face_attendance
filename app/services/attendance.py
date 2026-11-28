from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone

from flask import current_app, g
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from ..extensions import db
from ..models import (
    AttendanceAttempt,
    AttendanceRecord,
    AttendanceTask,
    AuditLog,
    ClassStudent,
    ConsentRecord,
    FaceTemplate,
    ManualAdjustment,
    Student,
    utcnow,
)
from .crypto import TemplateCipher, TemplateDecryptionError
from .face import (
    FaceValidationError,
    ModelUnavailableError,
    create_face_engine,
    normalize_embedding,
)


@dataclass(frozen=True)
class CheckInResult:
    code: int
    message: str
    status: str
    http_status: int = 200
    duplicate: bool = False
    checked_at: datetime | None = None
    similarity: float | None = None
    model_version: str | None = None
    source: str | None = None
    request_id: str | None = None


class AttendanceOperationError(ValueError):
    def __init__(self, code: int, message: str, http_status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def _utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def task_state(task: AttendanceTask, now: datetime) -> str:
    """Derive the externally visible task state from server time."""
    if task.cancelled_at is not None:
        return "cancelled"
    current = _utc_naive(now)
    if current < _utc_naive(task.start_at):
        return "scheduled"
    if current >= _utc_naive(task.end_at):
        return "closed"
    return "open"


def _isoformat(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _result_data(result: CheckInResult) -> dict:
    return {
        "status": result.status,
        "duplicate": result.duplicate,
        "checked_at": _isoformat(result.checked_at),
        "similarity": result.similarity,
        "model_version": result.model_version,
        "source": result.source,
        "request_id": result.request_id,
    }


def check_in_result_data(result: CheckInResult) -> dict:
    return _result_data(result)


def _record_result(
    record: AttendanceRecord,
    *,
    code: int = 20005,
    message: str = "已签到",
    duplicate: bool = True,
    request_id: str | None = None,
) -> CheckInResult:
    return CheckInResult(
        code=code,
        message=message,
        status=record.status,
        duplicate=duplicate,
        checked_at=record.checked_at,
        similarity=record.similarity,
        model_version=record.model_version,
        source=record.source,
        request_id=request_id,
    )


def _attempt_result(attempt: AttendanceAttempt) -> CheckInResult:
    if attempt.result_status == "present":
        record = db.session.execute(
            db.select(AttendanceRecord).filter_by(
                task_id=attempt.task_id,
                student_id=attempt.student_id,
            )
        ).scalar_one_or_none()
        if record is not None:
            return _record_result(record, request_id=attempt.request_id)
    error_code = attempt.error_code or 30005
    return CheckInResult(
        code=error_code,
        message="人脸识别失败",
        status=attempt.result_status,
        http_status=422,
        similarity=attempt.similarity,
        request_id=attempt.request_id,
    )


def _persist_failed_attempt(
    *,
    task_id: int,
    student_id: int,
    status: str,
    error_code: int,
    similarity: float | None,
    request_id: str,
) -> CheckInResult:
    attempt = AttendanceAttempt(
        task_id=task_id,
        student_id=student_id,
        attempted_at=utcnow(),
        result_status=status,
        error_code=error_code,
        similarity=similarity,
        request_id=request_id,
    )
    db.session.add(attempt)
    db.session.commit()
    message = {
        30003: "人脸图片不可用",
        30005: "人脸相似度不足",
    }.get(error_code, "人脸识别失败")
    return CheckInResult(
        code=error_code,
        message=message,
        status=status,
        http_status=422,
        similarity=similarity,
        request_id=request_id,
    )


def _try_existing_record(
    task_id: int,
    student_id: int,
    request_id: str | None = None,
) -> CheckInResult | None:
    record = db.session.execute(
        db.select(AttendanceRecord).filter_by(
            task_id=task_id,
            student_id=student_id,
        )
    ).scalar_one_or_none()
    if record is None:
        return None
    return _record_result(record, request_id=request_id)


def check_in(
    student: Student,
    task: AttendanceTask,
    image_bytes: bytes,
    idempotency_key: str,
) -> CheckInResult:
    now = utcnow()
    state = task_state(task, now)
    if state == "scheduled":
        return CheckInResult(20001, "任务未开始", state, http_status=409)
    if state == "closed":
        return CheckInResult(20002, "任务已结束", state, http_status=409)
    if state == "cancelled":
        return CheckInResult(20003, "任务已取消", state, http_status=409)

    roster_link = db.session.execute(
        db.select(ClassStudent).filter_by(
            class_id=task.class_id,
            student_id=student.id,
            is_active=True,
        )
    ).scalar_one_or_none()
    if roster_link is None:
        return CheckInResult(20004, "不在考勤范围", "not_in_roster", http_status=403)

    notice_version = str(current_app.config["CONSENT_NOTICE_VERSION"])
    consent = db.session.execute(
        db.select(ConsentRecord)
        .filter_by(
            student_id=student.id,
            notice_version=notice_version,
            revoked_at=None,
        )
        .order_by(ConsentRecord.granted_at.desc())
    ).scalars().first()
    if consent is None:
        return CheckInResult(
            30006,
            "未同意人脸处理",
            "consent_missing",
            http_status=409,
        )

    try:
        engine = create_face_engine(current_app.config)
    except (RuntimeError, TypeError, ValueError, ModelUnavailableError):
        return CheckInResult(
            50001,
            "识别服务暂不可用",
            "recognition_failed",
            http_status=503,
        )

    templates = db.session.execute(
        db.select(FaceTemplate)
        .filter_by(student_id=student.id, status="active")
        .order_by(FaceTemplate.id)
    ).scalars().all()
    compatible_templates = [
        template
        for template in templates
        if template.model_version == engine.model_version
    ]
    if not compatible_templates:
        return CheckInResult(
            30004,
            "无有效人脸模板",
            "template_unavailable",
            http_status=409,
        )

    prior_attempt = db.session.execute(
        db.select(AttendanceAttempt)
        .filter_by(
            task_id=task.id,
            student_id=student.id,
            request_id=idempotency_key,
        )
        .order_by(AttendanceAttempt.id)
    ).scalars().first()
    if prior_attempt is not None:
        return _attempt_result(prior_attempt)
    existing = _try_existing_record(task.id, student.id, idempotency_key)
    if existing is not None:
        return existing

    template_payloads = [
        {
            "student_id": student.id,
            "model_version": template.model_version,
            "ciphertext": template.encrypted_blob,
            "nonce": template.nonce,
            "tag": template.tag,
        }
        for template in compatible_templates
    ]
    task_id = task.id
    student_id = student.id
    # End the read transaction before potentially slow model inference.
    db.session.rollback()

    try:
        cipher = TemplateCipher(
            current_app.config.get("TEMPLATE_AES_KEY"),
            student_id=str(student_id),
            model_version=engine.model_version,
        )
        stored_embeddings = []
        for payload in template_payloads:
            decrypted = cipher.decrypt(
                {
                    "ciphertext": payload["ciphertext"],
                    "nonce": payload["nonce"],
                    "tag": payload["tag"],
                }
            )
            stored = json.loads(decrypted)
            stored_embeddings.append(
                normalize_embedding(stored["embedding"])
            )
    except (TemplateDecryptionError, KeyError, TypeError, ValueError):
        return CheckInResult(
            30004,
            "无有效人脸模板",
            "template_unavailable",
            http_status=409,
        )

    try:
        candidate = normalize_embedding(engine.extract(image_bytes))
    except FaceValidationError:
        return _persist_failed_attempt(
            task_id=task_id,
            student_id=student_id,
            status="recognition_failed",
            error_code=30003,
            similarity=None,
            request_id=idempotency_key,
        )
    except ModelUnavailableError:
        return CheckInResult(
            50001,
            "识别服务暂不可用",
            "recognition_failed",
            http_status=503,
        )
    except Exception:
        return CheckInResult(
            50001,
            "识别服务暂不可用",
            "recognition_failed",
            http_status=503,
        )

    similarity = max(
        sum(left * right for left, right in zip(candidate, stored, strict=True))
        for stored in stored_embeddings
    )
    threshold = float(current_app.config.get("FACE_MATCH_THRESHOLD", 0.75))
    if similarity < threshold:
        return _persist_failed_attempt(
            task_id=task_id,
            student_id=student_id,
            status="recognition_failed",
            error_code=30005,
            similarity=similarity,
            request_id=idempotency_key,
        )

    checked_at = utcnow()
    record = AttendanceRecord(
        task_id=task_id,
        student_id=student_id,
        checked_at=checked_at,
        similarity=similarity,
        model_version=engine.model_version,
        status="present",
        source="face_match",
    )
    attempt = AttendanceAttempt(
        task_id=task_id,
        student_id=student_id,
        attempted_at=checked_at,
        result_status="present",
        similarity=similarity,
        request_id=idempotency_key,
    )
    audit = AuditLog(
        event_type="attendance.checkin",
        actor_type="student",
        actor_id=str(student_id),
        resource_type="attendance_task",
        resource_id=str(task_id),
        result="success",
        request_id=getattr(g, "request_id", None),
        detail_json=json.dumps(
            {
                "status": "present",
                "similarity": similarity,
                "model_version": engine.model_version,
            },
            separators=(",", ":"),
        ),
    )
    db.session.add_all([record, attempt, audit])
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        existing = _try_existing_record(task_id, student_id, idempotency_key)
        if existing is not None:
            return existing
        return CheckInResult(
            50002,
            "服务器内部错误",
            "error",
            http_status=500,
        )
    except SQLAlchemyError:
        db.session.rollback()
        existing = _try_existing_record(task_id, student_id, idempotency_key)
        if existing is not None:
            return existing
        return CheckInResult(
            50002,
            "服务器内部错误",
            "error",
            http_status=500,
        )

    return CheckInResult(
        code=0,
        message="签到成功",
        status="present",
        checked_at=checked_at,
        similarity=similarity,
        model_version=engine.model_version,
        source="face_match",
        request_id=idempotency_key,
    )


def _adjustment_data(adjustment: ManualAdjustment | None) -> dict | None:
    if adjustment is None:
        return None
    return {
        "id": adjustment.id,
        "old_status": adjustment.old_status,
        "new_status": adjustment.new_status,
        "reason": adjustment.reason,
        "teacher_id": adjustment.teacher_id,
        "created_at": adjustment.created_at.isoformat(),
    }


def attendance_rows(task_id: int) -> list[dict]:
    task = db.session.get(AttendanceTask, task_id)
    if task is None:
        raise AttendanceOperationError(10004, "任务不存在", 404)

    roster = db.session.execute(
        db.select(ClassStudent)
        .filter_by(class_id=task.class_id, is_active=True)
        .order_by(ClassStudent.created_at, ClassStudent.id)
    ).scalars().all()
    student_ids = [link.student_id for link in roster]
    if not student_ids:
        return []

    records = {
        record.student_id: record
        for record in db.session.execute(
            db.select(AttendanceRecord).filter(
                AttendanceRecord.task_id == task_id,
                AttendanceRecord.student_id.in_(student_ids),
            )
        ).scalars()
    }
    attempts: dict[int, AttendanceAttempt] = {}
    for attempt in db.session.execute(
        db.select(AttendanceAttempt)
        .filter(
            AttendanceAttempt.task_id == task_id,
            AttendanceAttempt.student_id.in_(student_ids),
        )
        .order_by(AttendanceAttempt.id)
    ).scalars():
        attempts[attempt.student_id] = attempt

    adjustments: dict[int, ManualAdjustment] = {}
    for adjustment in db.session.execute(
        db.select(ManualAdjustment)
        .filter(
            ManualAdjustment.task_id == task_id,
            ManualAdjustment.student_id.in_(student_ids),
        )
        .order_by(ManualAdjustment.id)
    ).scalars():
        adjustments[adjustment.student_id] = adjustment

    notice_version = str(current_app.config["CONSENT_NOTICE_VERSION"])
    consented_ids = set(
        db.session.execute(
            db.select(ConsentRecord.student_id).filter(
                ConsentRecord.student_id.in_(student_ids),
                ConsentRecord.notice_version == notice_version,
                ConsentRecord.revoked_at.is_(None),
            )
        ).scalars()
    )
    templates: dict[int, list[FaceTemplate]] = {}
    for template in db.session.execute(
        db.select(FaceTemplate).filter(
            FaceTemplate.student_id.in_(student_ids)
        )
    ).scalars():
        templates.setdefault(template.student_id, []).append(template)

    model_version = str(current_app.config.get("FACE_MODEL_VERSION", "mock-v1"))
    result = []
    for link in roster:
        student = link.student
        record = records.get(student.id)
        attempt = attempts.get(student.id)
        adjustment = adjustments.get(student.id)
        student_templates = templates.get(student.id, [])
        usable_templates = [
            template
            for template in student_templates
            if template.status == "active"
            and template.model_version == model_version
        ]

        if student.id not in consented_ids:
            computed_status = "consent_missing"
        elif not student_templates:
            computed_status = "unregistered"
        elif not usable_templates:
            computed_status = "template_unavailable"
        elif (
            record is None
            and attempt is not None
            and attempt.result_status == "recognition_failed"
        ):
            computed_status = "recognition_failed"
        else:
            computed_status = "absent"
        if record is not None and record.status == "present":
            computed_status = "present"

        status = adjustment.new_status if adjustment is not None else computed_status
        source = (
            "manual"
            if adjustment is not None
            else record.source if record is not None else None
        )
        result.append(
            {
                "student_id": student.id,
                "student_no": student.student_no,
                "name": student.name,
                "status": status,
                "source": source,
                "checked_at": (
                    record.checked_at.isoformat() if record is not None else None
                ),
                "similarity": (
                    record.similarity if record is not None else None
                ),
                "model_version": (
                    record.model_version if record is not None else None
                ),
                "last_attempt_at": (
                    attempt.attempted_at.isoformat()
                    if attempt is not None
                    else None
                ),
                "last_error_code": (
                    attempt.error_code if attempt is not None else None
                ),
                "last_request_id": (
                    attempt.request_id if attempt is not None else None
                ),
                "adjustment": _adjustment_data(adjustment),
            }
        )
    return result


def adjust_attendance(
    task_id: int,
    student_id: int,
    target_status: str,
    reason: str,
    teacher_id: int,
) -> None:
    allowed_statuses = {"present", "absent", "excused", "revoked"}
    normalized_status = str(target_status).strip()
    normalized_reason = str(reason).strip()
    if normalized_status not in allowed_statuses:
        raise AttendanceOperationError(10001, "目标考勤状态无效", 400)
    if not normalized_reason:
        raise AttendanceOperationError(10001, "调整原因不能为空", 400)

    task = db.session.get(AttendanceTask, task_id)
    if task is None or task.teacher_id != teacher_id:
        raise AttendanceOperationError(10004, "任务不存在", 404)
    roster_link = db.session.execute(
        db.select(ClassStudent).filter_by(
            class_id=task.class_id,
            student_id=student_id,
            is_active=True,
        )
    ).scalar_one_or_none()
    if roster_link is None:
        raise AttendanceOperationError(10004, "学生不在应到名单中", 404)

    current = next(
        (row for row in attendance_rows(task_id) if row["student_id"] == student_id),
        None,
    )
    if current is None:
        raise AttendanceOperationError(10004, "学生不在应到名单中", 404)
    adjustment = ManualAdjustment(
        task_id=task_id,
        student_id=student_id,
        old_status=current["status"],
        new_status=normalized_status,
        reason=normalized_reason,
        teacher_id=teacher_id,
    )
    audit = AuditLog(
        event_type="attendance.adjust",
        actor_type="teacher",
        actor_id=str(teacher_id),
        resource_type="attendance_task",
        resource_id=str(task_id),
        result="success",
        request_id=getattr(g, "request_id", None),
        detail_json=json.dumps(
            {
                "student_id": student_id,
                "old_status": current["status"],
                "new_status": normalized_status,
                "reason": normalized_reason,
            },
            separators=(",", ":"),
        ),
    )
    db.session.add_all([adjustment, audit])
    db.session.commit()
