from __future__ import annotations

import json
from datetime import datetime

import pytest

from app.extensions import db
from app.models import AuditLog, Teacher
from app.security import hash_password


def _teacher_id(app, username: str = "teacher") -> int:
    with app.app_context():
        return db.session.execute(
            db.select(Teacher.id).filter_by(username=username)
        ).scalar_one()


def _add_audit(
    app,
    *,
    teacher_id: int,
    event_type: str,
    detail: dict,
    created_at: datetime,
    resource_type: str = "privacy_request",
) -> int:
    with app.app_context():
        audit = AuditLog(
            event_type=event_type,
            actor_type="teacher",
            actor_id=str(teacher_id),
            resource_type=resource_type,
            resource_id="42",
            result="success",
            request_id=f"audit-filter-{event_type}",
            detail_json=json.dumps(detail),
            created_at=created_at,
        )
        db.session.add(audit)
        db.session.commit()
        return audit.id


def test_audit_filters_are_teacher_scoped(app, logged_in_client):
    owner_id = _teacher_id(app)
    with app.app_context():
        other = Teacher(
            username="audit-filter-other",
            password_hash=hash_password("test-password-123"),
            must_change_password=False,
        )
        db.session.add(other)
        db.session.commit()
        other_id = other.id

    matching_id = _add_audit(
        app,
        teacher_id=owner_id,
        event_type="privacy.requested",
        detail={"reason": "privacy deletion request"},
        created_at=datetime(2026, 6, 1, 8, 30),
    )
    outside_range_id = _add_audit(
        app,
        teacher_id=owner_id,
        event_type="privacy.completed",
        detail={"reason": "privacy deletion complete"},
        created_at=datetime(2027, 1, 1, 0, 0),
    )
    wrong_query_id = _add_audit(
        app,
        teacher_id=owner_id,
        event_type="attendance.exported",
        detail={"course": "software engineering"},
        created_at=datetime(2026, 6, 2, 8, 30),
        resource_type="attendance_task",
    )
    other_teacher_id = _add_audit(
        app,
        teacher_id=other_id,
        event_type="privacy.requested",
        detail={"reason": "privacy deletion request"},
        created_at=datetime(2026, 6, 3, 8, 30),
    )

    response = logged_in_client.get(
        "/api/v1/audit"
        f"?q=privacy&actor_id={owner_id}"
        "&start_at=2026-01-01T00:00:00Z"
        "&end_at=2026-12-31T23:59:59Z"
    )

    assert response.status_code == 200
    identifiers = {item["id"] for item in response.get_json()["data"]}
    assert identifiers == {matching_id}
    assert outside_range_id not in identifiers
    assert wrong_query_id not in identifiers
    assert other_teacher_id not in identifiers


@pytest.mark.parametrize(
    "query",
    [
        "start_at=not-a-date",
        "start_at=2026-01-01T00:00:00",
        "end_at=not-a-date",
        "end_at=2026-12-31T23:59:59",
    ],
)
def test_audit_rejects_invalid_or_naive_filter_dates(
    logged_in_client, query
):
    response = logged_in_client.get(f"/api/v1/audit?{query}")

    assert response.status_code == 400
    assert response.get_json()["code"] == 10001


def test_audit_page_renders_filters_and_privacy_table(logged_in_client):
    response = logged_in_client.get("/admin/audit")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'id="audit-filter-form"' in body
    assert 'id="audit-table"' in body
    assert 'id="privacy-request-table"' in body
    assert "原图" in body
    assert "/static/admin/audit.js" in body
    for field_id in (
        "audit-query",
        "audit-event-type",
        "audit-start-at",
        "audit-end-at",
        "audit-actor-id",
    ):
        assert f'id="{field_id}"' in body
    for state_id in (
        "audit-loading",
        "audit-empty",
        "audit-error",
        "privacy-loading",
        "privacy-empty",
        "privacy-error",
    ):
        assert f'id="{state_id}"' in body
    assert "导出" not in body


def test_audit_page_redirects_anonymous_users(client):
    response = client.get("/admin/audit")

    assert response.status_code == 302
    assert response.headers["Location"] == "/admin/login"


def test_audit_module_loads_both_sources_and_applies_server_filters(client):
    response = client.get("/static/admin/audit.js")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    for fragment in (
        '"/api/v1/audit"',
        '"/api/v1/privacy/requests"',
        "Promise.all",
        "URLSearchParams",
        "start_at",
        "end_at",
        "actor_id",
        "event_type",
        "audit-loading",
        "audit-empty",
        "audit-error",
        "privacy-loading",
        "privacy-empty",
        "privacy-error",
        "textContent",
        "已脱敏",
        "原图",
    ):
        assert fragment in body
    assert "/export" not in body
    assert "audit-export" not in body


def test_audit_module_renders_text_status_labels(client):
    body = client.get("/static/admin/audit.js").get_data(as_text=True)

    for label in (
        "成功",
        "失败",
        "已拒绝",
        "待处理",
        "已完成",
        "删除",
    ):
        assert label in body
