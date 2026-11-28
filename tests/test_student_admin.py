from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import event

from app.extensions import db
from app.models import (
    AuditLog,
    ClassGroup,
    ClassStudent,
    ConsentRecord,
    FaceTemplate,
    Student,
    Teacher,
    WechatIdentity,
)
from tests.attendance_helpers import create_class, create_student


def _timestamp(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, 29, hour, minute)


def _add_template(
    app,
    student_id: int,
    *,
    status: str,
    model_version: str = "mock-v1",
    sample_no: int = 1,
    created_at: datetime | None = None,
) -> int:
    with app.app_context():
        template = FaceTemplate(
            student_id=student_id,
            encrypted_blob="CIPHERTEXT-SECRET",
            nonce="NONCE-SECRET",
            tag="TAG-SECRET",
            model_version=model_version,
            sample_no=sample_no,
            status=status,
            created_at=created_at or _timestamp(9),
        )
        db.session.add(template)
        db.session.commit()
        return template.id


def _add_student_state(app, class_id: int, student_id: int) -> None:
    with app.app_context():
        db.session.add(
            WechatIdentity(student_id=student_id, openid=f"openid-{student_id}")
        )
        db.session.add(
            ConsentRecord(
                student_id=student_id,
                notice_version="notice-v2",
                granted_at=_timestamp(10),
            )
        )
        db.session.add(
            ConsentRecord(
                student_id=student_id,
                notice_version="notice-v1",
                granted_at=_timestamp(9),
                revoked_at=_timestamp(11),
            )
        )
        db.session.add_all(
            [
                AuditLog(
                    event_type="privacy.consent_granted",
                    actor_type="student",
                    actor_id=str(student_id),
                    resource_type="student",
                    resource_id=str(student_id),
                    result="success",
                    detail_json=json.dumps(
                        {"embedding": [0.5] * 128, "image": "AUDIT-IMAGE-SECRET"}
                    ),
                    created_at=_timestamp(12),
                ),
                AuditLog(
                    event_type="template.enrolled",
                    actor_type="student",
                    actor_id=str(student_id),
                    resource_type="student",
                    resource_id=str(student_id),
                    result="success",
                    detail_json=json.dumps({"tag": "AUDIT-TAG-SECRET"}),
                    created_at=_timestamp(11),
                ),
                AuditLog(
                    event_type="class.unrelated",
                    actor_type="teacher",
                    actor_id="1",
                    resource_type="class",
                    resource_id=str(class_id),
                    result="success",
                    created_at=_timestamp(13),
                ),
            ]
        )
        db.session.commit()


