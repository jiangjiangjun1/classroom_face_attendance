from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import event

from app.extensions import db
from app.models import (
    AttendanceAttempt,
    AttendanceRecord,
    AttendanceTask,
    AuditLog,
    ClassGroup,
    ClassStudent,
    ConsentRecord,
    ManualAdjustment,
    Student,
    Teacher,
    utcnow,
)
from app.security import hash_password
from app.services.attendance import (
    AttendanceOperationError,
    adjust_attendance,
    attendance_rows,
)
from tests.attendance_helpers import (
    configure_attendance_services,
    create_class,
    create_encrypted_template,
    create_student,
    create_task,
)


STATUSES = [
    "present",
    "absent",
    "unregistered",
    "consent_missing",
    "template_unavailable",
    "recognition_failed",
    "excused",
    "revoked",
]


def _grant_current_consent(app, student_id: int) -> None:
    with app.app_context():
        db.session.add(
            ConsentRecord(
                student_id=student_id,
                notice_version="2026-11-28-v1",
                granted_at=utcnow(),
            )
        )
        db.session.commit()


def _add_record(app, *, task_id: int, student_id: int) -> None:
    with app.app_context():
        db.session.add(
            AttendanceRecord(
                task_id=task_id,
                student_id=student_id,
                checked_at=utcnow() - timedelta(seconds=5),
                similarity=0.94,
                model_version="mock-v1",
                status="present",
                source="face_match",
            )
        )
        db.session.commit()


def _add_failed_attempt(app, *, task_id: int, student_id: int) -> None:
    with app.app_context():
        db.session.add(
            AttendanceAttempt(
                task_id=task_id,
                student_id=student_id,
                attempted_at=utcnow() - timedelta(seconds=3),
                result_status="recognition_failed",
                error_code=30005,
                similarity=0.2,
                request_id="failed-attempt-request",
            )
        )
        db.session.commit()


def _add_adjustment(
    app,
    *,
    task_id: int,
    student_id: int,
    old_status: str,
    new_status: str,
    teacher_id: int,
) -> None:
    with app.app_context():
        db.session.add(
            ManualAdjustment(
                task_id=task_id,
                student_id=student_id,
                old_status=old_status,
                new_status=new_status,
                reason=f"调整为 {new_status}",
                teacher_id=teacher_id,
                created_at=utcnow(),
            )
        )
        db.session.commit()


def _status_fixture(app, *, prefix: str):
    configure_attendance_services(app)
    class_id = create_class(app, class_code=f"RESULT-{prefix}")
    task_id, _ = create_task(app, class_id=class_id, course_name="结果测试")
    students = {}
    for index, status in enumerate(STATUSES):
        students[status] = create_student(
            app,
            class_id=class_id,
            student_no=f"{prefix}-{index}",
            name=f"学生-{status}",
        )

    with app.app_context():
        teacher_id = db.session.execute(db.select(Teacher)).scalar_one().id

    _grant_current_consent(app, students["present"])
    create_encrypted_template(app, student_id=students["present"])
    _add_record(app, task_id=task_id, student_id=students["present"])

    _grant_current_consent(app, students["absent"])
    create_encrypted_template(app, student_id=students["absent"])

    _grant_current_consent(app, students["unregistered"])

    create_encrypted_template(app, student_id=students["consent_missing"])

    _grant_current_consent(app, students["template_unavailable"])
    create_encrypted_template(
        app,
        student_id=students["template_unavailable"],
        status="revoked",
    )

    _grant_current_consent(app, students["recognition_failed"])
    create_encrypted_template(app, student_id=students["recognition_failed"])
    _add_failed_attempt(
        app, task_id=task_id, student_id=students["recognition_failed"]
    )

    _grant_current_consent(app, students["excused"])
    create_encrypted_template(app, student_id=students["excused"])
    _add_adjustment(
        app,
        task_id=task_id,
        student_id=students["excused"],
        old_status="absent",
        new_status="excused",
        teacher_id=teacher_id,
    )

    _grant_current_consent(app, students["revoked"])
    create_encrypted_template(app, student_id=students["revoked"])
    _add_record(app, task_id=task_id, student_id=students["revoked"])
    _add_adjustment(
        app,
        task_id=task_id,
        student_id=students["revoked"],
        old_status="present",
        new_status="revoked",
        teacher_id=teacher_id,
    )
    return task_id, class_id, students


