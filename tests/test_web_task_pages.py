from __future__ import annotations

import pytest

from app.extensions import db
from app.models import Teacher
from tests.attendance_helpers import create_class, create_task


def test_task_new_page_contains_required_fields(logged_in_client):
    response = logged_in_client.get("/admin/tasks/new")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    for field_id in ("class_id", "course_name", "start_at", "end_at"):
        assert f'id="{field_id}"' in body
    assert 'id="task-preview"' in body
    assert "/static/admin/tasks.js" in body


def test_tasks_root_redirects_to_dashboard(logged_in_client):
    response = logged_in_client.get("/admin/tasks")

    assert response.status_code == 302
    assert response.headers["Location"] == "/admin"


def test_dashboard_links_to_task_detail_and_task_creation(
    app, logged_in_client
):
    class_id = create_class(app, class_code="WEB-DASH-TASK-LINK")
    task_id, _ = create_task(app, class_id=class_id)

    response = logged_in_client.get("/admin")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert f'href="/admin/tasks/{task_id}"' in body
    assert 'href="/admin/tasks/new"' in body


def test_task_detail_and_correction_dialog_render(app, logged_in_client):
    class_id = create_class(app, class_code="WEB-DETAIL")
    task_id, public_id = create_task(app, class_id=class_id)

    response = logged_in_client.get(f"/admin/tasks/{task_id}")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'id="attendance-results"' in body
    assert 'id="correction-dialog"' in body
    assert "导出 Excel" in body
    assert f'data-task-id="{task_id}"' in body
    assert public_id in body
    assert "/static/admin/tasks.js" in body


def test_qr_route_returns_svg_for_owned_task(app, logged_in_client):
    class_id = create_class(app, class_code="WEB-QR")
    task_id, _ = create_task(app, class_id=class_id)

    response = logged_in_client.get(f"/admin/tasks/{task_id}/qrcode")

    assert response.status_code == 200
    assert response.mimetype == "image/svg+xml"
    assert b"<svg" in response.data


@pytest.mark.parametrize(
    "path",
    [
        "/admin/tasks",
        "/admin/tasks/new",
        "/admin/tasks/1",
        "/admin/tasks/1/qrcode",
    ],
)
def test_task_pages_redirect_anonymous_users(client, path):
    response = client.get(path)

    assert response.status_code == 302
    assert response.headers["Location"] == "/admin/login"


@pytest.mark.parametrize("path_suffix", ["", "/qrcode"])
def test_task_pages_reject_task_owned_by_another_teacher(
    app, logged_in_client, path_suffix
):
    with app.app_context():
        other = Teacher(username="web-task-other", password_hash="not-used")
        db.session.add(other)
        db.session.commit()
        other_id = other.id
    class_id = create_class(
        app, class_code="WEB-TASK-OTHER", teacher_id=other_id
    )
    task_id, _ = create_task(
        app, class_id=class_id, teacher_id=other_id
    )

    response = logged_in_client.get(
        f"/admin/tasks/{task_id}{path_suffix}"
    )

    assert response.status_code == 404


def test_task_module_uses_existing_task_apis_and_safe_result_fields(client):
    response = client.get("/static/admin/tasks.js")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    for fragment in (
        '"/api/v1/tasks"',
        "/attendance",
        "/students/${studentId}/adjust",
        "/end",
        "/cancel",
        "/export",
        "target_status",
        "reason",
        "task-loading",
        "task-empty",
        "task-error",
    ):
        assert fragment in body
    for forbidden in (
        "encrypted_blob",
        "embedding",
        "similarity",
        "threshold",
        "image contents",
    ):
        assert forbidden not in body.lower()


def test_task_detail_exposes_only_supported_correction_statuses(
    app, logged_in_client
):
    class_id = create_class(app, class_code="WEB-CORRECTION-STATUSES")
    task_id, _ = create_task(app, class_id=class_id)

    body = logged_in_client.get(
        f"/admin/tasks/{task_id}"
    ).get_data(as_text=True)

    for status in ("present", "absent", "excused", "revoked"):
        assert f'value="{status}"' in body
    assert 'maxlength="120"' in body
    assert 'id="lifecycle-dialog"' in body
    assert "结束任务" in body
    assert "取消任务" in body


def test_correction_success_message_requires_result_reload(client):
    response = client.get("/static/admin/tasks.js")
    body = response.get_data(as_text=True)
    correction_handler = body.split(
        "correctionForm?.addEventListener", maxsplit=1
    )[1].split("function openLifecycleDialog", maxsplit=1)[0]

    assert response.status_code == 200
    assert "const reloaded = await loadResults();" in correction_handler
    assert "if (reloaded) {" in correction_handler
    assert (
        correction_handler.index("if (reloaded) {")
        < correction_handler.index("setActionMessage")
    )
    assert "await loadResults();\n      setActionMessage" not in (
        correction_handler
    )