def test_student_detail_exposes_state_without_biometric_content(
    app, logged_in_client
):
    app.config["CONSENT_NOTICE_VERSION"] = "notice-v2"
    class_id = create_class(app, class_code="DETAIL-ONE", name="Alpha")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="DETAIL-001",
        name="详情学生",
    )
    _add_student_state(app, class_id, student_id)
    inactive_id = _add_template(
        app,
        student_id,
        status="inactive",
        model_version="old-v1",
        created_at=_timestamp(8),
    )
    active_id = _add_template(
        app,
        student_id,
        status="active",
        model_version="mock-v1",
        created_at=_timestamp(9),
    )
    with app.app_context():
        db.session.add(
            AuditLog(
                event_type="faces.template_activated",
                actor_type="student",
                actor_id=str(student_id),
                resource_type="face_template",
                resource_id=str(active_id),
                result="success",
                detail_json=json.dumps(
                    {
                        "model_version": "mock-v1",
                        "tag": "TEMPLATE-AUDIT-TAG-SECRET",
                        "embedding": [0.5] * 128,
                        "image": "TEMPLATE-AUDIT-IMAGE-SECRET",
                    }
                ),
                created_at=_timestamp(13),
            )
        )
        db.session.commit()

    response = logged_in_client.get(
        f"/api/v1/classes/{class_id}/students/{student_id}"
    )

    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["student_id"] == student_id
    assert data["student_no"] == "DETAIL-001"
    assert data["name"] == "详情学生"
    assert data["binding"] == {"bound": True}
    assert data["consent"] == {"granted": True, "notice_version": "notice-v2"}
    assert data["templates"] == [
        {
            "id": active_id,
            "status": "active",
            "model_version": "mock-v1",
            "sample_no": 1,
            "created_at": "2026-11-29T09:00:00Z",
        },
        {
            "id": inactive_id,
            "status": "inactive",
            "model_version": "old-v1",
            "sample_no": 1,
            "created_at": "2026-11-29T08:00:00Z",
        },
    ]
    assert data["timeline"] == [
        {
            "event_type": "faces.template_activated",
            "result": "success",
            "created_at": "2026-11-29T13:00:00Z",
        },
        {
            "event_type": "privacy.consent_granted",
            "result": "success",
            "created_at": "2026-11-29T12:00:00Z",
        },
        {
            "event_type": "template.enrolled",
            "result": "success",
            "created_at": "2026-11-29T11:00:00Z",
        },
    ]
    assert set(data["timeline"][0]) == {"event_type", "result", "created_at"}
    rendered = response.get_data(as_text=True).lower()
    for forbidden in ("encrypted_blob", "nonce", "tag", "embedding", "image"):
        assert forbidden not in rendered
    for secret in (
        "ciphertext-secret",
        "nonce-secret",
        "tag-secret",
        "audit-image-secret",
        "audit-tag-secret",
        "template-audit-image-secret",
        "template-audit-tag-secret",
    ):
        assert secret not in rendered


def test_student_detail_lists_only_current_teacher_active_classes(
    app, logged_in_client
):
    alpha_id = create_class(app, class_code="DETAIL-CLASS-A", name="Alpha")
    beta_id = create_class(app, class_code="DETAIL-CLASS-B", name="Beta")
    inactive_id = create_class(
        app, class_code="DETAIL-CLASS-INACTIVE", name="Inactive"
    )
    student_id = create_student(
        app,
        class_id=alpha_id,
        student_no="DETAIL-CLASSES-1",
        name="多班学生",
    )
    with app.app_context():
        other_teacher = Teacher(
            username="detail-other-teacher", password_hash="not-used"
        )
        db.session.add(other_teacher)
        db.session.flush()
        other_class = ClassGroup(
            class_code="DETAIL-CLASS-OTHER",
            name="Other",
            teacher_id=other_teacher.id,
        )
        db.session.add(other_class)
        db.session.flush()
        db.session.add_all(
            [
                ClassStudent(class_id=beta_id, student_id=student_id),
                ClassStudent(
                    class_id=inactive_id,
                    student_id=student_id,
                ),
                ClassStudent(class_id=other_class.id, student_id=student_id),
            ]
        )
        inactive_class = db.session.get(ClassGroup, inactive_id)
        inactive_class.is_active = False
        db.session.commit()

    response = logged_in_client.get(
        f"/api/v1/classes/{alpha_id}/students/{student_id}"
    )

    assert response.status_code == 200
    assert response.get_json()["data"]["classes"] == [
        {"id": alpha_id, "class_code": "DETAIL-CLASS-A", "name": "Alpha"},
        {"id": beta_id, "class_code": "DETAIL-CLASS-B", "name": "Beta"},
    ]


def test_student_detail_ignores_revoked_consent(app, logged_in_client):
    class_id = create_class(app, class_code="DETAIL-CONSENT")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="DETAIL-CONSENT-1",
        name="撤权学生",
    )
    with app.app_context():
        db.session.add(
            ConsentRecord(
                student_id=student_id,
                notice_version="notice-v1",
                granted_at=_timestamp(9),
                revoked_at=_timestamp(10),
            )
        )
        db.session.commit()

    response = logged_in_client.get(
        f"/api/v1/classes/{class_id}/students/{student_id}"
    )

    assert response.status_code == 200
    assert response.get_json()["data"]["consent"] == {
        "granted": False,
        "notice_version": None,
    }


