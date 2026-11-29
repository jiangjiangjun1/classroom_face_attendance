from __future__ import annotations

import json
from datetime import timedelta
from functools import wraps
from io import BytesIO
from zoneinfo import ZoneInfo

import qrcode
import qrcode.image.svg
from flask import (
    Blueprint,
    Response,
    abort,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from .extensions import db
from .models import AttendanceTask, ClassGroup, Teacher, utcnow
from .security import get_csrf_token
from .services.attendance import attendance_rows, task_state


bp = Blueprint("web", __name__, url_prefix="/admin")


def _teacher() -> Teacher | None:
    teacher_id = session.get("teacher_id")
    teacher = db.session.get(Teacher, teacher_id) if teacher_id else None
    return teacher if teacher and teacher.is_active else None


def web_login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        teacher = _teacher()
        if teacher is None:
            if session.get("teacher_id") is not None:
                session.clear()
            return redirect(url_for("web.login"))
        if (
            teacher.must_change_password
            and request.endpoint != "web.change_password"
        ):
            return redirect(url_for("web.change_password"))
        g.teacher = teacher
        return view(*args, **kwargs)

    return wrapped


@bp.context_processor
def inject_web_context():
    return {
        "csrf_token": get_csrf_token(),
        "current_teacher": getattr(g, "teacher", None) or _teacher(),
    }


@bp.after_request
def prevent_web_page_caching(response):
    response.headers["Cache-Control"] = "no-store"
    return response


def _dashboard_snapshot(teacher_id: int) -> dict:
    tasks = (
        db.session.execute(
            db.select(AttendanceTask)
            .filter_by(teacher_id=teacher_id)
            .order_by(AttendanceTask.start_at.desc())
        )
        .scalars()
        .all()
    )
    now = utcnow()
    week_start = now - timedelta(days=7)
    week_tasks = [
        task for task in tasks if week_start <= task.start_at <= now
    ]
    week_rows = {task.id: attendance_rows(task.id) for task in week_tasks}
    recent = tasks[:6]
    recent_rows = {
        task.id: week_rows.get(task.id) or attendance_rows(task.id)
        for task in recent
    }
    all_week_rows = [row for rows in week_rows.values() for row in rows]
    return {
        "metrics": {
            "task_count": len(week_tasks),
            "student_count": len(
                {row["student_id"] for row in all_week_rows}
            ),
            "recognition_failed": sum(
                row["status"] == "recognition_failed"
                for row in all_week_rows
            ),
            "unregistered": sum(
                row["status"]
                in {"unregistered", "consent_missing", "template_unavailable"}
                for row in all_week_rows
            ),
        },
        "recent": [
            {
                "task": task,
                "state": task_state(task, now),
                "rows": recent_rows[task.id],
            }
            for task in recent
        ],
    }


def _teacher_classes(teacher_id: int) -> list[ClassGroup]:
    return (
        db.session.execute(
            db.select(ClassGroup)
            .filter_by(teacher_id=teacher_id, is_active=True)
            .order_by(ClassGroup.created_at.desc())
        )
        .scalars()
        .all()
    )


def _owned_task(teacher_id: int, task_id: int) -> AttendanceTask:
    task = db.session.execute(
        db.select(AttendanceTask).filter_by(
            id=task_id,
            teacher_id=teacher_id,
        )
    ).scalar_one_or_none()
    if task is None:
        abort(404)
    return task


def _display_time(value) -> str:
    utc_value = (
        value.replace(tzinfo=ZoneInfo("UTC"))
        if value.tzinfo is None
        else value.astimezone(ZoneInfo("UTC"))
    )
    return utc_value.astimezone(ZoneInfo("Asia/Shanghai")).strftime(
        "%Y-%m-%d %H:%M"
    )


@bp.get("/", strict_slashes=False)
@web_login_required
def dashboard():
    return render_template(
        "admin/dashboard.html",
        active_page="dashboard",
        display_time=_display_time,
        **_dashboard_snapshot(g.teacher.id),
    )


@bp.get("/tasks", strict_slashes=False)
@web_login_required
def tasks_index():
    now = utcnow()
    tasks = (
        db.session.execute(
            db.select(AttendanceTask)
            .filter_by(teacher_id=g.teacher.id)
            .order_by(
                AttendanceTask.start_at.desc(),
                AttendanceTask.id.desc(),
            )
        )
        .scalars()
        .all()
    )
    return render_template(
        "admin/task_index.html",
        active_page="tasks",
        task_items=[
            {"task": task, "state": task_state(task, now)}
            for task in tasks
        ],
        display_time=_display_time,
    )


@bp.get("/classes")
@web_login_required
def classes_page():
    classes = _teacher_classes(g.teacher.id)
    try:
        selected_class_id = int(request.args.get("class_id", ""))
    except (TypeError, ValueError):
        selected_class_id = None
    if selected_class_id not in {item.id for item in classes}:
        selected_class_id = classes[0].id if classes else None
    return render_template(
        "admin/classes.html",
        active_page="classes",
        classes=classes,
        selected_class_id=selected_class_id,
    )


@bp.get("/classes/import")
@web_login_required
def import_roster_page():
    classes = _teacher_classes(g.teacher.id)
    selected_class_id = request.args.get("class_id", type=int)
    available_ids = {item.id for item in classes}
    if selected_class_id not in available_ids:
        selected_class_id = None
    if "class_id" not in request.args and classes:
        selected_class_id = classes[0].id
    return render_template(
        "admin/import_roster.html",
        active_page="classes",
        classes=classes,
        selected_class_id=selected_class_id,
    )


@bp.get("/tasks/new")
@web_login_required
def task_new_page():
    return render_template(
        "admin/task_new.html",
        active_page="tasks",
        classes=_teacher_classes(g.teacher.id),
    )


@bp.get("/tasks/<int:task_id>")
@web_login_required
def task_detail_page(task_id: int):
    task = _owned_task(g.teacher.id, task_id)
    return render_template(
        "admin/task_detail.html",
        active_page="tasks",
        task=task,
        state=task_state(task, utcnow()),
        start_display=_display_time(task.start_at),
        end_display=_display_time(task.end_at),
    )


@bp.get("/tasks/<int:task_id>/qrcode")
@web_login_required
def task_qrcode(task_id: int):
    task = _owned_task(g.teacher.id, task_id)
    payload = json.dumps(
        {
            "public_id": task.public_id,
            "checkin_path": f"/checkin/{task.public_id}",
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    buffer = BytesIO()
    image = qrcode.make(
        payload,
        image_factory=qrcode.image.svg.SvgPathImage,
    )
    image.save(buffer)
    return Response(buffer.getvalue(), mimetype="image/svg+xml")


@bp.get("/audit")
@web_login_required
def audit_page():
    return render_template("admin/audit.html", active_page="audit")


@bp.get("/login")
def login():
    return render_template("admin/login.html")


@bp.get("/change-password")
@web_login_required
def change_password():
    return render_template(
        "admin/change_password.html",
        active_page="change-password",
    )
