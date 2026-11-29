from __future__ import annotations

import json
from datetime import datetime

import pytest
from sqlalchemy import event

from app.extensions import db
from app.models import (
    AuditLog,
    ClassGroup,
    ClassStudent,
    ConsentRecord,
    EnrollmentToken,
    FaceTemplate,
    Student,
    Teacher,
    WechatIdentity,
)
from app.services.tokens import (
    consume_enrollment_token,
    issue_enrollment_token,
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


def _bound_enrolled_student(
    app,
    *,
    teacher_id: int | None = None,
    consent_notice_version: str | None = "notice-current",
):
    app.config["CONSENT_NOTICE_VERSION"] = "notice-current"
    class_id = create_class(
        app,
        class_code="LIFECYCLE-CLASS",
        teacher_id=teacher_id,
    )
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="LIFECYCLE-001",
        name="生命周期学生",
    )
    openid = f"lifecycle-openid-{student_id}"
    with app.app_context():
        db.session.add(
            WechatIdentity(student_id=student_id, openid=openid)
        )
        if consent_notice_version is not None:
            db.session.add(
                ConsentRecord(
                    student_id=student_id,
                    notice_version=consent_notice_version,
                    granted_at=_timestamp(10),
                )
            )
        db.session.add_all(
            [
                FaceTemplate(
                    student_id=student_id,
                    encrypted_blob="LIFECYCLE-CIPHERTEXT-SECRET",
                    nonce="LIFECYCLE-NONCE-SECRET",
                    tag="LIFECYCLE-TAG-SECRET",
                    model_version="mock-v1",
                    sample_no=1,
                    status="active",
                ),
                FaceTemplate(
                    student_id=student_id,
                    encrypted_blob="LIFECYCLE-INACTIVE-CIPHERTEXT-SECRET",
                    nonce="LIFECYCLE-INACTIVE-NONCE-SECRET",
                    tag="LIFECYCLE-INACTIVE-TAG-SECRET",
                    model_version="mock-v1",
                    sample_no=2,
                    status="inactive",
                ),
            ]
        )
        db.session.commit()

    student_client = app.test_client()
    with student_client.session_transaction() as student_session:
        student_session["student_openid"] = openid
        student_session["student_id"] = student_id
    return class_id, student_id, student_client


def _lifecycle_template_ids(app, student_id: int) -> tuple[int, int]:
    with app.app_context():
        active_id = db.session.execute(
            db.select(FaceTemplate.id).filter_by(
                student_id=student_id,
                status="active",
            )
        ).scalar_one()
        inactive_id = db.session.execute(
            db.select(FaceTemplate.id).filter_by(
                student_id=student_id,
                status="inactive",
            )
        ).scalar_one()
    return active_id, inactive_id


def _lifecycle_url(
    class_id: int,
    student_id: int,
    action: str,
) -> str:
    suffix = {
        "unbind": "unbind",
        "re-enrollment": "re-enrollment",
        "activate": "templates/activate",
        "deactivate": "templates/deactivate",
    }[action]
    return f"/api/v1/classes/{class_id}/students/{student_id}/{suffix}"


def _lifecycle_payload(
    action: str,
    template_id: int,
    reason: str = "生命周期操作",
) -> dict:
    payload = {"reason": reason}
    if action in {"activate", "deactivate"}:
        payload["template_id"] = template_id
    return payload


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


