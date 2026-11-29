from __future__ import annotations

from functools import wraps

from flask import Blueprint, g, redirect, render_template, request, session, url_for

from .extensions import db
from .models import Teacher
from .security import get_csrf_token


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


@bp.get("/", strict_slashes=False)
@web_login_required
def dashboard():
    return render_template("admin/base.html", active_page="dashboard")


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
