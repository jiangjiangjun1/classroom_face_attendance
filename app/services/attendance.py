from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from time import monotonic, sleep

from flask import current_app, g
from sqlalchemy import and_, or_, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from ..audit import write_audit
from ..extensions import db
from ..models import (
    AttendanceAttempt,
    AttendanceIdempotency,
    AttendanceRecord,
    AttendanceTask,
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
    ImageValidationError,
    ModelUnavailableError,
    create_face_engine,
    normalize_embedding,
    validate_image_bytes,
)
from .time import utc_isoformat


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


@dataclass(frozen=True)
class IdempotencyClaim:
    id: int
    lease_token: str


def _utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def task_state(task: AttendanceTask, now: datetime) -> str:
    """Derive the externally visible task state from server time."""
    if task.cancelled_at is not None:
        return "cancelled"
    if task.closed_at is not None:
        return "closed"
    current = _utc_naive(now)
    if current < _utc_naive(task.start_at):
        return "scheduled"
    if current >= _utc_naive(task.end_at):
        return "closed"
    return "open"


def _isoformat(value: datetime | None) -> str | None:
    return utc_isoformat(value)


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


def _idempotency_row(
    task_id: int, student_id: int, idempotency_key: str
) -> AttendanceIdempotency | None:
    return db.session.execute(
        db.select(AttendanceIdempotency).filter_by(
            task_id=task_id,
            student_id=student_id,
            idempotency_key=idempotency_key,
        )
    ).scalar_one_or_none()


def _idempotency_result(
    row: AttendanceIdempotency,
) -> CheckInResult | None:
    if row.state != "complete":
        return None
    return CheckInResult(
        code=int(row.response_code),
        message=str(row.response_message),
        status=str(row.response_status),
        http_status=int(row.response_http_status),
        duplicate=bool(row.response_duplicate),
        checked_at=row.checked_at,
        similarity=row.similarity,
        model_version=row.model_version,
        source=row.source,
        request_id=row.idempotency_key,
    )


def _lease_is_expired(row: AttendanceIdempotency, now: datetime) -> bool:
    return row.lease_expires_at is None or row.lease_expires_at <= now


def _takeover_stale_claim(
    row: AttendanceIdempotency,
) -> IdempotencyClaim | None:
    if row.state != "pending":
        return None
    now = utcnow()
    lease_token = secrets.token_hex(16)
    lease_seconds = float(
        current_app.config.get("IDEMPOTENCY_LEASE_SECONDS", 60)
    )
    statement = (
        update(AttendanceIdempotency)
        .where(
            AttendanceIdempotency.id == row.id,
            AttendanceIdempotency.state == "pending",
            or_(
                AttendanceIdempotency.lease_expires_at.is_(None),
                AttendanceIdempotency.lease_expires_at <= now,
            ),
        )
        .values(
            lease_token=lease_token,
            lease_expires_at=now + timedelta(seconds=lease_seconds),
        )
    )
    try:
        updated = db.session.execute(statement)
        db.session.commit()
        if updated.rowcount == 1:
            return IdempotencyClaim(row.id, lease_token)
        return None
    except SQLAlchemyError:
        db.session.rollback()
        return None


def _wait_for_idempotency(
    task_id: int, student_id: int, idempotency_key: str
) -> CheckInResult:
    timeout = float(current_app.config.get("IDEMPOTENCY_WAIT_SECONDS", 30))
    deadline = monotonic() + timeout
    while True:
        row = _idempotency_row(task_id, student_id, idempotency_key)
        if row is not None and row.state == "pending":
            expired = _lease_is_expired(row, utcnow())
            db.session.rollback()
            if expired:
                return CheckInResult(
                    20006,
                    "签到请求仍在处理中",
                    "processing",
                    http_status=409,
                    request_id=idempotency_key,
                )
        result = _idempotency_result(row) if row is not None else None
        db.session.rollback()
        if result is not None:
            return result
        if monotonic() >= deadline:
            return CheckInResult(
                20006,
                "签到请求仍在处理中",
                "processing",
                http_status=409,
                request_id=idempotency_key,
            )
        sleep(0.02)