def test_attendance_rows_keep_full_roster_and_all_dynamic_statuses(app):
    task_id, _, students = _status_fixture(app, prefix="ALL")

    with app.app_context():
        rows = attendance_rows(task_id)

    assert len(rows) == len(STATUSES)
    by_student = {row["student_id"]: row for row in rows}
    assert {
        status: by_student[student_id]["status"]
        for status, student_id in students.items()
    } == {
        "present": "present",
        "absent": "absent",
        "unregistered": "unregistered",
        "consent_missing": "consent_missing",
        "template_unavailable": "template_unavailable",
        "recognition_failed": "recognition_failed",
        "excused": "excused",
        "revoked": "revoked",
    }
    failed = by_student[students["recognition_failed"]]
    assert failed["last_error_code"] == 30005
    assert failed["last_request_id"] == "failed-attempt-request"
    revoked = by_student[students["revoked"]]
    assert revoked["source"] == "manual"
    assert revoked["adjustment"]["old_status"] == "present"
    assert revoked["adjustment"]["new_status"] == "revoked"


def test_teacher_results_endpoint_returns_balanced_summary(
    app, logged_in_client
):
    task_id, _, _ = _status_fixture(app, prefix="SUMMARY")

    response = logged_in_client.get(
        f"/api/v1/tasks/{task_id}/attendance"
    )

    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["total"] == 8
    assert sum(data["summary"].values()) == data["total"]
    assert data["summary"] == {
        "present": 1,
        "absent": 1,
        "unregistered": 1,
        "consent_missing": 1,
        "template_unavailable": 1,
        "recognition_failed": 1,
        "excused": 1,
        "revoked": 1,
    }


def test_results_endpoint_rejects_task_owned_by_another_teacher(
    app, logged_in_client
):
    with app.app_context():
        teacher = db.session.execute(db.select(Teacher)).scalar_one()
        other = Teacher(
            username="result-other",
            password_hash=hash_password("test-password-123"),
        )
        db.session.add(other)
        db.session.flush()
        other_class = ClassGroup(
            class_code="RESULT-OTHER-OWNER",
            name="其他班",
            teacher_id=other.id,
        )
        db.session.add(other_class)
        db.session.flush()
        task = AttendanceTask(
            public_id="result-other-task",
            class_id=other_class.id,
            teacher_id=other.id,
            course_name="越权结果",
            start_at=utcnow() - timedelta(minutes=1),
            end_at=utcnow() + timedelta(minutes=10),
        )
        db.session.add(task)
        db.session.commit()
        other_task_id = task.id
        assert teacher.id != other.id

    response = logged_in_client.get(
        f"/api/v1/tasks/{other_task_id}/attendance"
    )

    assert response.status_code == 404
    assert response.get_json()["code"] == 10004


def test_manual_adjustments_are_append_only_and_use_latest_state(
    app, logged_in_client
):
    configure_attendance_services(app)
    class_id = create_class(app, class_code="ADJUST-APPEND")
    student_id = create_student(
        app, class_id=class_id, student_no="ADJUST-1", name="补签学生"
    )
    _grant_current_consent(app, student_id)
    create_encrypted_template(app, student_id=student_id)
    task_id, _ = create_task(app, class_id=class_id)
    url = f"/api/v1/tasks/{task_id}/students/{student_id}/adjust"

    excused = logged_in_client.post(
        url,
        json={"target_status": "excused", "reason": "医疗免考"},
        headers=logged_in_client.csrf_headers,
    )
    absent = logged_in_client.post(
        url,
        json={"target_status": "absent", "reason": "免考依据撤销"},
        headers=logged_in_client.csrf_headers,
    )

    assert excused.status_code == 200
    assert absent.status_code == 200
    with app.app_context():
        adjustments = db.session.execute(
            db.select(ManualAdjustment).order_by(ManualAdjustment.id)
        ).scalars().all()
        assert len(adjustments) == 2
        assert [row.old_status for row in adjustments] == ["absent", "excused"]
        assert [row.new_status for row in adjustments] == ["excused", "absent"]
        assert [row.reason for row in adjustments] == ["医疗免考", "免考依据撤销"]
        assert len(db.session.execute(db.select(AuditLog)).scalars().all()) == 2
        row = attendance_rows(task_id)[0]
        assert row["status"] == "absent"
        assert row["adjustment"]["id"] == adjustments[-1].id


