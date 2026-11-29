from __future__ import annotations

import secrets
from datetime import datetime, timezone

from flask import Blueprint, g, request

from ..audit import write_audit
from ..extensions import db
from ..models import AttendanceTask, ClassGroup, ClassStudent, utcnow
from ..responses import json_response
from ..security import csrf_required, login_required, student_required
from ..services.attendance import attendance_status, task_state
from ..services.time import utc_isoformat


bp = Blueprint("tasks", __name__, url_prefix="/api/v1/tasks")


def _parse_datetime(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} 不能为空")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} 格式无效") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} 必须包含时区")
    parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _qr_payload(public_id: str) -> dict:
    return {
        "public_id": public_id,
        "checkin_path": f"/checkin/{public_id}",
    }


def _task_data(task: AttendanceTask, now: datetime | None = None) -> dict:
    current = now or utcnow()
    return {
        "id": task.id,
        "public_id": task.public_id,
        "class_id": task.class_id,
        "teacher_id": task.teacher_id,
        "course_name": task.course_name,
        "start_at": utc_isoformat(task.start_at),
        "end_at": utc_isoformat(task.end_at),
        "state": task_state(task, current),
        "qr_payload": _qr_payload(task.public_id),
    }


def _lifecycle_task(task_id: int) -> AttendanceTask | None:
    return db.session.execute(
        db.select(AttendanceTask).filter_by(
            id=task_id, teacher_id=g.teacher.id
        )
    ).scalar_one_or_none()


def _lifecycle_reason() -> str | None:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return None
    reason = payload.get("reason")
    if not isinstance(reason, str):
        return None
    normalized = reason.strip()
    if not normalized or len(normalized) > 120:
        return None
    return normalized


@bp.get("")
@login_required
def list_tasks():
    now = utcnow()
    tasks = db.session.execute(
        db.select(AttendanceTask)
        .filter_by(teacher_id=g.teacher.id)
        .order_by(AttendanceTask.start_at.desc(), AttendanceTask.id.desc())
    ).scalars()
    return json_response(data=[_task_data(task, now) for task in tasks])


@bp.post("")
@login_required
@csrf_required
def create_task():
    payload = request.get_json(silent=True) or {}
    try:
        class_id = int(payload.get("class_id"))
    except (TypeError, ValueError):
        return json_response(10001, "class_id 必须是整数", http_status=400)
    course_name = str(payload.get("course_name", "")).strip()
    if not course_name or len(course_name) > 120:
        return json_response(
            10001, "course_name 不能为空且不能超过 120 个字符", http_status=400
        )
    try:
        start_at = _parse_datetime(payload.get("start_at"), "start_at")
        end_at = _parse_datetime(payload.get("end_at"), "end_at")
    except ValueError as exc:
        return json_response(10001, str(exc), http_status=400)
    if start_at >= end_at:
        return json_response(10001, "start_at 必须早于 end_at", http_status=400)

    class_group = db.session.execute(
        db.select(ClassGroup).filter_by(
            id=class_id,
            teacher_id=g.teacher.id,
            is_active=True,
        )
    ).scalar_one_or_none()
    if not class_group:
        return json_response(10004, "班级不存在", http_status=404)

    public_id = secrets.token_urlsafe(24)
    task = AttendanceTask(
        public_id=public_id,
        class_id=class_group.id,
        teacher_id=g.teacher.id,
        course_name=course_name,
        start_at=start_at,
        end_at=end_at,
    )
    db.session.add(task)
    db.session.commit()
    return json_response(data=_task_data(task))


@bp.post("/<int:task_id>/end")
@login_required
@csrf_required
def end_task(task_id: int):
    task = _lifecycle_task(task_id)
    if task is None:
        return json_response(10004, "任务不存在", http_status=404)
    reason = _lifecycle_reason()
    if reason is None:
        return json_response(
            10001, "结束任务必须填写原因且不超过 120 字", http_status=400
        )
    if task.cancelled_at is not None:
        return json_response(20003, "任务已取消", http_status=409)
    if task.closed_at is None:
        task.closed_at = utcnow()
        write_audit(
            "attendance.task_ended",
            str(g.teacher.id),
            "attendance_task",
            str(task.id),
            "success",
            getattr(g, "request_id", None),
            {"reason": reason},
            actor_type="teacher",
        )
        db.session.commit()
    return json_response(data=_task_data(task))


@bp.post("/<int:task_id>/cancel")
@login_required
@csrf_required
def cancel_task(task_id: int):
    task = _lifecycle_task(task_id)
    if task is None:
        return json_response(10004, "任务不存在", http_status=404)
    reason = _lifecycle_reason()
    if reason is None:
        return json_response(
            10001, "取消任务必须填写原因且不超过 120 字", http_status=400
        )
    if task.cancelled_at is not None:
        return json_response(20003, "任务已取消", http_status=409)
    task.cancelled_at = utcnow()
    write_audit(
        "attendance.task_cancelled",
        str(g.teacher.id),
        "attendance_task",
        str(task.id),
        "success",
        getattr(g, "request_id", None),
        {"reason": reason},
        actor_type="teacher",
    )
    db.session.commit()
    return json_response(data=_task_data(task))


@bp.get("/<string:public_id>")
@student_required
def public_task(public_id: str):
    task = db.session.execute(
        db.select(AttendanceTask).filter_by(public_id=public_id)
    ).scalar_one_or_none()
    if not task:
        return json_response(10004, "任务不存在", http_status=404)

    roster_link = db.session.execute(
        db.select(ClassStudent).filter_by(
            class_id=task.class_id,
            student_id=g.student.id,
            is_active=True,
        )
    ).scalar_one_or_none()
    now = utcnow()
    state = task_state(task, now)
    data = _task_data(task, now)
    my_status = "not_in_roster"
    if roster_link:
        my_status = attendance_status(task.id, g.student.id) or "absent"
    data.update(
        {
            "class_name": task.class_group.name,
            "can_check_in": bool(roster_link)
            and state == "open"
            and my_status in {"absent", "recognition_failed"},
            "remaining_seconds": max(
                0, int((task.end_at - now).total_seconds())
            ),
            "my_status": my_status,
        }
    )
    return json_response(data=data)