def _claim_idempotency(
    task_id: int, student_id: int, idempotency_key: str
) -> tuple[IdempotencyClaim | None, CheckInResult | None]:
    lease_token = secrets.token_hex(16)
    lease_seconds = float(
        current_app.config.get("IDEMPOTENCY_LEASE_SECONDS", 60)
    )
    row = AttendanceIdempotency(
        task_id=task_id,
        student_id=student_id,
        idempotency_key=idempotency_key,
        state="pending",
        lease_token=lease_token,
        lease_expires_at=utcnow() + timedelta(seconds=lease_seconds),
    )
    db.session.add(row)
    try:
        db.session.flush()
        row_id = row.id
        db.session.commit()
        return IdempotencyClaim(row_id, lease_token), None
    except IntegrityError:
        db.session.rollback()
        row = _idempotency_row(task_id, student_id, idempotency_key)
        if row is not None:
            claim = _takeover_stale_claim(row)
            if claim is not None:
                return claim, None
        return (
            None,
            _wait_for_idempotency(task_id, student_id, idempotency_key),
        )


def _complete_idempotency(
    row: AttendanceIdempotency,
    result: CheckInResult,
    *,
    attempt_id: int | None = None,
) -> None:
    row.state = "complete"
    row.attempt_id = attempt_id
    row.response_code = result.code
    row.response_message = result.message
    row.response_status = result.status
    row.response_http_status = result.http_status
    row.response_duplicate = result.duplicate
    row.checked_at = result.checked_at
    row.similarity = result.similarity
    row.model_version = result.model_version
    row.source = result.source
    row.lease_token = None
    row.lease_expires_at = None
    row.completed_at = utcnow()


def _claim_is_owned(
    row: AttendanceIdempotency | None, claim: IdempotencyClaim
) -> bool:
    return bool(
        row is not None
        and row.state == "pending"
        and row.lease_token
        and secrets.compare_digest(row.lease_token, claim.lease_token)
    )


def _finish_without_attempt(
    claim: IdempotencyClaim, result: CheckInResult
) -> CheckInResult:
    try:
        _begin_immediate()
        row = db.session.get(AttendanceIdempotency, claim.id)
        if not _claim_is_owned(row, claim):
            lost_result = _idempotency_result(row) if row is not None else None
            db.session.rollback()
            return lost_result or CheckInResult(
                50002, "服务器内部错误", "error", http_status=500
            )
        _complete_idempotency(row, result)
        db.session.commit()
        return result
    except SQLAlchemyError:
        db.session.rollback()
        return CheckInResult(
            50002,
            "服务器内部错误",
            "error",
            http_status=500,
            request_id=result.request_id,
        )


