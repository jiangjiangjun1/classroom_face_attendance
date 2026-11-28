from __future__ import annotations

import json
import re

from app.audit import write_audit
from app.extensions import db
from app.models import (
    AttendanceTask,
    AuditLog,
    ClassGroup,
    ClassStudent,
    Student,
    Teacher,
    utcnow,
)
from app.security import hash_password
from tests.attendance_helpers import (
    bind_student_client,
    configure_attendance_services,
    create_class,
    create_student,
    create_task,
    enroll,
    grant_consent,
    make_test_image,
)


def test_write_audit_recursively_redacts_sensitive_detail(app):
    with app.app_context():
        audit = write_audit(
            "privacy.test",
            "student:1",
            "student",
            "1",
            "success",
            "request-123",
            {
                "reason": "student requested deletion",
                "password": "server-password",
                "nested": {
                    "cookie": "session=cookie-value",
                    "raw_image": "data:image/png;base64,AAAA",
                    "access_token": "token-value",
                },
                "features": [0.1] * 128,
                "request_body": b"raw-image-bytes",
                "items": [
                    {"authorization": "Bearer secret-value"},
                    "safe note",
                ],
            },
            actor_type="student",
        )
        db.session.commit()
        stored = json.loads(audit.detail_json)

    assert stored["reason"] == "student requested deletion"
    assert stored["password"] == "[REDACTED]"
    assert stored["nested"]["cookie"] == "[REDACTED]"
    assert stored["nested"]["raw_image"] == "[REDACTED]"
    assert stored["nested"]["access_token"] == "[REDACTED]"
    assert stored["features"] == "[REDACTED]"
    assert stored["request_body"] == "[REDACTED]"
    assert stored["items"][0]["authorization"] == "[REDACTED]"
    assert stored["items"][1] == "safe note"
    rendered = audit.detail_json
    for secret in (
        "server-password",
        "cookie-value",
        "token-value",
        "raw-image-bytes",
        "0.1",
    ):
        assert secret not in rendered


def _create_teacher(app, username: str) -> int:
    with app.app_context():
        teacher = Teacher(
            username=username,
            password_hash=hash_password("test-password-123"),
            must_change_password=False,
        )
        db.session.add(teacher)
        db.session.commit()
        return teacher.id


def _add_scoped_audit(
    app,
    *,
    teacher_id: int,
    suffix: str,
    detail: dict | None = None,
) -> tuple[int, int]:
    with app.app_context():
        class_group = ClassGroup(
            class_code=f"AUDIT-CLASS-{suffix}",
            name=f"审计班级 {suffix}",
            teacher_id=teacher_id,
        )
        student = Student(
            student_no=f"AUDIT-STUDENT-{suffix}",
            name=f"审计学生 {suffix}",
        )
        db.session.add_all([class_group, student])
        db.session.flush()
        db.session.add(
            ClassStudent(class_id=class_group.id, student_id=student.id)
        )
        task = AttendanceTask(
            public_id=f"audit-task-{suffix}",
            class_id=class_group.id,
            teacher_id=teacher_id,
            course_name="审计课程",
            start_at=utcnow(),
            end_at=utcnow(),
        )
        db.session.add(task)
        db.session.flush()
        audit = write_audit(
            "attendance.checkin",
            f"student:{student.id}",
            "attendance_task",
            str(task.id),
            "success",
            f"audit-request-{suffix}",
            detail or {"reason": f"scope {suffix}"},
            actor_type="student",
        )
        db.session.commit()
        return task.id, audit.id


