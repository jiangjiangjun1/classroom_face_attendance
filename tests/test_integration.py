from __future__ import annotations

import io
from datetime import timedelta

import pytest
from openpyxl import load_workbook

from app.models import utcnow
from tests.attendance_helpers import (
    configure_attendance_services,
    make_test_image,
)


@pytest.fixture(autouse=True)
def configure_services(app):
    configure_attendance_services(app)


def test_teacher_to_export_full_semester_flow(
    app, logged_in_client, roster_workbook
):
    class_response = logged_in_client.post(
        "/api/v1/classes",
        json={"class_code": "INTEGRATION-01", "name": "集成测试班"},
        headers=logged_in_client.csrf_headers,
    )
    assert class_response.status_code == 200
    class_id = class_response.get_json()["data"]["id"]

    import_response = logged_in_client.post(
        f"/api/v1/classes/{class_id}/roster/import",
        data={"file": (roster_workbook, "roster.xlsx")},
        content_type="multipart/form-data",
        headers=logged_in_client.csrf_headers,
    )
    assert import_response.status_code == 200
    roster = logged_in_client.get(
        f"/api/v1/classes/{class_id}/roster"
    ).get_json()["data"]
    assert len(roster) == 2
    enrolled_student = roster[0]
    manual_student = roster[1]

    token_response = logged_in_client.post(
        "/api/v1/enrollment-tokens",
        json={"student_id": enrolled_student["student_id"]},
        headers=logged_in_client.csrf_headers,
    )
    assert token_response.status_code == 200
    token = token_response.get_json()["data"]["token"]

    task_response = logged_in_client.post(
        "/api/v1/tasks",
        json={
            "class_id": class_id,
            "course_name": "软件工程",
            "start_at": (utcnow() - timedelta(minutes=1)).isoformat() + "Z",
            "end_at": (utcnow() + timedelta(minutes=30)).isoformat() + "Z",
        },
        headers=logged_in_client.csrf_headers,
    )
    assert task_response.status_code == 200
    task = task_response.get_json()["data"]

    student_client = app.test_client()
    assert student_client.post(
        "/api/v1/student/session", json={"code": "integration-wechat"}
    ).status_code == 200
    assert student_client.post(
        "/api/v1/student/bind", json={"token": token}
    ).status_code == 200
    consent = student_client.get("/api/v1/student/consent").get_json()["data"]
    granted = student_client.post(
        "/api/v1/student/consent",
        json={"notice_version": consent["notice_version"], "accepted": True},
    )
    assert granted.status_code == 200
    assert granted.get_json()["data"]["granted_at"].endswith("Z")

    enrollment = student_client.post(
        "/api/v1/faces/enroll",
        data={
            "image": (
                io.BytesIO(make_test_image("integration-face")),
                "face.png",
            )
        },
        content_type="multipart/form-data",
    )
    assert enrollment.status_code == 200
    assert enrollment.get_json()["data"]["dimension"] == 128

    checkin = student_client.post(
        "/api/v1/checkin",
        data={
            "public_id": task["public_id"],
            "image": (
                io.BytesIO(make_test_image("integration-face")),
                "checkin.png",
            ),
        },
        content_type="multipart/form-data",
        headers={"Idempotency-Key": "integration-checkin-1"},
    )
    assert checkin.status_code == 200
    assert checkin.get_json()["data"]["status"] == "present"

    results = logged_in_client.get(
        f"/api/v1/tasks/{task['id']}/attendance"
    )
    assert results.status_code == 200
    result_data = results.get_json()["data"]
    assert result_data["total"] == 2
    statuses = {row["student_id"]: row["status"] for row in result_data["rows"]}
    assert statuses[enrolled_student["student_id"]] == "present"
    assert statuses[manual_student["student_id"]] == "consent_missing"

    adjustment = logged_in_client.post(
        (
            f"/api/v1/tasks/{task['id']}/students/"
            f"{manual_student['student_id']}/adjust"
        ),
        json={"target_status": "excused", "reason": "课程冲突，教师核实"},
        headers=logged_in_client.csrf_headers,
    )
    assert adjustment.status_code == 200
    assert adjustment.get_json()["data"]["status"] == "excused"

    exported = logged_in_client.get(f"/api/v1/tasks/{task['id']}/export")
    assert exported.status_code == 200
    assert exported.mimetype == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    workbook = load_workbook(io.BytesIO(exported.data), data_only=True)
    rows = list(workbook.active.iter_rows(values_only=True))
    assert len(rows) == 3
    assert "present" in {row[3] for row in rows[1:]}
    assert "excused" in {row[3] for row in rows[1:]}

    audit = logged_in_client.get("/api/v1/audit")
    assert audit.status_code == 200
    rendered = audit.get_data(as_text=True)
    assert "attendance.checkin" in rendered
    assert "embedding" not in rendered.lower()
    assert "base64" not in rendered.lower()
