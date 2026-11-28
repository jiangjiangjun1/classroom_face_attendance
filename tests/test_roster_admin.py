from __future__ import annotations

import json

import pytest
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import AuditLog, ClassStudent, Student, Teacher
from tests.attendance_helpers import create_class, create_student


def test_teacher_adds_one_student_to_owned_class(app, logged_in_client):
    class_id = create_class(app, class_code="ROSTER-ADD")
    response = logged_in_client.post(
        f"/api/v1/classes/{class_id}/roster/students",
        json={"student_no": "WEB-ADD-1", "name": "新增学生"},
        headers=logged_in_client.csrf_headers,
    )
    assert response.status_code == 200
    assert response.get_json()["data"]["student_no"] == "WEB-ADD-1"

    with app.app_context():
        student = db.session.execute(
            db.select(Student).filter_by(student_no="WEB-ADD-1")
        ).scalar_one()
        link = db.session.execute(
            db.select(ClassStudent).filter_by(
                class_id=class_id, student_id=student.id
            )
        ).scalar_one()
        assert link.is_active is True
        audit = db.session.execute(
            db.select(AuditLog).filter_by(event_type="roster.student_added")
        ).scalar_one()
        assert audit.actor_type == "teacher"
        assert audit.resource_type == "student"
        assert audit.resource_id == str(student.id)
        assert json.loads(audit.detail_json) == {"class_id": class_id}


def test_teacher_edits_name_and_ignores_attempted_student_number_change(
    app, logged_in_client
):
    class_id = create_class(app, class_code="ROSTER-EDIT")
    student_id = create_student(
        app, class_id=class_id, student_no="WEB-EDIT-1", name="原姓名"
    )
    response = logged_in_client.patch(
        f"/api/v1/classes/{class_id}/roster/students/{student_id}",
        json={"student_no": "WEB-CHANGED", "name": "新姓名"},
        headers=logged_in_client.csrf_headers,
    )
    assert response.status_code == 200
    assert response.get_json()["data"]["student_no"] == "WEB-EDIT-1"
    assert response.get_json()["data"]["name"] == "新姓名"

    with app.app_context():
        student = db.session.get(Student, student_id)
        assert student.student_no == "WEB-EDIT-1"
        assert student.name == "新姓名"
        assert (
            db.session.execute(
                db.select(Student).filter_by(student_no="WEB-CHANGED")
            ).scalar_one_or_none()
            is None
        )
        audit = db.session.execute(
            db.select(AuditLog).filter_by(event_type="roster.student_updated")
        ).scalar_one()
        assert audit.actor_type == "teacher"
        assert audit.resource_type == "student"
        assert audit.resource_id == str(student_id)
        assert json.loads(audit.detail_json) == {"class_id": class_id}


@pytest.mark.parametrize("method", ["post", "patch"])
def test_roster_admin_rejects_class_owned_by_another_teacher(
    app, logged_in_client, method
):
    with app.app_context():
        other = Teacher(username="roster-other", password_hash="not-used")
        db.session.add(other)
        db.session.commit()
        other_teacher_id = other.id
    class_id = create_class(
        app, class_code=f"ROSTER-OTHER-{method}", teacher_id=other_teacher_id
    )
    student_id = create_student(
        app, class_id=class_id, student_no=f"ROSTER-OTHER-{method}", name="其他学生"
    )

    if method == "post":
        response = logged_in_client.post(
            f"/api/v1/classes/{class_id}/roster/students",
            json={"student_no": f"ROSTER-NEW-{method}", "name": "越权新增"},
            headers=logged_in_client.csrf_headers,
        )
    else:
        response = logged_in_client.patch(
            f"/api/v1/classes/{class_id}/roster/students/{student_id}",
            json={"name": "越权编辑"},
            headers=logged_in_client.csrf_headers,
        )

    assert response.status_code == 404
    assert response.get_json()["code"] == 10004
    assert response.get_json()["message"] == "班级不存在"
    with app.app_context():
        student = db.session.get(Student, student_id)
        assert student.name == "其他学生"
        assert db.session.execute(db.select(AuditLog)).all() == []


