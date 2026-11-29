from __future__ import annotations

from datetime import datetime, timezone

from flask import Blueprint, g, request
from sqlalchemy import Integer, and_, cast, or_

from ..audit import safe_audit_detail
from ..extensions import db
from ..models import (
    AttendanceTask,
    AuditLog,
    ClassGroup,
    ClassStudent,
    PrivacyRequest,
)
from ..responses import json_response
from ..security import login_required
from ..services.time import utc_isoformat


bp = Blueprint("audit", __name__, url_prefix="/api/v1/audit")


def _parse_datetime(value: str | None, field: str) -> datetime | None:
    if not value or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} 格式无效") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} 必须包含时区")
    try:
        return parsed.astimezone(timezone.utc).replace(tzinfo=None)
    except (OverflowError, ValueError) as exc:
        raise ValueError(f"{field} 格式无效") from exc


def _audit_data(audit: AuditLog) -> dict:
    return {
        "id": audit.id,
        "event_type": audit.event_type,
        "actor_type": audit.actor_type,
        "actor_id": audit.actor_id,
        "resource_type": audit.resource_type,
        "resource_id": audit.resource_id,
        "result": audit.result,
        "request_id": audit.request_id,
        "detail": safe_audit_detail(audit.detail_json),
        "created_at": utc_isoformat(audit.created_at),
    }


def _visible_audit_rows(
    teacher_id: int,
    *,
    limit: int,
    event_type: str,
    query: str,
    start_at: datetime | None,
    end_at: datetime | None,
    actor_id: str,
) -> list[AuditLog]:
    task_ids = set(
        db.session.execute(
            db.select(AttendanceTask.id).filter_by(teacher_id=teacher_id)
        ).scalars()
    )
    student_ids = set(
        db.session.execute(
            db.select(ClassStudent.student_id)
            .join(ClassGroup, ClassStudent.class_id == ClassGroup.id)
            .filter(ClassGroup.teacher_id == teacher_id)
        ).scalars()
    )
    privacy_ids = set(
        db.session.execute(
            db.select(PrivacyRequest.id).filter(
                PrivacyRequest.student_id.in_(student_ids)
            )
        ).scalars()
    ) if student_ids else set()

    conditions = [
        and_(
            AuditLog.actor_type == "teacher",
            AuditLog.actor_id == str(teacher_id),
        )
    ]
    scoped_ids = (
        ("attendance_task", task_ids),
        ("student", student_ids),
        ("privacy_request", privacy_ids),
    )
    for resource_type, identifiers in scoped_ids:
        if identifiers:
            conditions.append(
                and_(
                    AuditLog.resource_type == resource_type,
                    cast(AuditLog.resource_id, Integer).in_(identifiers),
                )
            )
    statement = (
        db.select(AuditLog)
        .where(or_(*conditions))
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(limit)
    )
    if event_type:
        statement = statement.where(AuditLog.event_type == event_type)
    if actor_id:
        statement = statement.where(AuditLog.actor_id == actor_id)
    if start_at:
        statement = statement.where(AuditLog.created_at >= start_at)
    if end_at:
        statement = statement.where(AuditLog.created_at <= end_at)
    if query:
        needle = f"%{query}%"
        statement = statement.where(
            or_(
                AuditLog.event_type.ilike(needle),
                AuditLog.actor_id.ilike(needle),
                AuditLog.resource_type.ilike(needle),
                AuditLog.resource_id.ilike(needle),
                AuditLog.detail_json.ilike(needle),
            )
        )
    return list(db.session.execute(statement).scalars())


def _list_audit():
    try:
        limit = min(max(int(request.args.get("limit", "100")), 1), 500)
    except (TypeError, ValueError):
        return json_response(10001, "limit 必须是整数", http_status=400)
    event_type = str(request.args.get("event_type", "")).strip()
    query = str(request.args.get("q", "")).strip()
    actor_id = str(request.args.get("actor_id", "")).strip()
    try:
        start_at = _parse_datetime(request.args.get("start_at"), "start_at")
        end_at = _parse_datetime(request.args.get("end_at"), "end_at")
        if start_at and end_at and start_at > end_at:
            raise ValueError("start_at 不能晚于 end_at")
    except ValueError as exc:
        return json_response(10001, str(exc), http_status=400)
    rows = _visible_audit_rows(
        g.teacher.id,
        limit=limit,
        event_type=event_type,
        query=query,
        start_at=start_at,
        end_at=end_at,
        actor_id=actor_id,
    )
    return json_response(data=[_audit_data(audit) for audit in rows])


@bp.get("")
@login_required
def list_audit():
    return _list_audit()


@bp.get("/events")
@login_required
def list_audit_events():
    return _list_audit()