def test_student_detail_timeline_excludes_other_teacher_events(
    app, logged_in_client
):
    class_id = create_class(app, class_code="DETAIL-AUDIT-SCOPE", name="当前班级")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="DETAIL-AUDIT-SCOPE-1",
        name="共享学生",
    )
    template_id = _add_template(app, student_id, status="active")
    with app.app_context():
        current_teacher_id = db.session.get(ClassGroup, class_id).teacher_id
        other_teacher = Teacher(
            username="detail-audit-other", password_hash="not-used"
        )
        db.session.add(other_teacher)
        db.session.flush()
        other_class = ClassGroup(
            class_code="DETAIL-AUDIT-OTHER-CLASS",
            name="其他教师班级",
            teacher_id=other_teacher.id,
        )
        db.session.add(other_class)
        db.session.flush()
        db.session.add(ClassStudent(class_id=other_class.id, student_id=student_id))
        db.session.add_all(
            [
                AuditLog(
                    event_type="student.unbound_by_other_teacher",
                    actor_type="teacher",
                    actor_id=str(other_teacher.id),
                    resource_type="student",
                    resource_id=str(student_id),
                    result="success",
                    created_at=_timestamp(10),
                ),
                AuditLog(
                    event_type="privacy.consent_granted",
                    actor_type="student",
                    actor_id=str(student_id),
                    resource_type="student",
                    resource_id=str(student_id),
                    result="success",
                    created_at=_timestamp(11),
                ),
                AuditLog(
                    event_type="student.updated_by_current_teacher",
                    actor_type="teacher",
                    actor_id=str(current_teacher_id),
                    resource_type="student",
                    resource_id=str(student_id),
                    result="success",
                    created_at=_timestamp(12),
                ),
                AuditLog(
                    event_type="faces.template_activated_by_other_teacher",
                    actor_type="teacher",
                    actor_id=str(other_teacher.id),
                    resource_type="face_template",
                    resource_id=str(template_id),
                    result="success",
                    created_at=_timestamp(13),
                ),
                AuditLog(
                    event_type="faces.template_activated_by_current_teacher",
                    actor_type="teacher",
                    actor_id=str(current_teacher_id),
                    resource_type="face_template",
                    resource_id=str(template_id),
                    result="success",
                    created_at=_timestamp(14),
                ),
            ]
        )
        db.session.commit()

    response = logged_in_client.get(
        f"/api/v1/classes/{class_id}/students/{student_id}"
    )

    assert response.status_code == 200
    assert [
        item["event_type"] for item in response.get_json()["data"]["timeline"]
    ] == [
        "faces.template_activated_by_current_teacher",
        "student.updated_by_current_teacher",
        "privacy.consent_granted",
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


def test_unbind_removes_identity_and_prevents_student_access(
    app, logged_in_client
):
    class_id, student_id, student_client = _bound_enrolled_student(app)
    active_id, _ = _lifecycle_template_ids(app, student_id)
    with app.app_context():
        db.session.add_all(
            [
                EnrollmentToken(
                    student_id=student_id,
                    token_hash="a" * 64,
                    expires_at=datetime(2099, 1, 1),
                ),
                EnrollmentToken(
                    student_id=student_id,
                    token_hash="b" * 64,
                    expires_at=datetime(2099, 1, 1),
                    used_at=_timestamp(11),
                ),
            ]
        )
        db.session.commit()

    response = logged_in_client.post(
        _lifecycle_url(class_id, student_id, "unbind"),
        json={"reason": "学生转班"},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 200
    assert response.get_json()["data"] == {
        "student_id": student_id,
        "bound": False,
    }
    assert student_client.get("/api/v1/student/me").status_code == 401
    with app.app_context():
        assert db.session.execute(
            db.select(WechatIdentity).filter_by(student_id=student_id)
        ).scalar_one_or_none() is None
        tokens = db.session.execute(
            db.select(EnrollmentToken)
            .filter_by(student_id=student_id)
            .order_by(EnrollmentToken.id)
        ).scalars().all()
        assert len(tokens) == 1
        assert tokens[0].used_at is not None
        assert db.session.get(FaceTemplate, active_id).status == "inactive"


def test_re_enrollment_deactivates_templates_and_returns_one_time_token(
    app, logged_in_client
):
    class_id, student_id, _ = _bound_enrolled_student(app)

    response = logged_in_client.post(
        _lifecycle_url(class_id, student_id, "re-enrollment"),
        json={"reason": "模型重新采集"},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    raw_token = response.get_json()["data"]["enrollment_token"]
    assert raw_token
    with app.app_context():
        statuses = db.session.execute(
            db.select(FaceTemplate.status).filter_by(student_id=student_id)
        ).scalars().all()
        assert "active" not in statuses
        tokens = db.session.execute(
            db.select(EnrollmentToken).filter_by(student_id=student_id)
        ).scalars().all()
        assert len(tokens) == 1
        assert tokens[0].token_hash != raw_token
        assert tokens[0].used_at is None


def test_re_enrollment_rotates_unused_tokens_and_rejects_reuse(
    app, logged_in_client
):
    class_id, student_id, _ = _bound_enrolled_student(app)
    with app.app_context():
        old_raw_token = issue_enrollment_token(str(student_id))

    response = logged_in_client.post(
        _lifecycle_url(class_id, student_id, "re-enrollment"),
        json={"reason": "轮换采集令牌"},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 200
    new_raw_token = response.get_json()["data"]["enrollment_token"]
    assert new_raw_token != old_raw_token
    with app.app_context():
        assert (
            consume_enrollment_token(old_raw_token, str(student_id)) is False
        )
        assert (
            consume_enrollment_token(new_raw_token, str(student_id)) is True
        )
        assert (
            consume_enrollment_token(new_raw_token, str(student_id)) is False
        )


@pytest.mark.parametrize(
    "consent_notice_version",
    [None, "notice-outdated"],
)
def test_activation_requires_current_consent(
    app, logged_in_client, consent_notice_version
):
    class_id, student_id, _ = _bound_enrolled_student(
        app,
        consent_notice_version=consent_notice_version,
    )
    _, inactive_id = _lifecycle_template_ids(app, student_id)

    response = logged_in_client.post(
        _lifecycle_url(class_id, student_id, "activate"),
        json=_lifecycle_payload("activate", inactive_id),
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 409
    assert response.get_json()["code"] == 30006
    assert response.get_json()["message"] == "学生未同意人脸处理"
    with app.app_context():
        assert db.session.get(FaceTemplate, inactive_id).status == "inactive"
        assert db.session.execute(db.select(AuditLog)).all() == []


def test_activation_rejects_incompatible_model_version(
    app, logged_in_client
):
    class_id, student_id, _ = _bound_enrolled_student(app)
    _, inactive_id = _lifecycle_template_ids(app, student_id)
    with app.app_context():
        template = db.session.get(FaceTemplate, inactive_id)
        template.model_version = "old-v1"
        db.session.commit()

    response = logged_in_client.post(
        _lifecycle_url(class_id, student_id, "activate"),
        json=_lifecycle_payload("activate", inactive_id),
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 409
    assert response.get_json()["code"] == 30004
    assert response.get_json()["message"] == "模板模型版本不兼容"
    with app.app_context():
        assert db.session.get(FaceTemplate, inactive_id).status == "inactive"
        assert db.session.execute(db.select(AuditLog)).all() == []


def test_activation_rejects_fourth_current_model_template(
    app, logged_in_client
):
    class_id, student_id, _ = _bound_enrolled_student(app)
    _, inactive_id = _lifecycle_template_ids(app, student_id)
    _add_template(app, student_id, status="active", sample_no=3)
    _add_template(app, student_id, status="active", sample_no=4)

    response = logged_in_client.post(
        _lifecycle_url(class_id, student_id, "activate"),
        json=_lifecycle_payload("activate", inactive_id, "尝试启用第四个模板"),
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 409
    assert response.get_json()["code"] == 30004
    assert response.get_json()["message"] == "当前模型版本最多启用 3 个模板"
    with app.app_context():
        assert db.session.get(FaceTemplate, inactive_id).status == "inactive"
        active_count = db.session.execute(
            db.select(db.func.count(FaceTemplate.id)).filter_by(
                student_id=student_id,
                model_version="mock-v1",
                status="active",
            )
        ).scalar_one()
        assert active_count == 3
        assert db.session.execute(db.select(AuditLog)).all() == []


def test_activate_then_deactivate_template_audits_metadata_only(
    app, logged_in_client
):
    class_id, student_id, _ = _bound_enrolled_student(app)
    _, inactive_id = _lifecycle_template_ids(app, student_id)

    activate_response = logged_in_client.post(
        _lifecycle_url(class_id, student_id, "activate"),
        json=_lifecycle_payload("activate", inactive_id, "恢复模板"),
        headers=logged_in_client.csrf_headers,
    )
    deactivate_response = logged_in_client.post(
        _lifecycle_url(class_id, student_id, "deactivate"),
        json=_lifecycle_payload("deactivate", inactive_id, "暂停模板"),
        headers=logged_in_client.csrf_headers,
    )

    assert activate_response.status_code == 200
    assert activate_response.get_json()["data"] == {
        "template_id": inactive_id,
        "status": "active",
    }
    assert deactivate_response.status_code == 200
    assert deactivate_response.get_json()["data"] == {
        "template_id": inactive_id,
        "status": "inactive",
    }
    with app.app_context():
        audits = db.session.execute(
            db.select(AuditLog).order_by(AuditLog.id)
        ).scalars().all()
        assert [item.event_type for item in audits] == [
            "faces.template_activated",
            "faces.template_deactivated",
        ]
        assert [item.resource_type for item in audits] == [
            "face_template",
            "face_template",
        ]
        assert [item.actor_type for item in audits] == ["teacher", "teacher"]
        details = [json.loads(item.detail_json) for item in audits]
        assert details[0]["student_id"] == student_id
        assert details[0]["class_id"] == class_id
        assert details[0]["reason"] == "恢复模板"
        assert details[1]["reason"] == "暂停模板"
        for detail in details:
            assert set(detail) == {
                "student_id",
                "class_id",
                "reason",
                "model_version",
            }


def test_template_action_rejects_template_from_another_student(
    app, logged_in_client
):
    class_id, student_id, _ = _bound_enrolled_student(app)
    other_student_id = create_student(
        app,
        class_id=class_id,
        student_no="LIFECYCLE-OTHER-001",
        name="其他学生",
    )
    other_template_id = _add_template(
        app,
        other_student_id,
        status="inactive",
        sample_no=3,
    )

    response = logged_in_client.post(
        _lifecycle_url(class_id, student_id, "activate"),
        json=_lifecycle_payload("activate", other_template_id),
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 404
    assert response.get_json()["code"] == 10004
    with app.app_context():
        assert db.session.get(FaceTemplate, other_template_id).status == "inactive"
        assert db.session.execute(db.select(AuditLog)).all() == []


@pytest.mark.parametrize(
    "action",
    ["unbind", "re-enrollment", "activate", "deactivate"],
)
def test_lifecycle_actions_require_teacher_login(client, action):
    response = client.post(
        _lifecycle_url(1, 1, action),
        json=_lifecycle_payload(action, 1),
    )

    assert response.status_code == 401
    assert response.get_json()["code"] == 10002
    assert response.get_json()["message"] == "未登录或登录失效"


def test_activation_rejects_revoked_current_consent(
    app, logged_in_client
):
    class_id, student_id, _ = _bound_enrolled_student(app)
    _, inactive_id = _lifecycle_template_ids(app, student_id)
    with app.app_context():
        consent = db.session.execute(
            db.select(ConsentRecord).filter_by(
                student_id=student_id,
                notice_version="notice-current",
            )
        ).scalar_one()
        consent.revoked_at = _timestamp(11)
        db.session.commit()

    response = logged_in_client.post(
        _lifecycle_url(class_id, student_id, "activate"),
        json=_lifecycle_payload("activate", inactive_id),
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 409
    assert response.get_json()["code"] == 30006
    with app.app_context():
        assert db.session.get(FaceTemplate, inactive_id).status == "inactive"
        assert db.session.execute(db.select(AuditLog)).all() == []


@pytest.mark.parametrize(
    "action",
    ["unbind", "re-enrollment", "activate", "deactivate"],
)
def test_lifecycle_actions_require_csrf(app, logged_in_client, action):
    response = logged_in_client.post(
        _lifecycle_url(1, 1, action),
        json=_lifecycle_payload(action, 1),
    )

    assert response.status_code == 403
    assert response.get_json()["code"] == 10003
    assert response.get_json()["message"] == "CSRF 校验失败"


@pytest.mark.parametrize(
    "action",
    ["unbind", "re-enrollment", "activate", "deactivate"],
)
def test_lifecycle_actions_reject_student_owned_by_another_teacher(
    app, logged_in_client, action
):
    with app.app_context():
        other_teacher = Teacher(
            username="lifecycle-other-teacher", password_hash="not-used"
        )
        db.session.add(other_teacher)
        db.session.commit()
        other_teacher_id = other_teacher.id
    class_id, student_id, _ = _bound_enrolled_student(
        app,
        teacher_id=other_teacher_id,
    )
    active_id, inactive_id = _lifecycle_template_ids(app, student_id)
    template_id = inactive_id if action == "activate" else active_id

    response = logged_in_client.post(
        _lifecycle_url(class_id, student_id, action),
        json=_lifecycle_payload(action, template_id),
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 404
    assert response.get_json()["code"] == 10004
    with app.app_context():
        assert db.session.get(FaceTemplate, active_id).status == "active"
        assert db.session.execute(
            db.select(WechatIdentity).filter_by(student_id=student_id)
        ).scalar_one_or_none() is not None
        assert db.session.execute(db.select(AuditLog)).all() == []


@pytest.mark.parametrize(
    "action",
    ["unbind", "re-enrollment", "activate", "deactivate"],
)
@pytest.mark.parametrize("scope", ["class", "membership"])
def test_lifecycle_actions_reject_inactive_class_scope(
    app, logged_in_client, action, scope
):
    class_id, student_id, _ = _bound_enrolled_student(app)
    active_id, inactive_id = _lifecycle_template_ids(app, student_id)
    template_id = inactive_id if action == "activate" else active_id
    with app.app_context():
        if scope == "class":
            db.session.get(ClassGroup, class_id).is_active = False
        else:
            link = db.session.execute(
                db.select(ClassStudent).filter_by(
                    class_id=class_id,
                    student_id=student_id,
                )
            ).scalar_one()
            link.is_active = False
        db.session.commit()

    response = logged_in_client.post(
        _lifecycle_url(class_id, student_id, action),
        json=_lifecycle_payload(action, template_id),
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 404
    assert response.get_json()["code"] == 10004
    with app.app_context():
        assert db.session.get(FaceTemplate, active_id).status == "active"
        assert db.session.execute(db.select(AuditLog)).all() == []


@pytest.mark.parametrize(
    "action",
    ["unbind", "re-enrollment", "activate", "deactivate"],
)
@pytest.mark.parametrize(
    ("reason", "invalid_payload"),
    [
        (None, True),
        ("   ", False),
        ("x" * 121, False),
        (123, False),
    ],
)
def test_lifecycle_actions_reject_invalid_reason(
    app,
    logged_in_client,
    action,
    reason,
    invalid_payload,
):
    payload = _lifecycle_payload(action, 1)
    if invalid_payload:
        payload.pop("reason")
    else:
        payload["reason"] = reason

    response = logged_in_client.post(
        _lifecycle_url(1, 1, action),
        json=payload,
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 400
    assert response.get_json()["code"] == 10001
    assert response.get_json()["message"] == "原因不能为空且不超过 120 字"


def test_lifecycle_reason_accepts_120_characters(app, logged_in_client):
    class_id, student_id, _ = _bound_enrolled_student(app)
    _, inactive_id = _lifecycle_template_ids(app, student_id)
    reason = "长" * 120

    response = logged_in_client.post(
        _lifecycle_url(class_id, student_id, "activate"),
        json=_lifecycle_payload("activate", inactive_id, reason),
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 200
    with app.app_context():
        audit = db.session.execute(db.select(AuditLog)).scalar_one()
        assert json.loads(audit.detail_json)["reason"] == reason


@pytest.mark.parametrize("action", ["unbind", "re-enrollment"])
def test_lifecycle_audits_exclude_tokens_and_biometrics(
    app, logged_in_client, action
):
    class_id, student_id, _ = _bound_enrolled_student(app)
    with app.app_context():
        db.session.add(
            EnrollmentToken(
                student_id=student_id,
                token_hash="c" * 64,
                expires_at=datetime(2099, 1, 1),
            )
        )
        db.session.commit()

    response = logged_in_client.post(
        _lifecycle_url(class_id, student_id, action),
        json={"reason": "安全审计"},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 200
    with app.app_context():
        audit = db.session.execute(db.select(AuditLog)).scalar_one()
        detail_json = audit.detail_json or ""
        assert action == (
            "unbind"
            if audit.event_type == "student.binding_removed"
            else "re-enrollment"
        )
        for forbidden in (
            "encrypted_blob",
            "embedding",
            "nonce",
            "tag",
            "c" * 64,
            "LIFECYCLE-CIPHERTEXT-SECRET",
        ):
            assert forbidden not in detail_json
        if action == "re-enrollment":
            raw_token = response.get_json()["data"]["enrollment_token"]
            assert raw_token not in detail_json


def test_unbind_audit_failure_rolls_back_every_mutation(
    app, monkeypatch
):
    from app.services import student_admin

    class_id, student_id, _ = _bound_enrolled_student(app)
    active_id, _ = _lifecycle_template_ids(app, student_id)
    with app.app_context():
        db.session.add(
            EnrollmentToken(
                student_id=student_id,
                token_hash="d" * 64,
                expires_at=datetime(2099, 1, 1),
            )
        )
        db.session.commit()
        teacher_id = db.session.execute(db.select(Teacher.id)).scalar_one()

        def fail_audit(*args, **kwargs):
            raise RuntimeError("audit unavailable")

        monkeypatch.setattr(student_admin, "write_audit", fail_audit)
        with pytest.raises(RuntimeError, match="audit unavailable"):
            student_admin.unbind_student(
                teacher_id,
                class_id,
                student_id,
                "回滚测试",
            )

        assert db.session.execute(
            db.select(WechatIdentity).filter_by(student_id=student_id)
        ).scalar_one_or_none() is not None
        assert db.session.execute(
            db.select(EnrollmentToken).filter_by(student_id=student_id)
        ).scalar_one_or_none() is not None
        assert db.session.get(FaceTemplate, active_id).status == "active"
        assert db.session.execute(db.select(AuditLog)).all() == []


def test_activation_audit_failure_rolls_back_status_change(
    app, monkeypatch
):
    from app.services import student_admin

    class_id, student_id, _ = _bound_enrolled_student(app)
    _, inactive_id = _lifecycle_template_ids(app, student_id)
    with app.app_context():
        teacher_id = db.session.execute(db.select(Teacher.id)).scalar_one()

        def fail_audit(*args, **kwargs):
            raise RuntimeError("audit unavailable")

        monkeypatch.setattr(student_admin, "write_audit", fail_audit)
        with pytest.raises(RuntimeError, match="audit unavailable"):
            student_admin.activate_template(
                teacher_id,
                class_id,
                student_id,
                inactive_id,
                "回滚测试",
            )

        assert db.session.get(FaceTemplate, inactive_id).status == "inactive"
        assert db.session.execute(db.select(AuditLog)).all() == []


def test_re_enrollment_token_failure_rolls_back_template_changes(
    app, monkeypatch
):
    from app.services import student_admin

    class_id, student_id, _ = _bound_enrolled_student(app)
    active_id, _ = _lifecycle_template_ids(app, student_id)
    with app.app_context():
        teacher_id = db.session.execute(db.select(Teacher.id)).scalar_one()

        def fail_token(*args, **kwargs):
            raise RuntimeError("token unavailable")

        monkeypatch.setattr(
            student_admin,
            "issue_enrollment_token",
            fail_token,
        )
        with pytest.raises(RuntimeError, match="token unavailable"):
            student_admin.request_re_enrollment(
                teacher_id,
                class_id,
                student_id,
                "回滚测试",
            )

        assert db.session.get(FaceTemplate, active_id).status == "active"
        assert db.session.execute(
            db.select(EnrollmentToken).filter_by(student_id=student_id)
        ).all() == []
        assert db.session.execute(db.select(AuditLog)).all() == []


def test_re_enrollment_issue_failure_rolls_back_token_rotation(
    app, monkeypatch
):
    from app.services import student_admin

    class_id, student_id, _ = _bound_enrolled_student(app)
    with app.app_context():
        old_raw_token = issue_enrollment_token(str(student_id))
        teacher_id = db.session.execute(db.select(Teacher.id)).scalar_one()

        def fail_after_rotation(*args, **kwargs):
            unused_tokens = db.session.execute(
                db.select(EnrollmentToken).filter_by(
                    student_id=student_id,
                    used_at=None,
                )
            ).all()
            assert unused_tokens == []
            raise RuntimeError("token unavailable")

        monkeypatch.setattr(
            student_admin,
            "issue_enrollment_token",
            fail_after_rotation,
        )
        with pytest.raises(RuntimeError, match="token unavailable"):
            student_admin.request_re_enrollment(
                teacher_id,
                class_id,
                student_id,
                "回滚轮换测试",
            )

        assert (
            consume_enrollment_token(old_raw_token, str(student_id)) is True
        )