def _persist_failed_attempt(
    *,
    claim: IdempotencyClaim,
    task_id: int,
    student_id: int,
    notice_version: str,
    model_version: str,
    template_ids: list[int],
    status: str,
    error_code: int,
    similarity: float | None,
    request_id: str,
) -> CheckInResult:
    message = {
        30003: "人脸图片不可用",
        30005: "人脸相似度不足",
        50001: "识别服务暂不可用",
    }.get(error_code, "人脸识别失败")
    http_status = 503 if error_code == 50001 else 422
    result = CheckInResult(
        code=error_code,
        message=message,
        status=status,
        http_status=http_status,
        similarity=similarity,
        request_id=request_id,
    )
    try:
        _begin_immediate()
        row = db.session.get(AttendanceIdempotency, claim.id)
        if not _claim_is_owned(row, claim):
            lost_result = _idempotency_result(row) if row is not None else None
            db.session.rollback()
            return lost_result or CheckInResult(
                50002,
                "服务器内部错误",
                "error",
                http_status=500,
                request_id=request_id,
            )
        now = utcnow()
        precondition_result = _final_precondition_result(
            task_id=task_id,
            student_id=student_id,
            idempotency_key=request_id,
            notice_version=notice_version,
            model_version=model_version,
            template_ids=template_ids,
            now=now,
        )
        if precondition_result is not None:
            _complete_idempotency(row, precondition_result)
            db.session.commit()
            return precondition_result
        attempt = AttendanceAttempt(
            task_id=task_id,
            student_id=student_id,
            attempted_at=now,
            result_status=status,
            error_code=error_code,
            similarity=similarity,
            request_id=request_id,
        )
        db.session.add(attempt)
        db.session.flush()
        _complete_idempotency(row, result, attempt_id=attempt.id)
        db.session.commit()
        return result
    except SQLAlchemyError:
        db.session.rollback()
        return CheckInResult(
            50002,
            "服务器内部错误",
            "error",
            http_status=500,
            request_id=request_id,
        )


def _begin_immediate() -> None:
    db.session.rollback()
    if db.engine.dialect.name == "sqlite":
        db.session.execute(db.text("BEGIN IMMEDIATE"))
    else:
        db.session.begin()


def _final_precondition_result(
    *,
    task_id: int,
    student_id: int,
    idempotency_key: str,
    notice_version: str,
    model_version: str,
    template_ids: list[int],
    now: datetime,
) -> CheckInResult | None:
    task = db.session.get(AttendanceTask, task_id)
    if task is None:
        return CheckInResult(
            20003,
            "任务已取消",
            "cancelled",
            http_status=409,
            request_id=idempotency_key,
        )
    state = task_state(task, now)
    if state == "scheduled":
        return CheckInResult(
            20001,
            "任务未开始",
            state,
            http_status=409,
            request_id=idempotency_key,
        )
    if state == "closed":
        return CheckInResult(
            20002,
            "任务已结束",
            state,
            http_status=409,
            request_id=idempotency_key,
        )
    if state == "cancelled":
        return CheckInResult(
            20003,
            "任务已取消",
            state,
            http_status=409,
            request_id=idempotency_key,
        )

    roster_link = db.session.execute(
        db.select(ClassStudent.id).filter_by(
            class_id=task.class_id,
            student_id=student_id,
            is_active=True,
        )
    ).scalar_one_or_none()
    if roster_link is None:
        return CheckInResult(
            20004,
            "不在考勤范围",
            "not_in_roster",
            http_status=403,
            request_id=idempotency_key,
        )

    consent = db.session.execute(
        db.select(ConsentRecord.id).filter_by(
            student_id=student_id,
            notice_version=notice_version,
            revoked_at=None,
        )
        .limit(1)
    ).scalar_one_or_none()
    if consent is None:
        return CheckInResult(
            30006,
            "未同意人脸处理",
            "consent_missing",
            http_status=409,
            request_id=idempotency_key,
        )

    active_template = db.session.execute(
        db.select(FaceTemplate.id)
        .filter(
            FaceTemplate.id.in_(template_ids),
            FaceTemplate.status == "active",
            FaceTemplate.model_version == model_version,
        )
        .limit(1)
    ).scalar_one_or_none()
    if active_template is None:
        return CheckInResult(
            30004,
            "无有效人脸模板",
            "template_unavailable",
            http_status=409,
            request_id=idempotency_key,
        )
    return None