def test_student_detail_ignores_outdated_consent_notice(
    app, logged_in_client
):
    app.config["CONSENT_NOTICE_VERSION"] = "notice-v2"
    class_id = create_class(app, class_code="DETAIL-CONSENT-OUTDATED")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="DETAIL-CONSENT-OUTDATED-1",
        name="旧版告知学生",
    )
    with app.app_context():
        db.session.add(
            ConsentRecord(
                student_id=student_id,
                notice_version="notice-v1",
                granted_at=_timestamp(9),
            )
        )
        db.session.commit()

    response = logged_in_client.get(
        f"/api/v1/classes/{class_id}/students/{student_id}"
    )

    assert response.status_code == 200
    assert response.get_json()["data"]["consent"] == {
        "granted": False,
        "notice_version": None,
    }


def test_student_detail_hides_student_from_other_teacher(
    app, logged_in_client
):
    with app.app_context():
        other_teacher = Teacher(
            username="detail-owner-other", password_hash="not-used"
        )
        db.session.add(other_teacher)
        db.session.commit()
        other_teacher_id = other_teacher.id
    class_id = create_class(
        app,
        class_code="DETAIL-OTHER",
        teacher_id=other_teacher_id,
    )
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="DETAIL-OTHER-1",
        name="其他教师学生",
    )

    response = logged_in_client.get(
        f"/api/v1/classes/{class_id}/students/{student_id}"
    )

    assert response.status_code == 404
    assert response.get_json()["code"] == 10004
    assert response.get_json()["message"] == "学生不在当前教师班级中"


def test_student_detail_rejects_inactive_class(app, logged_in_client):
    class_id = create_class(app, class_code="DETAIL-CLASS-DEACTIVATED")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="DETAIL-CLASS-DEACTIVATED-1",
        name="停用班级学生",
    )
    with app.app_context():
        class_group = db.session.get(ClassGroup, class_id)
        class_group.is_active = False
        db.session.commit()

    response = logged_in_client.get(
        f"/api/v1/classes/{class_id}/students/{student_id}"
    )

    assert response.status_code == 404
    assert response.get_json()["code"] == 10004
    assert response.get_json()["message"] == "学生不在当前教师班级中"


def test_student_detail_rejects_inactive_membership(
    app, logged_in_client
):
    class_id = create_class(app, class_code="DETAIL-INACTIVE")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="DETAIL-INACTIVE-1",
        name="非在读学生",
    )
    with app.app_context():
        link = db.session.execute(
            db.select(ClassStudent).filter_by(
                class_id=class_id, student_id=student_id
            )
        ).scalar_one()
        link.is_active = False
        db.session.commit()

    response = logged_in_client.get(
        f"/api/v1/classes/{class_id}/students/{student_id}"
    )

    assert response.status_code == 404
    assert response.get_json()["code"] == 10004
    assert response.get_json()["message"] == "学生不在当前教师班级中"


def test_student_detail_timeline_is_deterministically_limited(
    app, logged_in_client
):
    class_id = create_class(app, class_code="DETAIL-TIMELINE-LIMIT")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="DETAIL-TIMELINE-LIMIT-1",
        name="时间线学生",
    )
    template_id = _add_template(app, student_id, status="active")
    with app.app_context():
        db.session.add_all(
            [
                AuditLog(
                    event_type="privacy.consent_granted",
                    actor_type="student",
                    actor_id=str(student_id),
                    resource_type="student",
                    resource_id=str(student_id),
                    result="success",
                    created_at=datetime(2026, 11, 29, 0, minute),
                )
                for minute in range(50)
            ]
        )
        template_audit = AuditLog(
            event_type="faces.template_activated",
            actor_type="student",
            actor_id=str(student_id),
            resource_type="face_template",
            resource_id=str(template_id),
            result="success",
            created_at=datetime(2026, 11, 29, 0, 50),
        )
        db.session.add(template_audit)
        db.session.flush()
        db.session.add(
            AuditLog(
                event_type="privacy.consent_granted",
                actor_type="student",
                actor_id=str(student_id),
                resource_type="student",
                resource_id=str(student_id),
                result="success",
                created_at=datetime(2026, 11, 29, 0, 50),
            )
        )
        db.session.commit()

    response = logged_in_client.get(
        f"/api/v1/classes/{class_id}/students/{student_id}"
    )

    assert response.status_code == 200
    timeline = response.get_json()["data"]["timeline"]
    assert len(timeline) == 50
    assert timeline[0] == {
        "event_type": "privacy.consent_granted",
        "result": "success",
        "created_at": "2026-11-29T00:50:00Z",
    }
    assert timeline[1] == {
        "event_type": "faces.template_activated",
        "result": "success",
        "created_at": "2026-11-29T00:50:00Z",
    }
    assert timeline[-1]["created_at"] == "2026-11-29T00:02:00Z"


