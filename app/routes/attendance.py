from __future__ import annotations

from io import BytesIO

from flask import Blueprint, g, request, send_file

from ..audit import write_audit
from ..extensions import db
from ..models import AttendanceTask
from ..exporter import export_attendance
from ..responses import json_response
from ..security import csrf_required, login_required, student_required
from ..services.attendance import (
    AttendanceOperationError,
    adjust_attendance,
    attendance_rows,
    check_in,
    check_in_result_data,
    task_state,
)
from ..models import utcnow


bp = Blueprint("attendance", __name__, url_prefix="/api/v1")


def _owned_task(task_id: int) -> AttendanceTask | None:
    return db.session.execute(
        db.select(AttendanceTask).filter_by(
            id=task_id, teacher_id=g.teacher.id
        )
    ).scalar_one_or_none()


def _task_summary(rows: list[dict]) -> dict:
    statuses = [
        "present",
        "absent",
        "unregistered",
        "consent_missing",
        "template_unavailable",
        "recognition_failed",
        "excused",
        "revoked",
    ]
    summary = {status: 0 for status in statuses}
    for row in rows:
        summary[row["status"]] = summary.get(row["status"], 0) + 1
    return summary


@bp.post("/checkin")
@student_required
def checkin():
    public_id = str(request.form.get("public_id", "")).strip()
    if not public_id:
        return json_response(10001, "public_id 不能为空", http_status=400)
    idempotency_key = str(request.headers.get("Idempotency-Key", "")).strip()
    if not idempotency_key or len(idempotency_key) > 64:
        return json_response(
            10001,
            "Idempotency-Key 必填且不能超过 64 个字符",
            http_status=400,
        )
    upload = request.files.get("image")
    if not upload or not upload.filename:
        return json_response(10001, "请上传打卡照片", http_status=400)
    image_bytes = upload.read()
    if not image_bytes:
        return json_response(10001, "打卡照片不能为空", http_status=400)

    task = db.session.execute(
        db.select(AttendanceTask).filter_by(public_id=public_id)
    ).scalar_one_or_none()
    if task is None:
        return json_response(10004, "任务不存在", http_status=404)

    result = check_in(g.student, task, image_bytes, idempotency_key)
    return json_response(
        code=result.code,
        message=result.message,
        data=check_in_result_data(result),
        http_status=result.http_status,
    )


@bp.get("/tasks/<int:task_id>/attendance")
@login_required
def task_attendance(task_id: int):
    task = _owned_task(task_id)
    if task is None:
        return json_response(10004, "任务不存在", http_status=404)
    rows = attendance_rows(task.id)
    write_audit(
        "attendance.results_viewed",
        str(g.teacher.id),
        "attendance_task",
        str(task.id),
        "success",
        getattr(g, "request_id", None),
        {"row_count": len(rows)},
        actor_type="teacher",
    )
    db.session.commit()
    return json_response(
        data={
            "task": {
                "id": task.id,
                "public_id": task.public_id,
                "course_name": task.course_name,
                "state": task_state(task, utcnow()),
            },
            "rows": rows,
            "total": len(rows),
            "summary": _task_summary(rows),
        }
    )


@bp.post("/tasks/<int:task_id>/students/<int:student_id>/adjust")
@login_required
@csrf_required
def adjust_task_attendance(task_id: int, student_id: int):
    task = _owned_task(task_id)
    if task is None:
        return json_response(10004, "任务不存在", http_status=404)
    payload = request.get_json(silent=True) or {}
    try:
        adjust_attendance(
            task.id,
            student_id,
            str(payload.get("target_status", "")),
            str(payload.get("reason", "")),
            g.teacher.id,
        )
    except AttendanceOperationError as exc:
        return json_response(
            exc.code, exc.message, http_status=exc.http_status
        )
    row = next(
        row
        for row in attendance_rows(task.id)
        if row["student_id"] == student_id
    )
    return json_response(data=row)


@bp.get("/tasks/<int:task_id>/export")
@login_required
def export_task_attendance(task_id: int):
    task = _owned_task(task_id)
    if task is None:
        return json_response(10004, "任务不存在", http_status=404)
    payload = export_attendance(task.id)
    write_audit(
        "attendance.exported",
        str(g.teacher.id),
        "attendance_task",
        str(task.id),
        "success",
        getattr(g, "request_id", None),
        {"format": "xlsx"},
        actor_type="teacher",
    )
    db.session.commit()
    return send_file(
        BytesIO(payload),
        mimetype=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
        as_attachment=True,
        download_name=f"考勤_{task.id}_{task.public_id}.xlsx",
    )