def test_manual_revocation_preserves_original_record_and_timestamp(
    app, logged_in_client
):
    configure_attendance_services(app)
    class_id = create_class(app, class_code="ADJUST-ORIGINAL")
    student_id = create_student(
        app, class_id=class_id, student_no="ADJUST-ORIGINAL", name="原记录学生"
    )
    _grant_current_consent(app, student_id)
    create_encrypted_template(app, student_id=student_id)
    task_id, _ = create_task(app, class_id=class_id)
    _add_record(app, task_id=task_id, student_id=student_id)
    with app.app_context():
        original = db.session.execute(db.select(AttendanceRecord)).scalar_one()
        original_checked_at = original.checked_at

    response = logged_in_client.post(
        f"/api/v1/tasks/{task_id}/students/{student_id}/adjust",
        json={"target_status": "revoked", "reason": "误识别纠错"},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 200
    with app.app_context():
        record = db.session.execute(db.select(AttendanceRecord)).scalar_one()
        assert record.status == "present"
        assert record.checked_at == original_checked_at
        row = attendance_rows(task_id)[0]
        assert row["status"] == "revoked"
        assert row["checked_at"].startswith(original_checked_at.isoformat())
        assert row["checked_at"].endswith("Z")
        assert row["adjustment"]["reason"] == "误识别纠错"


def test_manual_present_overrides_absent_without_creating_face_record(
    app, logged_in_client
):
    configure_attendance_services(app)
    class_id = create_class(app, class_code="ADJUST-PRESENT")
    student_id = create_student(
        app, class_id=class_id, student_no="ADJUST-PRESENT", name="补签学生"
    )
    _grant_current_consent(app, student_id)
    create_encrypted_template(app, student_id=student_id)
    task_id, _ = create_task(app, class_id=class_id)

    response = logged_in_client.post(
        f"/api/v1/tasks/{task_id}/students/{student_id}/adjust",
        json={"target_status": "present", "reason": "教师确认到场"},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 200
    with app.app_context():
        assert db.session.execute(db.select(AttendanceRecord)).all() == []
        row = attendance_rows(task_id)[0]
        assert row["status"] == "present"
        assert row["source"] == "manual"
        assert row["adjustment"]["old_status"] == "absent"
        assert row["adjustment"]["new_status"] == "present"


def test_manual_adjustment_accepts_membership_inactive_after_task_creation(
    app, logged_in_client
):
    configure_attendance_services(app)
    class_id = create_class(app, class_code="ADJUST-HISTORICAL")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="ADJUST-HISTORICAL",
        name="历史名单学生",
    )
    task_id, _ = create_task(app, class_id=class_id)
    with app.app_context():
        task = db.session.get(AttendanceTask, task_id)
        membership = db.session.execute(
            db.select(ClassStudent).filter_by(
                class_id=class_id,
                student_id=student_id,
            )
        ).scalar_one()
        membership.is_active = False
        membership.inactive_at = task.created_at + timedelta(seconds=1)
        db.session.commit()

    response = logged_in_client.post(
        f"/api/v1/tasks/{task_id}/students/{student_id}/adjust",
        json={"target_status": "present", "reason": "课中已到场"},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["student_id"] == student_id
    assert data["status"] == "present"
    assert data["source"] == "manual"


@pytest.mark.parametrize(
    "inactive_offset",
    [timedelta(0), timedelta(seconds=-1)],
)
def test_adjustment_service_excludes_member_inactive_by_task_creation(
    app, inactive_offset
):
    class_id = create_class(
        app,
        class_code=f"ADJUST-BEFORE-{inactive_offset.total_seconds()}",
    )
    student_id = create_student(
        app,
        class_id=class_id,
        student_no=f"ADJUST-BEFORE-{inactive_offset.total_seconds()}",
        name="任务前移出学生",
    )
    task_id, _ = create_task(app, class_id=class_id)
    with app.app_context():
        task = db.session.get(AttendanceTask, task_id)
        teacher_id = db.session.execute(db.select(Teacher)).scalar_one().id
        membership = db.session.execute(
            db.select(ClassStudent).filter_by(
                class_id=class_id,
                student_id=student_id,
            )
        ).scalar_one()
        membership.is_active = False
        membership.inactive_at = task.created_at + inactive_offset
        db.session.commit()

    with app.app_context():
        with pytest.raises(AttendanceOperationError) as raised:
            adjust_attendance(
                task_id,
                student_id,
                "present",
                "不应接受",
                teacher_id,
            )

    assert raised.value.code == 10004


def test_attendance_rows_project_template_metadata_without_ciphertext_or_n_plus_one(
    app,
):
    task_id, _, _ = _status_fixture(app, prefix="PROJECTION")
    statements = []

    def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    with app.app_context():
        event.listen(db.engine, "before_cursor_execute", capture)
        try:
            attendance_rows(task_id)
        finally:
            event.remove(db.engine, "before_cursor_execute", capture)

    template_queries = [
        statement
        for statement in statements
        if "FROM face_template" in statement
    ]
    student_queries = [
        statement
        for statement in statements
        if "FROM class_student JOIN student" in statement
    ]
    assert template_queries
    assert all("encrypted_blob" not in statement for statement in template_queries)
    assert len(student_queries) == 1


def test_result_timestamps_have_explicit_utc_offsets(app):
    task_id, _, _ = _status_fixture(app, prefix="TIMESTAMPS")

    with app.app_context():
        rows = attendance_rows(task_id)

    timestamp_values = [
        row[key]
        for row in rows
        for key in ("checked_at", "last_attempt_at")
        if row[key] is not None
    ]
    timestamp_values.extend(
        row["adjustment"]["created_at"]
        for row in rows
        if row["adjustment"] is not None
    )
    assert timestamp_values
    assert all(value.endswith("Z") for value in timestamp_values)


def test_adjustment_validates_target_reason_and_roster(
    app, logged_in_client
):
    configure_attendance_services(app)
    class_id = create_class(app, class_code="ADJUST-VALIDATE")
    student_id = create_student(
        app, class_id=class_id, student_no="ADJUST-VALIDATE", name="校验学生"
    )
    task_id, _ = create_task(app, class_id=class_id)
    url = f"/api/v1/tasks/{task_id}/students/{student_id}/adjust"

    invalid = logged_in_client.post(
        url,
        json={"target_status": "unknown", "reason": "无效"},
        headers=logged_in_client.csrf_headers,
    )
    empty_reason = logged_in_client.post(
        url,
        json={"target_status": "present", "reason": "   "},
        headers=logged_in_client.csrf_headers,
    )

    assert invalid.status_code == 400
    assert invalid.get_json()["code"] == 10001
    assert empty_reason.status_code == 400
    with app.app_context():
        teacher_id = db.session.execute(db.select(Teacher)).scalar_one().id
        try:
            adjust_attendance(
                task_id,
                999999,
                "present",
                "not in roster",
                teacher_id,
            )
        except Exception as exc:
            assert getattr(exc, "code", None) == 10004
        else:
            raise AssertionError("adjust_attendance accepted a non-roster student")


def test_adjustment_enforces_120_character_reason_limit(
    app, logged_in_client
):
    configure_attendance_services(app)
    class_id = create_class(app, class_code="ADJUST-REASON-LIMIT")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="ADJUST-REASON-LIMIT",
        name="原因长度学生",
    )
    task_id, _ = create_task(app, class_id=class_id)
    url = f"/api/v1/tasks/{task_id}/students/{student_id}/adjust"

    too_long = logged_in_client.post(
        url,
        json={"target_status": "present", "reason": "x" * 121},
        headers=logged_in_client.csrf_headers,
    )
    at_limit = logged_in_client.post(
        url,
        json={"target_status": "present", "reason": "y" * 120},
        headers=logged_in_client.csrf_headers,
    )

    assert too_long.status_code == 400
    assert too_long.get_json()["code"] == 10001
    assert at_limit.status_code == 200
    with app.app_context():
        adjustments = db.session.execute(
            db.select(ManualAdjustment).filter_by(task_id=task_id)
        ).scalars().all()
        assert len(adjustments) == 1
        assert len(adjustments[0].reason) == 120