def test_roster_summaries_are_bulk_loaded(app, logged_in_client):
    app.config["CONSENT_NOTICE_VERSION"] = "notice-current"
    class_id = create_class(app, class_code="ROSTER-SUMMARY")
    student_ids = [
        create_student(
            app,
            class_id=class_id,
            student_no=f"ROSTER-SUMMARY-{index:02d}",
            name=f"汇总学生 {index:02d}",
        )
        for index in range(12)
    ]
    first_id, second_id, third_id = student_ids[:3]
    with app.app_context():
        db.session.add_all(
            [
                WechatIdentity(
                    student_id=first_id, openid="roster-summary-bound"
                ),
                ConsentRecord(
                    student_id=first_id,
                    notice_version="notice-current",
                    granted_at=_timestamp(10),
                ),
                ConsentRecord(
                    student_id=second_id,
                    notice_version="notice-revoked",
                    granted_at=_timestamp(9),
                    revoked_at=_timestamp(11),
                ),
                ConsentRecord(
                    student_id=third_id,
                    notice_version="notice-outdated",
                    granted_at=_timestamp(10),
                ),
            ]
        )
        db.session.commit()
    _add_template(
        app,
        first_id,
        status="inactive",
        model_version="old-v1",
        created_at=_timestamp(8),
    )
    _add_template(
        app,
        first_id,
        status="active",
        model_version="mock-v1",
        created_at=_timestamp(9),
    )
    _add_template(
        app,
        second_id,
        status="processing",
        model_version="mock-v2",
        created_at=_timestamp(10),
    )

    with app.app_context():
        engine = db.engine
    selects: list[str] = []

    def capture_select(
        connection, cursor, statement, parameters, context, executemany
    ):
        if statement.lstrip().upper().startswith("SELECT"):
            selects.append(statement)

    event.listen(engine, "before_cursor_execute", capture_select)
    try:
        response = logged_in_client.get(
            f"/api/v1/classes/{class_id}/roster"
        )
    finally:
        event.remove(engine, "before_cursor_execute", capture_select)

    assert response.status_code == 200
    rows = {row["student_id"]: row for row in response.get_json()["data"]}
    assert {
        key: rows[first_id][key]
        for key in (
            "bound",
            "consent_granted",
            "template_status",
            "active_template_count",
            "model_version",
        )
    } == {
        "bound": True,
        "consent_granted": True,
        "template_status": "active",
        "active_template_count": 1,
        "model_version": "mock-v1",
    }
    assert {
        key: rows[second_id][key]
        for key in (
            "bound",
            "consent_granted",
            "template_status",
            "active_template_count",
            "model_version",
        )
    } == {
        "bound": False,
        "consent_granted": False,
        "template_status": "processing",
        "active_template_count": 0,
        "model_version": "mock-v2",
    }
    assert {
        key: rows[third_id][key]
        for key in (
            "bound",
            "consent_granted",
            "template_status",
            "active_template_count",
            "model_version",
        )
    } == {
        "bound": False,
        "consent_granted": False,
        "template_status": None,
        "active_template_count": 0,
        "model_version": None,
    }
    assert len(selects) <= 6, len(selects)
