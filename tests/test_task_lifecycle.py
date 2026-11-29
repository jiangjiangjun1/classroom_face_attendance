from __future__ import annotations

import io
import json
from datetime import datetime, timedelta

import pytest

import app.services.attendance as attendance_module
from app.extensions import db
from app.models import AttendanceRecord, AttendanceTask, AuditLog, Teacher, utcnow
from app.services.attendance import task_state
from tests.attendance_helpers import (
    bind_student_client,
    configure_attendance_services,
    create_class,
    create_student,
    create_task,
    make_test_image,
)


def test_teacher_can_end_owned_task_and_state_is_closed(
    app, logged_in_client
):
    class_id = create_class(app, class_code="WEB-END")
    task_id, _ = create_task(app, class_id=class_id)

    response = logged_in_client.post(
        f"/api/v1/tasks/{task_id}/end",
        json={"reason": "课堂提前结束"},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 200
    assert response.get_json()["data"]["state"] == "closed"
    with app.app_context():
        task = db.session.get(AttendanceTask, task_id)
        assert task.closed_at is not None
        assert task_state(task, utcnow()) == "closed"
        audit = db.session.execute(
            db.select(AuditLog).filter_by(
                event_type="attendance.task_ended"
            )
        ).scalar_one()
        assert audit.resource_id == str(task_id)
        assert audit.actor_type == "teacher"
        assert json.loads(audit.detail_json) == {"reason": "课堂提前结束"}


def test_teacher_can_cancel_owned_task_and_state_is_cancelled(
    app, logged_in_client
):
    class_id = create_class(app, class_code="WEB-CANCEL-OWNED")
    task_id, _ = create_task(app, class_id=class_id)

    response = logged_in_client.post(
        f"/api/v1/tasks/{task_id}/cancel",
        json={"reason": "课程取消"},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 200
    assert response.get_json()["data"]["state"] == "cancelled"
    with app.app_context():
        task = db.session.get(AttendanceTask, task_id)
        assert task.cancelled_at is not None
        assert task_state(task, utcnow()) == "cancelled"
        audit = db.session.execute(
            db.select(AuditLog).filter_by(
                event_type="attendance.task_cancelled"
            )
        ).scalar_one()
        assert audit.resource_id == str(task_id)
        assert audit.actor_type == "teacher"
        assert json.loads(audit.detail_json) == {"reason": "课程取消"}


def test_cancelled_task_cannot_be_ended_again(app, logged_in_client):
    class_id = create_class(app, class_code="WEB-CANCEL")
    task_id, _ = create_task(app, class_id=class_id)

    first = logged_in_client.post(
        f"/api/v1/tasks/{task_id}/cancel",
        json={"reason": "课程取消"},
        headers=logged_in_client.csrf_headers,
    )
    second = logged_in_client.post(
        f"/api/v1/tasks/{task_id}/end",
        json={"reason": "重复结束"},
        headers=logged_in_client.csrf_headers,
    )

    assert first.status_code == 200
    assert second.status_code == 409
    assert second.get_json()["code"] == 20003
    with app.app_context():
        task = db.session.get(AttendanceTask, task_id)
        assert task.closed_at is None
        audits = db.session.execute(db.select(AuditLog)).scalars().all()
        assert [audit.event_type for audit in audits] == [
            "attendance.task_cancelled"
        ]


def test_task_state_prefers_cancelled_then_explicit_closed():
    start = datetime(2026, 11, 29, 9, 0)
    end = datetime(2026, 11, 29, 9, 15)
    task = AttendanceTask(
        public_id="lifecycle-precedence",
        class_id=1,
        teacher_id=1,
        course_name="状态优先级",
        start_at=start,
        end_at=end,
    )

    task.closed_at = start - timedelta(minutes=1)
    assert task_state(task, start - timedelta(minutes=2)) == "closed"

    task.cancelled_at = start - timedelta(minutes=1)
    assert task_state(task, start) == "cancelled"


def test_lifecycle_actions_reject_task_owned_by_another_teacher(
    app, logged_in_client
):
    with app.app_context():
        other = Teacher(username="lifecycle-other", password_hash="not-used")
        db.session.add(other)
        db.session.commit()
        other_teacher_id = other.id
    class_id = create_class(
        app, class_code="WEB-OTHER", teacher_id=other_teacher_id
    )
    task_id, _ = create_task(
        app, class_id=class_id, teacher_id=other_teacher_id
    )

    end_response = logged_in_client.post(
        f"/api/v1/tasks/{task_id}/end",
        json={"reason": "越权结束"},
        headers=logged_in_client.csrf_headers,
    )
    cancel_response = logged_in_client.post(
        f"/api/v1/tasks/{task_id}/cancel",
        json={"reason": "越权取消"},
        headers=logged_in_client.csrf_headers,
    )

    assert end_response.status_code == 404
    assert end_response.get_json()["code"] == 10004
    assert cancel_response.status_code == 404
    assert cancel_response.get_json()["code"] == 10004
    with app.app_context():
        task = db.session.get(AttendanceTask, task_id)
        assert task.closed_at is None
        assert task.cancelled_at is None
        assert db.session.execute(db.select(AuditLog)).all() == []


@pytest.mark.parametrize("action", ["end", "cancel"])
def test_lifecycle_actions_require_csrf(app, logged_in_client, action):
    class_id = create_class(app, class_code=f"WEB-CSRF-{action}")
    task_id, _ = create_task(app, class_id=class_id)

    response = logged_in_client.post(
        f"/api/v1/tasks/{task_id}/{action}",
        json={"reason": "缺少 CSRF"},
    )

    assert response.status_code == 403
    assert response.get_json()["code"] == 10003
    with app.app_context():
        task = db.session.get(AttendanceTask, task_id)
        assert task.closed_at is None
        assert task.cancelled_at is None
        assert db.session.execute(db.select(AuditLog)).all() == []


@pytest.mark.parametrize("action", ["end", "cancel"])
@pytest.mark.parametrize("reason", ["", "   ", "长" * 121])
def test_lifecycle_actions_validate_reason(
    app, logged_in_client, action, reason
):
    class_id = create_class(app, class_code=f"WEB-REASON-{action}-{len(reason)}")
    task_id, _ = create_task(app, class_id=class_id)

    response = logged_in_client.post(
        f"/api/v1/tasks/{task_id}/{action}",
        json={"reason": reason},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 400
    assert response.get_json()["code"] == 10001
    with app.app_context():
        task = db.session.get(AttendanceTask, task_id)
        assert task.closed_at is None
        assert task.cancelled_at is None
        assert db.session.execute(db.select(AuditLog)).all() == []


@pytest.mark.parametrize("action", ["end", "cancel"])
@pytest.mark.parametrize(
    "payload",
    [
        "null",
        "[]",
        '"not-an-object"',
        '{"reason": null}',
        '{"reason": 42}',
    ],
)
def test_lifecycle_actions_reject_malformed_json_payloads(
    app, logged_in_client, action, payload
):
    class_id = create_class(app, class_code=f"WEB-MALFORMED-{action}")
    task_id, _ = create_task(app, class_id=class_id)

    response = logged_in_client.post(
        f"/api/v1/tasks/{task_id}/{action}",
        data=payload,
        content_type="application/json",
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 400
    assert response.get_json()["code"] == 10001
    with app.app_context():
        task = db.session.get(AttendanceTask, task_id)
        assert task.closed_at is None
        assert task.cancelled_at is None
        assert db.session.execute(db.select(AuditLog)).all() == []


def test_explicitly_closed_task_rejects_checkin_before_face_processing(
    app, logged_in_client, monkeypatch
):
    configure_attendance_services(app)
    class_id = create_class(app, class_code="WEB-CLOSED-CHECKIN")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="CLOSED-1",
        name="已结束打卡学生",
    )
    task_id, public_id = create_task(app, class_id=class_id)
    ended = logged_in_client.post(
        f"/api/v1/tasks/{task_id}/end",
        json={"reason": "课堂提前结束"},
        headers=logged_in_client.csrf_headers,
    )
    assert ended.status_code == 200

    student_client = bind_student_client(
        app,
        logged_in_client,
        student_id=student_id,
        code="closed-checkin-student",
    )

    def unexpected_face_processing(*args, **kwargs):
        raise AssertionError("closed task reached face processing")

    monkeypatch.setattr(
        attendance_module, "validate_image_bytes", unexpected_face_processing
    )
    response = student_client.post(
        "/api/v1/checkin",
        data={
            "public_id": public_id,
            "image": (
                io.BytesIO(make_test_image("closed check-in")),
                "checkin.png",
            ),
        },
        headers={"Idempotency-Key": "closed-task-checkin"},
        content_type="multipart/form-data",
    )

    assert response.status_code == 409
    assert response.get_json()["code"] == 20002
    assert response.get_json()["data"]["status"] == "closed"
    with app.app_context():
        assert db.session.execute(db.select(AttendanceRecord)).all() == []