@pytest.mark.parametrize("method", ["post", "patch"])
def test_roster_admin_requires_csrf(app, logged_in_client, method):
    class_id = create_class(app, class_code=f"ROSTER-CSRF-{method}")
    student_id = create_student(
        app, class_id=class_id, student_no=f"ROSTER-CSRF-{method}", name="原姓名"
    )

    if method == "post":
        response = logged_in_client.post(
            f"/api/v1/classes/{class_id}/roster/students",
            json={"student_no": f"ROSTER-CSRF-NEW-{method}", "name": "新增学生"},
        )
    else:
        response = logged_in_client.patch(
            f"/api/v1/classes/{class_id}/roster/students/{student_id}",
            json={"name": "新姓名"},
        )

    assert response.status_code == 403
    assert response.get_json()["code"] == 10003
    with app.app_context():
        student = db.session.get(Student, student_id)
        assert student.name == "原姓名"
        assert db.session.execute(db.select(AuditLog)).all() == []


def test_add_rejects_existing_student_number_with_different_name(
    app, logged_in_client
):
    class_id = create_class(app, class_code="ROSTER-CONFLICT")
    create_student(
        app,
        class_id=class_id,
        student_no="ROSTER-CONFLICT-1",
        name="已有姓名",
    )

    response = logged_in_client.post(
        f"/api/v1/classes/{class_id}/roster/students",
        json={"student_no": "ROSTER-CONFLICT-1", "name": "冲突姓名"},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 409
    assert response.get_json()["code"] == 10001
    assert response.get_json()["message"] == "学号与已有学生冲突"
    with app.app_context():
        assert db.session.execute(db.select(AuditLog)).all() == []


def test_add_rejects_inactive_student_number(app, logged_in_client):
    class_id = create_class(app, class_code="ROSTER-INACTIVE")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="ROSTER-INACTIVE-1",
        name="停用学生",
    )
    with app.app_context():
        db.session.get(Student, student_id).status = "inactive"
        db.session.commit()

    response = logged_in_client.post(
        f"/api/v1/classes/{class_id}/roster/students",
        json={"student_no": "ROSTER-INACTIVE-1", "name": "停用学生"},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 409
    assert response.get_json()["message"] == "学号与已有学生冲突"


def test_add_rejects_student_already_active_in_class(
    app, logged_in_client
):
    class_id = create_class(app, class_code="ROSTER-DUPLICATE")
    create_student(
        app,
        class_id=class_id,
        student_no="ROSTER-DUPLICATE-1",
        name="重复学生",
    )

    response = logged_in_client.post(
        f"/api/v1/classes/{class_id}/roster/students",
        json={"student_no": "ROSTER-DUPLICATE-1", "name": "重复学生"},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 409
    assert response.get_json()["message"] == "学生已在班级名单中"


def test_add_reactivates_inactive_class_membership(app, logged_in_client):
    class_id = create_class(app, class_code="ROSTER-REACTIVATE")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="ROSTER-REACTIVATE-1",
        name="返回学生",
    )
    with app.app_context():
        link = db.session.execute(
            db.select(ClassStudent).filter_by(
                class_id=class_id, student_id=student_id
            )
        ).scalar_one()
        link.is_active = False
        link.inactive_at = link.created_at
        db.session.commit()
        link_id = link.id

    response = logged_in_client.post(
        f"/api/v1/classes/{class_id}/roster/students",
        json={"student_no": "ROSTER-REACTIVATE-1", "name": "返回学生"},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 200
    assert response.get_json()["data"]["student_id"] == student_id
    with app.app_context():
        link = db.session.get(ClassStudent, link_id)
        assert link.is_active is True
        assert link.inactive_at is None
        assert (
            db.session.execute(
                db.select(AuditLog).filter_by(
                    event_type="roster.student_added"
                )
            ).scalar_one()
            is not None
        )


def test_edit_requires_active_membership_in_owned_class(
    app, logged_in_client
):
    target_class_id = create_class(app, class_code="ROSTER-EDIT-TARGET")
    other_class_id = create_class(app, class_code="ROSTER-EDIT-OTHER")
    student_id = create_student(
        app,
        class_id=other_class_id,
        student_no="ROSTER-EDIT-OTHER-1",
        name="其他班学生",
    )
    with app.app_context():
        db.session.add(
            ClassStudent(
                class_id=target_class_id,
                student_id=student_id,
                is_active=False,
            )
        )
        db.session.commit()

    response = logged_in_client.patch(
        f"/api/v1/classes/{target_class_id}/roster/students/{student_id}",
        json={"name": "不应修改"},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 404
    assert response.get_json()["code"] == 10004
    assert response.get_json()["message"] == "学生不在班级名单中"
    with app.app_context():
        assert db.session.get(Student, student_id).name == "其他班学生"
        assert db.session.execute(db.select(AuditLog)).all() == []


@pytest.mark.parametrize(
    "path_template,payload",
    [
        ("/roster/students", {"student_no": "", "name": "无学号"}),
        ("/roster/students", {"student_no": "ROSTER-BLANK", "name": "   "}),
    ],
)
def test_add_requires_student_number_and_name(
    app, logged_in_client, path_template, payload
):
    class_id = create_class(app, class_code="ROSTER-VALIDATE-ADD")

    response = logged_in_client.post(
        f"/api/v1/classes/{class_id}{path_template}",
        json=payload,
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 400
    assert response.get_json()["message"] == "学号和姓名不能为空"
    with app.app_context():
        assert db.session.execute(db.select(Student)).all() == []
        assert db.session.execute(db.select(AuditLog)).all() == []


def test_edit_requires_non_empty_name(app, logged_in_client):
    class_id = create_class(app, class_code="ROSTER-VALIDATE-EDIT")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="ROSTER-VALIDATE-EDIT-1",
        name="原姓名",
    )

    response = logged_in_client.patch(
        f"/api/v1/classes/{class_id}/roster/students/{student_id}",
        json={"name": "   "},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 400
    assert response.get_json()["code"] == 10001
    with app.app_context():
        assert db.session.get(Student, student_id).name == "原姓名"
        assert db.session.execute(db.select(AuditLog)).all() == []


@pytest.mark.parametrize(
    "payload",
    [
        {"student_no": None, "name": None},
        {"student_no": 1001, "name": "数字学号"},
        {"student_no": "ROSTER-TYPE", "name": ["列表姓名"]},
    ],
)
def test_add_rejects_non_string_fields(app, logged_in_client, payload):
    class_id = create_class(app, class_code="ROSTER-VALIDATE-TYPE")

    response = logged_in_client.post(
        f"/api/v1/classes/{class_id}/roster/students",
        json=payload,
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 400
    assert response.get_json()["code"] == 10001
    assert response.get_json()["message"] == "学号和姓名不能为空"
    with app.app_context():
        assert db.session.execute(db.select(Student)).all() == []
        assert db.session.execute(db.select(AuditLog)).all() == []


@pytest.mark.parametrize("raw_payload", ["null", "[]", '"text"', "42"])
def test_add_rejects_non_object_json(app, logged_in_client, raw_payload):
    class_id = create_class(app, class_code="ROSTER-VALIDATE-SHAPE")

    response = logged_in_client.post(
        f"/api/v1/classes/{class_id}/roster/students",
        data=raw_payload,
        content_type="application/json",
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 400
    assert response.get_json()["code"] == 10001
    with app.app_context():
        assert db.session.execute(db.select(Student)).all() == []
        assert db.session.execute(db.select(AuditLog)).all() == []


@pytest.mark.parametrize(
    "payload",
    [
        {"name": None},
        {"name": 123},
        {"name": ["列表姓名"]},
    ],
)
def test_edit_rejects_non_string_name(app, logged_in_client, payload):
    class_id = create_class(app, class_code="ROSTER-VALIDATE-EDIT-TYPE")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="ROSTER-VALIDATE-EDIT-TYPE-1",
        name="原姓名",
    )

    response = logged_in_client.patch(
        f"/api/v1/classes/{class_id}/roster/students/{student_id}",
        json=payload,
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 400
    assert response.get_json()["code"] == 10001
    assert response.get_json()["message"] == "姓名不能为空"
    with app.app_context():
        assert db.session.get(Student, student_id).name == "原姓名"
        assert db.session.execute(db.select(AuditLog)).all() == []


@pytest.mark.parametrize("raw_payload", ["null", "[]", '"text"', "42"])
def test_edit_rejects_non_object_json(app, logged_in_client, raw_payload):
    class_id = create_class(app, class_code="ROSTER-EDIT-SHAPE")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no="ROSTER-EDIT-SHAPE-1",
        name="原姓名",
    )

    response = logged_in_client.patch(
        f"/api/v1/classes/{class_id}/roster/students/{student_id}",
        data=raw_payload,
        content_type="application/json",
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 400
    assert response.get_json()["code"] == 10001
    with app.app_context():
        assert db.session.get(Student, student_id).name == "原姓名"
        assert db.session.execute(db.select(AuditLog)).all() == []


def _raise_unique_conflict(*args, **kwargs):
    raise IntegrityError(
        "insert",
        {},
        Exception("UNIQUE constraint failed"),
    )


def test_add_maps_student_number_integrity_error_to_conflict(
    app, logged_in_client, monkeypatch
):
    class_id = create_class(app, class_code="ROSTER-RACE-STUDENT")
    original_rollback = db.session.rollback
    rollback_calls = []

    def record_rollback():
        rollback_calls.append(True)
        return original_rollback()

    monkeypatch.setattr(db.session, "flush", _raise_unique_conflict)
    monkeypatch.setattr(db.session, "rollback", record_rollback)

    response = logged_in_client.post(
        f"/api/v1/classes/{class_id}/roster/students",
        json={"student_no": "ROSTER-RACE-STUDENT-1", "name": "并发学生"},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 409
    assert response.get_json()["code"] == 10001
    assert response.get_json()["message"] == "学号与已有学生冲突"
    assert rollback_calls == [True]
    with app.app_context():
        assert db.session.execute(db.select(Student)).all() == []
        assert db.session.execute(db.select(AuditLog)).all() == []


def test_add_maps_class_membership_integrity_error_to_conflict(
    app, logged_in_client, monkeypatch
):
    target_class_id = create_class(app, class_code="ROSTER-RACE-MEMBERSHIP")
    other_class_id = create_class(app, class_code="ROSTER-RACE-OTHER")
    create_student(
        app,
        class_id=other_class_id,
        student_no="ROSTER-RACE-MEMBERSHIP-1",
        name="并发加入",
    )
    original_rollback = db.session.rollback
    rollback_calls = []

    def record_rollback():
        rollback_calls.append(True)
        return original_rollback()

    monkeypatch.setattr(db.session, "flush", _raise_unique_conflict)
    monkeypatch.setattr(db.session, "rollback", record_rollback)

    response = logged_in_client.post(
        f"/api/v1/classes/{target_class_id}/roster/students",
        json={"student_no": "ROSTER-RACE-MEMBERSHIP-1", "name": "并发加入"},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 409
    assert response.get_json()["code"] == 10001
    assert response.get_json()["message"] == "学生已在班级名单中"
    assert rollback_calls == [True]
    with app.app_context():
        assert db.session.execute(db.select(AuditLog)).all() == []