def _write_success(
    *,
    claim: IdempotencyClaim,
    task_id: int,
    student_id: int,
    idempotency_key: str,
    notice_version: str,
    model_version: str,
    template_ids: list[int],
    similarity: float,
) -> CheckInResult:
    try:
        _begin_immediate()
        row = db.session.get(AttendanceIdempotency, claim.id)
        if not _claim_is_owned(row, claim):
            lost_result = _idempotency_result(row) if row is not None else None
            db.session.rollback()
            return lost_result or CheckInResult(
                50002,
                "服务器内部错误",
                "error",
                http_status=500,
                request_id=idempotency_key,
            )
        now = utcnow()
        existing = _try_existing_record(task_id, student_id, idempotency_key)
        if existing is not None:
            _complete_idempotency(row, existing)
            db.session.commit()
            return existing
        precondition_result = _final_precondition_result(
            task_id=task_id,
            student_id=student_id,
            idempotency_key=idempotency_key,
            notice_version=notice_version,
            model_version=model_version,
            template_ids=template_ids,
            now=now,
        )
        if precondition_result is not None:
            _complete_idempotency(row, precondition_result)
            db.session.commit()
            return precondition_result

        checked_at = utcnow()
        record = AttendanceRecord(
            task_id=task_id,
            student_id=student_id,
            checked_at=checked_at,
            similarity=similarity,
            model_version=model_version,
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
        write_audit(
            "attendance.checkin",
            str(student_id),
            "attendance_task",
            str(task_id),
            "success",
            getattr(g, "request_id", None),
            {
                "status": "present",
                "similarity": similarity,
                "model_version": model_version,
            },
            actor_type="student",
        )
        db.session.add_all([record, attempt])
        db.session.flush()
        result = CheckInResult(
            code=0,
            message="签到成功",
            status="present",
            checked_at=checked_at,
            similarity=similarity,
            model_version=model_version,
            source="face_match",
            request_id=idempotency_key,
        )
        _complete_idempotency(row, result, attempt_id=attempt.id)
        db.session.commit()
        return result
    except IntegrityError:
        db.session.rollback()
        existing = _try_existing_record(task_id, student_id, idempotency_key)
        if existing is not None:
            return _finish_without_attempt(claim, existing)
        return CheckInResult(
            50002,
            "服务器内部错误",
            "error",
            http_status=500,
            request_id=idempotency_key,
        )
    except SQLAlchemyError:
        db.session.rollback()
        return _finish_without_attempt(
            claim,
            CheckInResult(
                50002,
                "服务器内部错误",
                "error",
                http_status=500,
                request_id=idempotency_key,
            ),
        )


def check_in(
    student: Student,
    task: AttendanceTask,
    image_bytes: bytes,
    idempotency_key: str,
) -> CheckInResult:
    task_id = task.id
    student_id = student.id
    prior_idempotency = _idempotency_row(
        task_id, student_id, idempotency_key
    )
    if prior_idempotency is not None:
        prior_result = _idempotency_result(prior_idempotency)
        if prior_result is not None:
            db.session.rollback()
            return prior_result
        if not _lease_is_expired(prior_idempotency, utcnow()):
            return _wait_for_idempotency(task_id, student_id, idempotency_key)
        db.session.rollback()

    now = utcnow()
    state = task_state(task, now)
    if state == "scheduled":
        return CheckInResult(20001, "任务未开始", state, http_status=409)
    if state == "closed":
        return CheckInResult(20002, "任务已结束", state, http_status=409)
    if state == "cancelled":
        return CheckInResult(20003, "任务已取消", state, http_status=409)

    terminal_idempotency = _idempotency_row(
        task.id, student.id, idempotency_key
    )
    terminal_result = (
        _idempotency_result(terminal_idempotency)
        if terminal_idempotency is not None
        else None
    )
    if terminal_result is not None:
        db.session.rollback()
        return terminal_result

    existing = _try_existing_record(task.id, student.id, idempotency_key)
    if existing is not None:
        return existing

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
        validate_image_bytes(image_bytes)
    except ImageValidationError as exc:
        return CheckInResult(
            40001,
            str(exc),
            "invalid_image",
            http_status=400,
            request_id=idempotency_key,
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
    template_ids = [template.id for template in compatible_templates]
    # End the read transaction before potentially slow model inference.
    db.session.rollback()
    claim, claimed_result = _claim_idempotency(
        task_id, student_id, idempotency_key
    )
    if claimed_result is not None:
        return claimed_result
    assert claim is not None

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
        return _finish_without_attempt(
            claim,
            CheckInResult(
                30004,
                "无有效人脸模板",
                "template_unavailable",
                http_status=409,
                request_id=idempotency_key,
            ),
        )

    try:
        candidate = normalize_embedding(engine.extract(image_bytes))
    except FaceValidationError:
        return _persist_failed_attempt(
            claim=claim,
            task_id=task_id,
            student_id=student_id,
            notice_version=notice_version,
            model_version=engine.model_version,
            template_ids=template_ids,
            status="recognition_failed",
            error_code=30003,
            similarity=None,
            request_id=idempotency_key,
        )
    except Exception:
        return _persist_failed_attempt(
            claim=claim,
            task_id=task_id,
            student_id=student_id,
            notice_version=notice_version,
            model_version=engine.model_version,
            template_ids=template_ids,
            status="recognition_failed",
            error_code=50001,
            similarity=None,
            request_id=idempotency_key,
        )

    similarity = max(
        sum(left * right for left, right in zip(candidate, stored, strict=True))
        for stored in stored_embeddings
    )
    threshold = float(current_app.config.get("FACE_MATCH_THRESHOLD", 0.75))
    if similarity < threshold:
        return _persist_failed_attempt(
            claim=claim,
            task_id=task_id,
            student_id=student_id,
            notice_version=notice_version,
            model_version=engine.model_version,
            template_ids=template_ids,
            status="recognition_failed",
            error_code=30005,
            similarity=similarity,
            request_id=idempotency_key,
        )

    return _write_success(
        claim=claim,
        task_id=task_id,
        student_id=student_id,
        idempotency_key=idempotency_key,
        notice_version=notice_version,
        model_version=engine.model_version,
        template_ids=template_ids,
        similarity=similarity,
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
        "created_at": utc_isoformat(adjustment.created_at),
    }


def _task_roster_condition(task: AttendanceTask):
    return or_(
        ClassStudent.is_active.is_(True),
        and_(
            ClassStudent.inactive_at.is_not(None),
            task.created_at < ClassStudent.inactive_at,
        ),
    )


def _attendance_rows_for_students(
    task: AttendanceTask, student_ids: list[int] | None
) -> list[dict]:
    roster_statement = (
        db.select(
            ClassStudent.student_id,
            Student.student_no,
            Student.name,
        )
        .join(Student, Student.id == ClassStudent.student_id)
        .filter(
            ClassStudent.class_id == task.class_id,
            _task_roster_condition(task),
        )
    )
    if student_ids is not None:
        roster_statement = roster_statement.filter(
            ClassStudent.student_id.in_(student_ids)
        )
    roster = db.session.execute(
        roster_statement
        .order_by(ClassStudent.created_at, ClassStudent.id)
    ).all()
    visible_student_ids = [row.student_id for row in roster]
    if not visible_student_ids:
        return []

    records = {
        record.student_id: record
        for record in db.session.execute(
            db.select(AttendanceRecord).filter(
                AttendanceRecord.task_id == task.id,
                AttendanceRecord.student_id.in_(visible_student_ids),
            )
        ).scalars()
    }
    attempts: dict[int, AttendanceAttempt] = {}
    for attempt in db.session.execute(
        db.select(AttendanceAttempt)
        .filter(
            AttendanceAttempt.task_id == task.id,
            AttendanceAttempt.student_id.in_(visible_student_ids),
        )
        .order_by(AttendanceAttempt.id)
    ).scalars():
        attempts[attempt.student_id] = attempt

    adjustments: dict[int, ManualAdjustment] = {}
    for adjustment in db.session.execute(
        db.select(ManualAdjustment)
        .filter(
            ManualAdjustment.task_id == task.id,
            ManualAdjustment.student_id.in_(visible_student_ids),
        )
        .order_by(ManualAdjustment.id)
    ).scalars():
        adjustments[adjustment.student_id] = adjustment

    notice_version = str(current_app.config["CONSENT_NOTICE_VERSION"])
    consented_ids = set(
        db.session.execute(
            db.select(ConsentRecord.student_id).filter(
                ConsentRecord.student_id.in_(visible_student_ids),
                ConsentRecord.notice_version == notice_version,
                ConsentRecord.revoked_at.is_(None),
            )
        ).scalars()
    )
    templates: dict[int, list[tuple[str, str]]] = {}
    for template in db.session.execute(
        db.select(
            FaceTemplate.student_id,
            FaceTemplate.status,
            FaceTemplate.model_version,
        ).filter(FaceTemplate.student_id.in_(visible_student_ids))
    ).all():
        templates.setdefault(template.student_id, []).append(
            (template.status, template.model_version)
        )

    model_version = str(current_app.config.get("FACE_MODEL_VERSION", "mock-v1"))
    result = []
    for student in roster:
        record = records.get(student.student_id)
        attempt = attempts.get(student.student_id)
        adjustment = adjustments.get(student.student_id)
        student_templates = templates.get(student.student_id, [])
        usable_templates = [
            template
            for template in student_templates
            if template[0] == "active" and template[1] == model_version
        ]

        if student.student_id not in consented_ids:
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
                "student_id": student.student_id,
                "student_no": student.student_no,
                "name": student.name,
                "status": status,
                "source": source,
                "checked_at": (
                    utc_isoformat(record.checked_at) if record is not None else None
                ),
                "similarity": (
                    record.similarity if record is not None else None
                ),
                "model_version": (
                    record.model_version if record is not None else None
                ),
                "last_attempt_at": (
                    utc_isoformat(attempt.attempted_at)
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


def attendance_rows(task_id: int) -> list[dict]:
    task = db.session.get(AttendanceTask, task_id)
    if task is None:
        raise AttendanceOperationError(10004, "任务不存在", 404)
    return _attendance_rows_for_students(task, None)


def attendance_status(task_id: int, student_id: int) -> str | None:
    task = db.session.get(AttendanceTask, task_id)
    if task is None:
        raise AttendanceOperationError(10004, "任务不存在", 404)
    rows = _attendance_rows_for_students(task, [student_id])
    return rows[0]["status"] if rows else None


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
    if len(normalized_reason) > 120:
        raise AttendanceOperationError(
            10001, "调整原因不能超过 120 个字符", 400
        )

    task = db.session.get(AttendanceTask, task_id)
    if task is None or task.teacher_id != teacher_id:
        raise AttendanceOperationError(10004, "任务不存在", 404)
    roster_link = db.session.execute(
        db.select(ClassStudent).where(
            ClassStudent.class_id == task.class_id,
            ClassStudent.student_id == student_id,
            _task_roster_condition(task),
        )
    ).scalar_one_or_none()
    if roster_link is None:
        raise AttendanceOperationError(10004, "学生不在应到名单中", 404)

    current_status = attendance_status(task_id, student_id)
    if current_status is None:
        raise AttendanceOperationError(10004, "学生不在应到名单中", 404)
    adjustment = ManualAdjustment(
        task_id=task_id,
        student_id=student_id,
        old_status=current_status,
        new_status=normalized_status,
        reason=normalized_reason,
        teacher_id=teacher_id,
    )
    write_audit(
        "attendance.adjust",
        str(teacher_id),
        "attendance_task",
        str(task_id),
        "success",
        getattr(g, "request_id", None),
        {
            "student_id": student_id,
            "old_status": current_status,
            "new_status": normalized_status,
            "reason": normalized_reason,
        },
        actor_type="teacher",
    )
    db.session.add(adjustment)
    db.session.commit()
