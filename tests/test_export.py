from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO

from openpyxl import load_workbook

from app.exporter import export_attendance
from app.extensions import db
from app.models import (
    AttendanceRecord,
    ClassGroup,
    ConsentRecord,
    ManualAdjustment,
    Teacher,
    utcnow,
)
from app.security import hash_password
from tests.attendance_helpers import (
    configure_attendance_services,
    create_class,
    create_encrypted_template,
    create_student,
    create_task,
)


def _fixture_for_export(app, *, prefix: str = "EXPORT"):
    configure_attendance_services(app)
    class_id = create_class(app, class_code=prefix)
    task_id, public_id = create_task(
        app,
        class_id=class_id,
        course_name="=HYPERLINK(\"https://invalid.example\")",
    )
    present_id = create_student(
        app,
        class_id=class_id,
        student_no=f"{prefix}-1",
        name='+SUM(1,1)',
    )
    missing_id = create_student(
        app,
        class_id=class_id,
        student_no=f"{prefix}-2",
        name="-2+3",
    )
    adjusted_id = create_student(
        app,
        class_id=class_id,
        student_no=f"{prefix}-3",
        name="@CMD",
    )
    with app.app_context():
        teacher_id = db.session.execute(db.select(Teacher)).scalar_one().id
        db.session.add(
            ConsentRecord(
                student_id=present_id,
                notice_version="2026-11-28-v1",
                granted_at=utcnow(),
            )
        )
        db.session.add(
            AttendanceRecord(
                task_id=task_id,
                student_id=present_id,
                checked_at=utcnow(),
                similarity=0.96,
                model_version="mock-v1",
                status="present",
                source="face_match",
            )
        )
        db.session.add(
            ManualAdjustment(
                task_id=task_id,
                student_id=adjusted_id,
                old_status="absent",
                new_status="excused",
                reason='=WEBSERVICE("https://invalid.example")',
                teacher_id=teacher_id,
            )
        )
        db.session.commit()
    create_encrypted_template(app, student_id=present_id)
    return task_id, public_id


def test_xlsx_export_contains_full_roster_and_protects_formula_cells(app):
    task_id, public_id = _fixture_for_export(app)

    with app.app_context():
        payload = export_attendance(task_id)

    assert isinstance(payload, bytes)
    workbook = load_workbook(BytesIO(payload), data_only=False)
    sheet = workbook.active
    values = list(sheet.iter_rows(values_only=False))
    headers = [cell.value for cell in values[0]]
    assert headers[:5] == [
        "学号",
        "姓名",
        "考勤状态",
        "状态代码",
        "记录来源",
    ]
    assert len(values) == 4
    assert sheet.cell(row=2, column=7).value == public_id
    assert [sheet.cell(row=row, column=4).value for row in (2, 3, 4)] == [
        "present",
        "consent_missing",
        "excused",
    ]
    assert [sheet.cell(row=row, column=3).value for row in (2, 3, 4)] == [
        "已签到",
        "未同意",
        "免考勤",
    ]

    all_values = [
        cell.value
        for row in sheet.iter_rows()
        for cell in row
        if cell.value is not None
    ]
    assert '=HYPERLINK("https://invalid.example")' not in all_values
    assert "+SUM(1,1)" not in all_values
    assert "-2+3" not in all_values
    assert "@CMD" not in all_values
    assert '=WEBSERVICE("https://invalid.example")' not in all_values
    assert any(str(value).startswith("'=") for value in all_values)
    assert all(cell.data_type != "f" for row in sheet.iter_rows() for cell in row)


def test_export_preserves_generated_public_id_starting_with_dash(
    app, monkeypatch
):
    monkeypatch.setattr(
        "tests.attendance_helpers.secrets.token_urlsafe",
        lambda _: "-trusted-task-public-id",
    )
    task_id, public_id = _fixture_for_export(app, prefix="EXPORT-DASH-ID")
    assert public_id == "-trusted-task-public-id"

    with app.app_context():
        payload = export_attendance(task_id)

    sheet = load_workbook(BytesIO(payload), data_only=False).active
    public_id_cell = sheet.cell(row=2, column=7)
    assert public_id_cell.value == public_id
    assert public_id_cell.data_type != "f"
    assert sheet.cell(row=2, column=2).value == "'+SUM(1,1)"


def test_export_route_downloads_teacher_owned_workbook(app, logged_in_client):
    task_id, _ = _fixture_for_export(app, prefix="EXPORT-ROUTE")

    response = logged_in_client.get(f"/api/v1/tasks/{task_id}/export")

    assert response.status_code == 200
    assert (
        response.mimetype
        == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert "attachment" in response.headers["Content-Disposition"]
    workbook = load_workbook(BytesIO(response.data), data_only=False)
    assert workbook.active.max_row == 4


def test_export_route_rejects_non_owner(app, logged_in_client):
    with app.app_context():
        other = Teacher(
            username="export-other",
            password_hash=hash_password("test-password-123"),
        )
        db.session.add(other)
        db.session.flush()
        class_group = ClassGroup(
            class_code="EXPORT-OTHER",
            name="其他导出班",
            teacher_id=other.id,
        )
        db.session.add(class_group)
        db.session.commit()
        other_id = other.id
        other_class_id = class_group.id
    task_id, _ = create_task(
        app,
        class_id=other_class_id,
        teacher_id=other_id,
        course_name="越权导出",
    )

    response = logged_in_client.get(f"/api/v1/tasks/{task_id}/export")

    assert response.status_code == 404
    assert response.get_json()["code"] == 10004


def test_export_renders_known_utc_timestamp_as_asia_shanghai(app):
    configure_attendance_services(app)
    class_id = create_class(app, class_code="EXPORT-TZ")
    student_id = create_student(
        app, class_id=class_id, student_no="EXPORT-TZ-1", name="时区学生"
    )
    task_id, _ = create_task(app, class_id=class_id)
    known_utc = datetime(2026, 11, 28, 1, 2, 3, tzinfo=timezone.utc)
    with app.app_context():
        db.session.add(
            ConsentRecord(
                student_id=student_id,
                notice_version="2026-11-28-v1",
                granted_at=known_utc,
            )
        )
        db.session.add(
            AttendanceRecord(
                task_id=task_id,
                student_id=student_id,
                checked_at=known_utc,
                similarity=0.99,
                model_version="mock-v1",
                status="present",
                source="face_match",
            )
        )
        db.session.commit()
    create_encrypted_template(app, student_id=student_id)

    with app.app_context():
        workbook = load_workbook(
            BytesIO(export_attendance(task_id)), data_only=False
        )

    assert workbook.active.cell(row=2, column=8).value == (
        "2026-11-28 09:02:03+08:00"
    )
