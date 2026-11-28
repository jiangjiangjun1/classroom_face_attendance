from __future__ import annotations

import pytest

from tests.attendance_helpers import (
    bind_student_client,
    configure_attendance_services,
    create_class,
    create_student,
    issue_token,
)


@pytest.fixture(autouse=True)
def configure_services(app):
    configure_attendance_services(app)


def test_consent_and_enrollment_token_timestamps_are_explicit_utc(
    app, logged_in_client
):
    class_id = create_class(app, class_code="UTC-TIMESTAMPS")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="255039999",
        name="时间测试",
    )
    token_response = logged_in_client.post(
        "/api/v1/enrollment-tokens",
        json={"student_id": student_id},
        headers=logged_in_client.csrf_headers,
    )
    assert token_response.status_code == 200
    assert token_response.get_json()["data"]["expires_at"].endswith("Z")

    token = issue_token(logged_in_client, student_id)
    student_client = app.test_client()
    assert student_client.post(
        "/api/v1/student/session", json={"code": "utc-student"}
    ).status_code == 200
    assert student_client.post(
        "/api/v1/student/bind", json={"token": token}
    ).status_code == 200

    current = student_client.get("/api/v1/student/consent").get_json()["data"]
    granted = student_client.post(
        "/api/v1/student/consent",
        json={
            "notice_version": current["notice_version"],
            "accepted": True,
        },
    )
    assert granted.status_code == 200
    assert granted.get_json()["data"]["granted_at"].endswith("Z")
    fetched = student_client.get("/api/v1/student/consent").get_json()["data"]
    assert fetched["granted_at"].endswith("Z")