def test_audit_routes_are_teacher_scoped_and_sanitize_legacy_detail(
    app, logged_in_client
):
    with app.app_context():
        owner = db.session.execute(
            db.select(Teacher).filter_by(username="teacher")
        ).scalar_one()
        owner_id = owner.id
    other_teacher_id = _create_teacher(app, "other-teacher")
    own_task_id, own_audit_id = _add_scoped_audit(
        app, teacher_id=owner_id, suffix="OWN"
    )
    other_task_id, other_audit_id = _add_scoped_audit(
        app, teacher_id=other_teacher_id, suffix="OTHER"
    )

    with app.app_context():
        legacy = AuditLog(
            event_type="legacy.biometric",
            actor_type="student",
            actor_id="legacy-student",
            resource_type="attendance_task",
            resource_id=str(own_task_id),
            result="success",
            request_id="legacy-request",
            detail_json=json.dumps(
                {
                    "embedding": [0.25] * 128,
                    "image": "data:image/jpeg;base64,LEGACY-IMAGE",
                    "nested": {"token": "LEGACY-TOKEN"},
                }
            ),
            created_at=utcnow(),
        )
        db.session.add(legacy)
        db.session.commit()
        legacy_id = legacy.id

    for endpoint in ("/api/v1/audit", "/api/v1/audit/events"):
        response = logged_in_client.get(endpoint)

        assert response.status_code == 200
        body = response.get_json()
        identifiers = {item["id"] for item in body["data"]}
        assert own_audit_id in identifiers
        assert legacy_id in identifiers
        assert other_audit_id not in identifiers
        assert other_task_id not in {
            int(item["resource_id"])
            for item in body["data"]
            if item["resource_type"] == "attendance_task"
        }
        rendered = json.dumps(body, ensure_ascii=False)
        for secret in (
            "LEGACY-IMAGE",
            "LEGACY-TOKEN",
            "0.25",
            "data:image",
        ):
            assert secret not in rendered
        for item in body["data"]:
            assert item["created_at"].endswith("Z")


def test_request_id_is_validated_and_logs_exclude_query_and_body(
    client, caplog
):
    caplog.set_level("INFO")
    response = client.get(
        "/api/v1/health?token=query-secret",
        headers={
            "X-Request-ID": "client/request id",
            "Authorization": "Bearer header-secret",
        },
    )

    request_id = response.headers["X-Request-ID"]
    assert re.fullmatch(r"[A-Za-z0-9._-]{1,64}", request_id)
    assert request_id != "client/request id"
    assert response.get_json()["request_id"] == request_id
    assert "query-secret" not in caplog.text
    assert "header-secret" not in caplog.text
    assert "GET /api/v1/health" in caplog.text
    assert request_id in caplog.text

    oversized = client.get(
        "/api/v1/health",
        headers={"X-Request-ID": "r" * 80},
    )
    assert oversized.headers["X-Request-ID"] != "r" * 80
    assert len(oversized.headers["X-Request-ID"]) <= 64


def test_required_sensitive_operations_are_audited_without_biometrics(
    app, logged_in_client
):
    configure_attendance_services(app)
    class_id = create_class(app, class_code="AUDIT-EVENTS")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="AUDIT-EVENTS-1",
        name="审计覆盖学生",
    )
    student_client = bind_student_client(
        app,
        logged_in_client,
        student_id=student_id,
        code="audit-events-student",
    )
    grant_consent(student_client)
    enroll(student_client, make_test_image("audit enrollment"))
    task_id, _ = create_task(app, class_id=class_id, course_name="审计课")

    long_request_id = "correlate-" + ("x" * 80)
    token_response = logged_in_client.post(
        "/api/v1/enrollment-tokens",
        json={"student_id": student_id},
        headers={
            **logged_in_client.csrf_headers,
            "X-Request-ID": long_request_id,
        },
    )
    assert token_response.status_code == 200
    effective_request_id = token_response.headers["X-Request-ID"]
    assert effective_request_id != long_request_id
    assert len(effective_request_id) <= 64

    results = logged_in_client.get(f"/api/v1/tasks/{task_id}/attendance")
    export = logged_in_client.get(f"/api/v1/tasks/{task_id}/export")
    assert results.status_code == 200
    assert export.status_code == 200

    with app.app_context():
        audits = db.session.execute(
            db.select(AuditLog).order_by(AuditLog.id)
        ).scalars().all()
        by_event = {}
        for audit in audits:
            by_event.setdefault(audit.event_type, []).append(audit)
        expected = {
            "privacy.consent_granted",
            "faces.template_activated",
            "enrollment.token_issued",
            "attendance.results_viewed",
            "attendance.exported",
        }
        assert expected.issubset(by_event)
        issuance = by_event["enrollment.token_issued"][-1]
        assert issuance.request_id == effective_request_id
        assert len(issuance.request_id) <= 64
        rendered = " ".join(audit.detail_json or "" for audit in audits)
        raw_token = token_response.get_json()["data"]["token"]
        assert raw_token not in rendered
        assert "embedding" not in rendered.lower()
        assert "base64" not in rendered.lower()
