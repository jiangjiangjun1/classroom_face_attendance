from __future__ import annotations

import io
import json

import pytest

from app.audit import write_audit
from app.extensions import db
from app.models import (
    AttendanceAttempt,
    AttendanceIdempotency,
    AttendanceRecord,
    AttendanceTask,
    AuditLog,
    ClassGroup,
    ClassStudent,
    ConsentRecord,
    EnrollmentToken,
    FaceTemplate,
    PrivacyRequest,
    Student,
    Teacher,
    WechatIdentity,
    utcnow,
)
from app.security import hash_password
from app.services.attendance import attendance_rows
from app.services.privacy import revoke_consent_and_delete
from tests.attendance_helpers import (
    bind_student_client,
    configure_attendance_services,
    create_class,
    create_student,
    create_task,
    enroll,
    grant_consent,
    issue_token,
    make_test_image,
)


@pytest.fixture(autouse=True)
def configure_services(app):
    configure_attendance_services(app)


def _bound_enrolled_student(app, logged_in_client, suffix: str = "ONE"):
    class_id = create_class(app, class_code=f"PRIVACY-{suffix}")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no=f"25503{suffix}",
        name=f"隐私学生 {suffix}",
    )
    student_client = bind_student_client(
        app,
        logged_in_client,
        student_id=student_id,
        code=f"privacy-wechat-{suffix}",
    )
    grant_consent(student_client)
    enroll(student_client, make_test_image(f"privacy-face-{suffix}"))
    return class_id, student_id, student_client


def _create_attendance_history(app, student_id: int, class_id: int):
    with app.app_context():
        teacher = db.session.execute(db.select(Teacher)).scalar_one()
        now = utcnow()
        task = AttendanceTask(
            public_id="privacy-history-task",
            class_id=class_id,
            teacher_id=teacher.id,
            course_name="隐私历史课",
            start_at=now,
            end_at=now,
        )
        db.session.add(task)
        db.session.flush()
        attempt = AttendanceAttempt(
            task_id=task.id,
            student_id=student_id,
            attempted_at=now,
            result_status="present",
            request_id="privacy-history-idempotency",
        )
        db.session.add(attempt)
        db.session.flush()
        db.session.add_all(
            [
                AttendanceRecord(
                    task_id=task.id,
                    student_id=student_id,
                    checked_at=now,
                    status="present",
                    source="face_match",
                ),
                AttendanceIdempotency(
                    task_id=task.id,
                    student_id=student_id,
                    idempotency_key="privacy-history-idempotency",
                    state="complete",
                    attempt_id=attempt.id,
                    response_code=0,
                    response_message="签到成功",
                    response_status="present",
                    response_http_status=200,
                    response_duplicate=False,
                    checked_at=now,
                    completed_at=now,
                ),
            ]
        )
        db.session.commit()
        return task.id


def test_revoke_consent_and_delete_anonymizes_without_breaking_history(
    app, logged_in_client
):
    class_id, student_id, _ = _bound_enrolled_student(app, logged_in_client)
    task_id = _create_attendance_history(app, student_id, class_id)

    with app.app_context():
        original = db.session.get(Student, student_id)
        original_no = original.student_no
        original_name = original.name
        template = db.session.execute(
            db.select(FaceTemplate).filter_by(student_id=student_id)
        ).scalar_one()
        encrypted_values = (template.encrypted_blob, template.nonce, template.tag)

    with app.app_context():
        revoke_consent_and_delete(student_id)

    with app.app_context():
        student = db.session.get(Student, student_id)
        assert student.status == "removed"
        assert student.student_no == f"deleted-{student_id}"
        assert student.name == "已删除学生"
        assert db.session.execute(
            db.select(FaceTemplate).filter_by(student_id=student_id)
        ).scalar_one_or_none() is None
        assert db.session.execute(
            db.select(WechatIdentity).filter_by(student_id=student_id)
        ).scalar_one_or_none() is None
        assert db.session.execute(
            db.select(EnrollmentToken).filter_by(student_id=student_id)
        ).scalar_one_or_none() is None
        consents = db.session.execute(
            db.select(ConsentRecord).filter_by(student_id=student_id)
        ).scalars().all()
        assert consents
        assert all(record.revoked_at is not None for record in consents)
        assert db.session.get(AttendanceRecord, 1) is not None
        assert db.session.get(AttendanceIdempotency, 1) is not None
        assert db.session.get(AttendanceTask, task_id) is not None

        audits = db.session.execute(
            db.select(AuditLog).order_by(AuditLog.id)
        ).scalars().all()
        event_types = {audit.event_type for audit in audits}
        assert {
            "privacy.consent_revoked",
            "privacy.templates_deleted",
            "privacy.identity_deleted",
        }.issubset(event_types)
        rendered = " ".join(audit.detail_json or "" for audit in audits)
        assert "embedding" not in rendered.lower()
        assert "base64" not in rendered.lower()
        for encrypted_value in encrypted_values:
            assert encrypted_value not in rendered
        assert original_no not in rendered
        assert original_name not in rendered
        for audit in audits:
            assert audit.request_id
            assert audit.actor_id == str(student_id)


