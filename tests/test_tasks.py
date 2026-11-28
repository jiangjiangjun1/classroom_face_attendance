from datetime import datetime, timedelta

from app.extensions import db
from app.models import AttendanceRecord, AttendanceTask, ClassGroup, Teacher, utcnow
from app.services.attendance import task_state
from tests.attendance_helpers import (
    add_student_to_class,
    bind_student_client,
    configure_attendance_services,
    create_class,
    create_encrypted_template,
    create_student,
    create_task,
    grant_consent,
)


def test_task_state_uses_server_time_and_half_open_boundaries():
    start = datetime(2026, 11, 28, 9, 0)
    end = datetime(2026, 11, 28, 9, 15)
    task = AttendanceTask(
        public_id="boundary-task",
        class_id=1,
        teacher_id=1,
        course_name="边界测试",
        start_at=start,
        end_at=end,
    )

    assert task_state(task, start - timedelta(microseconds=1)) == "scheduled"
    assert task_state(task, start) == "open"
    assert task_state(task, end - timedelta(microseconds=1)) == "open"
    assert task_state(task, end) == "closed"
    task.cancelled_at = start
    assert task_state(task, start) == "cancelled"


def test_teacher_can_create_and_list_owned_task_with_qr_payload(
    app, logged_in_client
):
    configure_attendance_services(app)
    class_id = create_class(app, class_code="TASK-OWNED")
    start = utcnow() + timedelta(minutes=5)
    end = start + timedelta(minutes=20)

    response = logged_in_client.post(
        "/api/v1/tasks",
        json={
            "class_id": class_id,
            "course_name": "数据库原理",
            "start_at": start.isoformat() + "Z",
            "end_at": end.isoformat() + "Z",
        },
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 200
    created = response.get_json()["data"]
    assert created["class_id"] == class_id
    assert created["course_name"] == "数据库原理"
    assert created["state"] == "scheduled"
    assert created["public_id"].isdigit() is False
    assert len(created["public_id"]) >= 24
    assert created["start_at"].endswith("Z")
    assert created["end_at"].endswith("Z")
    assert created["qr_payload"] == {
        "public_id": created["public_id"],
        "checkin_path": f"/checkin/{created['public_id']}",
    }

    listed = logged_in_client.get("/api/v1/tasks")
    assert listed.status_code == 200
    rows = listed.get_json()["data"]
    assert [row["id"] for row in rows] == [created["id"]]
    assert rows[0]["public_id"] == created["public_id"]


def test_task_creation_rejects_class_owned_by_another_teacher(
    app, logged_in_client
):
    with app.app_context():
        other = Teacher(username="other-teacher", password_hash="not-used")
        db.session.add(other)
        db.session.flush()
        other_class = ClassGroup(
            class_code="TASK-OTHER",
            name="其他教师班级",
            teacher_id=other.id,
        )
        db.session.add(other_class)
        db.session.commit()
        other_class_id = other_class.id

    response = logged_in_client.post(
        "/api/v1/tasks",
        json={
            "class_id": other_class_id,
            "course_name": "越权任务",
            "start_at": (utcnow() + timedelta(minutes=1)).isoformat() + "Z",
            "end_at": (utcnow() + timedelta(minutes=20)).isoformat() + "Z",
        },
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 404
    assert response.get_json()["code"] == 10004
    with app.app_context():
        assert db.session.execute(db.select(AttendanceTask)).scalar_one_or_none() is None


def test_task_creation_requires_timezone_aware_input(app, logged_in_client):
    class_id = create_class(app, class_code="TASK-TZ-REQUIRED")

    response = logged_in_client.post(
        "/api/v1/tasks",
        json={
            "class_id": class_id,
            "course_name": "无时区任务",
            "start_at": "2026-11-28T09:00:00",
            "end_at": "2026-11-28T09:15:00",
        },
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 400
    assert response.get_json()["code"] == 10001
    assert "必须包含时区" in response.get_json()["message"]
    with app.app_context():
        assert db.session.execute(db.select(AttendanceTask)).scalar_one_or_none() is None


def test_task_creation_normalizes_aware_input_to_utc(app, logged_in_client):
    class_id = create_class(app, class_code="TASK-TZ-NORMALIZE")

    response = logged_in_client.post(
        "/api/v1/tasks",
        json={
            "class_id": class_id,
            "course_name": "上海时区任务",
            "start_at": "2030-11-28T17:00:00+08:00",
            "end_at": "2030-11-28T17:30:00+08:00",
        },
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["start_at"] == "2030-11-28T09:00:00Z"
    assert data["end_at"] == "2030-11-28T09:30:00Z"
    with app.app_context():
        task = db.session.execute(db.select(AttendanceTask)).scalar_one()
        assert task.start_at == datetime(2030, 11, 28, 9, 0)
        assert task.end_at == datetime(2030, 11, 28, 9, 30)


def test_authenticated_student_public_task_lookup_returns_own_status(
    app, logged_in_client
):
    configure_attendance_services(app)
    class_id = create_class(app, class_code="TASK-PUBLIC")
    student_id = create_student(
        app, class_id=class_id, student_no="PUBLIC-1", name="公开查询学生"
    )
    task_id, public_id = create_task(
        app, class_id=class_id, course_name="计算机网络"
    )
    student_client = bind_student_client(
        app, logged_in_client, student_id=student_id, code="task-public-student"
    )
    grant_consent(student_client)
    create_encrypted_template(app, student_id=student_id)

    response = student_client.get(f"/api/v1/tasks/{public_id}")

    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["id"] == task_id
    assert data["public_id"] == public_id
    assert data["course_name"] == "计算机网络"
    assert data["start_at"].endswith("Z")
    assert data["end_at"].endswith("Z")
    assert data["state"] == "open"
    assert data["can_check_in"] is True
    assert data["remaining_seconds"] > 0
    assert data["my_status"] == "absent"

    anonymous = app.test_client().get(f"/api/v1/tasks/{public_id}")
    assert anonymous.status_code == 401
    assert anonymous.get_json()["code"] == 10002


def test_public_task_lookup_marks_student_outside_roster(
    app, logged_in_client
):
    configure_attendance_services(app)
    task_class_id = create_class(app, class_code="TASK-TARGET")
    other_class_id = create_class(app, class_code="TASK-OUTSIDE")
    student_id = create_student(
        app, class_id=other_class_id, student_no="OUTSIDE-1", name="外班学生"
    )
    _, public_id = create_task(app, class_id=task_class_id)
    student_client = bind_student_client(
        app, logged_in_client, student_id=student_id, code="task-outside-student"
    )

    response = student_client.get(f"/api/v1/tasks/{public_id}")

    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["can_check_in"] is False
    assert data["my_status"] == "not_in_roster"


def test_public_task_lookup_reflects_student_checkin_status(
    app, logged_in_client
):
    configure_attendance_services(app)
    class_id = create_class(app, class_code="TASK-STATUS")
    student_id = create_student(
        app, class_id=class_id, student_no="TASK-STATUS-1", name="已签到学生"
    )
    task_id, public_id = create_task(app, class_id=class_id)
    with app.app_context():
        db.session.add(
            AttendanceRecord(
                task_id=task_id,
                student_id=student_id,
                checked_at=utcnow(),
                similarity=1.0,
                model_version="mock-v1",
                status="present",
                source="face_match",
            )
        )
        db.session.commit()
    student_client = bind_student_client(
        app, logged_in_client, student_id=student_id, code="task-status-student"
    )

    response = student_client.get(f"/api/v1/tasks/{public_id}")

    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["my_status"] == "present"
    assert data["can_check_in"] is False