def test_deleted_student_stays_in_past_roster_but_not_future_tasks(
    app, logged_in_client
):
    class_id, student_id, _ = _bound_enrolled_student(
        app, logged_in_client, "ROSTER-LIFECYCLE"
    )
    past_task_id, _ = create_task(
        app, class_id=class_id, course_name="删除前任务"
    )

    with app.app_context():
        revoke_consent_and_delete(student_id)

    future_task_id, _ = create_task(
        app, class_id=class_id, course_name="删除后任务"
    )
    with app.app_context():
        membership = db.session.execute(
            db.select(ClassStudent).filter_by(student_id=student_id)
        ).scalar_one()
        assert membership.is_active is False
        assert membership.inactive_at is not None
        assert [row["student_id"] for row in attendance_rows(past_task_id)] == [
            student_id
        ]
        assert attendance_rows(future_task_id) == []


def test_privacy_request_is_idempotent_and_hides_biometric_plaintext(
    app, logged_in_client
):
    _, student_id, student_client = _bound_enrolled_student(
        app, logged_in_client, "TWO"
    )

    first = student_client.post(
        "/api/v1/privacy/requests",
        json={"reason": "不再使用人脸考勤"},
        headers={"X-Request-ID": "privacy-request-id"},
    )

    assert first.status_code == 200
    first_body = first.get_json()
    first_data = first_body["data"]
    request_id = first_data["id"]
    assert first_data["status"] == "completed"
    assert first_data["request_type"] == "deletion"
    assert first_data["templates_deleted"] == 1
    assert first_data["consent_revoked"] >= 1
    assert first_data["requested_at"].endswith("Z")
    assert first_data["completed_at"].endswith("Z")
    assert first_body["request_id"] == "privacy-request-id"
    assert "embedding" not in json.dumps(first_data).lower()
    assert "base64" not in json.dumps(first_data).lower()

    repeated = student_client.post("/api/v1/privacy/requests", json={})

    assert repeated.status_code == 200
    assert repeated.get_json()["data"]["id"] == request_id
    assert repeated.get_json()["data"]["status"] == "completed"
    with app.app_context():
        assert len(db.session.execute(db.select(PrivacyRequest)).scalars().all()) == 1
        assert len(
            db.session.execute(
                db.select(AuditLog).filter_by(event_type="privacy.templates_deleted")
            ).scalars().all()
        ) == 1
        student = db.session.get(Student, student_id)
        assert student.status == "removed"

    listed = student_client.get("/api/v1/privacy/requests")
    detail = student_client.get(f"/api/v1/privacy/requests/{request_id}")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.get_json()["data"]] == [request_id]
    assert detail.status_code == 200
    assert detail.get_json()["data"]["id"] == request_id


def test_privacy_requests_respect_teacher_class_boundaries(
    app, logged_in_client
):
    _, _, student_client = _bound_enrolled_student(
        app, logged_in_client, "THREE"
    )
    creation = student_client.post("/api/v1/privacy/requests", json={})
    request_id = creation.get_json()["data"]["id"]

    owner_list = logged_in_client.get("/api/v1/privacy/requests")
    owner_detail = logged_in_client.get(f"/api/v1/privacy/requests/{request_id}")
    assert owner_list.status_code == 200
    assert [item["id"] for item in owner_list.get_json()["data"]] == [request_id]
    assert owner_detail.status_code == 200

    with app.app_context():
        other_teacher = Teacher(
            username="privacy-other-teacher",
            password_hash=hash_password("test-password-123"),
            must_change_password=False,
        )
        db.session.add(other_teacher)
        db.session.commit()
        other_teacher_id = other_teacher.id

    other_client = app.test_client()
    with other_client.session_transaction() as session:
        session["teacher_id"] = other_teacher_id
    other_list = other_client.get("/api/v1/privacy/requests")
    other_detail = other_client.get(f"/api/v1/privacy/requests/{request_id}")

    assert other_list.status_code == 200
    assert other_list.get_json()["data"] == []
    assert other_detail.status_code == 404
    assert other_detail.get_json()["code"] == 10004


def test_consent_revoke_deactivates_templates_and_is_audited(
    app, logged_in_client
):
    _, student_id, student_client = _bound_enrolled_student(
        app, logged_in_client, "FOUR"
    )

    response = student_client.post(
        "/api/v1/student/consent/revoke", json={}
    )

    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["consent_revoked"] == 1
    assert data["templates_revoked"] == 1
    assert data["revoked_at"].endswith("Z")
    with app.app_context():
        template = db.session.execute(
            db.select(FaceTemplate).filter_by(student_id=student_id)
        ).scalar_one()
        assert template.status == "revoked"
        assert template.encrypted_blob
        assert db.session.execute(
            db.select(AuditLog).filter_by(event_type="privacy.consent_revoked")
        ).scalar_one()
