from datetime import timedelta

import pytest

from app.extensions import db
from app.models import (
    ClassGroup,
    ClassStudent,
    EnrollmentToken,
    Student,
    Teacher,
    WechatIdentity,
    utcnow,
)
from app.services.tokens import consume_enrollment_token, issue_enrollment_token
from app.wechat import WechatClient


@pytest.fixture(autouse=True)
def configure_mock_wechat(app):
    app.config.update(
        WECHAT_MODE="mock",
        WECHAT_ALLOW_MOCK=True,
    )


def _create_student(app, student_no: str = "2550307103", name: str = "陈思远"):
    with app.app_context():
        teacher = db.session.execute(db.select(Teacher)).scalar_one()
        class_group = ClassGroup(
            class_code=f"CLASS-{student_no}",
            name="测试班",
            teacher_id=teacher.id,
        )
        student = Student(student_no=student_no, name=name)
        db.session.add_all([class_group, student])
        db.session.flush()
        db.session.add(
            ClassStudent(class_id=class_group.id, student_id=student.id)
        )
        db.session.commit()
        return student.id


def _issue_token(logged_in_client, student_id: int) -> str:
    response = logged_in_client.post(
        "/api/v1/enrollment-tokens",
        json={"student_id": student_id},
        headers=logged_in_client.csrf_headers,
    )
    assert response.status_code == 200
    return response.get_json()["data"]["token"]


def _student_client(app, code: str):
    client = app.test_client()
    response = client.post("/api/v1/student/session", json={"code": code})
    assert response.status_code == 200
    return client


def test_wechat_mock_exchange_is_deterministic_without_real_credentials():
    client = WechatClient(mode="mock")

    first = client.exchange_code("test-login-code")
    second = client.exchange_code("test-login-code")
    other = client.exchange_code("other-login-code")

    assert first == second
    assert first != other
    assert len(first) == 64


def test_student_session_reports_unbound_wechat_identity(client):
    response = client.post(
        "/api/v1/student/session",
        json={"code": "wx-session-code"},
    )

    assert response.status_code == 200
    assert response.get_json()["data"] == {"bound": False}
    current = client.get("/api/v1/student/session")
    assert current.get_json()["data"] == {"bound": False}


def test_one_time_token_binds_wechat_identity_to_one_student(
    app, logged_in_client
):
    student_id = _create_student(app)
    token = _issue_token(logged_in_client, student_id)
    student_client = _student_client(app, "wx-student-a")

    response = student_client.post(
        "/api/v1/student/bind",
        json={"token": token},
    )

    assert response.status_code == 200
    assert response.get_json()["data"]["student_no"] == "2550307103"
    assert student_client.get("/api/v1/student/session").get_json()["data"]["bound"]
    with app.app_context():
        identity = db.session.execute(db.select(WechatIdentity)).scalar_one()
        assert identity.student_id == student_id
        used_token = db.session.execute(db.select(EnrollmentToken)).scalar_one()
        assert used_token.token_hash != token
        assert used_token.used_at is not None

    second_client = _student_client(app, "wx-student-b")
    reused = second_client.post(
        "/api/v1/student/bind",
        json={"token": token},
    )

    assert reused.status_code == 410
    assert reused.get_json()["code"] == 40004


def test_openid_cannot_bind_a_second_student_and_token_is_rolled_back(
    app, logged_in_client
):
    first_id = _create_student(app, "2550307103", "陈思远")
    second_id = _create_student(app, "2550307104", "林可欣")
    first_token = _issue_token(logged_in_client, first_id)
    second_token = _issue_token(logged_in_client, second_id)

    original_client = _student_client(app, "wx-same-identity")
    assert (
        original_client.post(
            "/api/v1/student/bind", json={"token": first_token}
        ).status_code
        == 200
    )

    conflicting_client = _student_client(app, "wx-same-identity")
    conflict = conflicting_client.post(
        "/api/v1/student/bind",
        json={"token": second_token},
    )

    assert conflict.status_code == 409
    with app.app_context():
        second_token_row = db.session.execute(
            db.select(EnrollmentToken).filter_by(student_id=second_id)
        ).scalar_one()
        assert second_token_row.used_at is None

    retry_client = _student_client(app, "wx-student-c")
    retry = retry_client.post(
        "/api/v1/student/bind",
        json={"token": second_token},
    )
    assert retry.status_code == 200


def test_student_cannot_bind_a_second_wechat_identity(
    app, logged_in_client
):
    student_id = _create_student(app)
    first_token = _issue_token(logged_in_client, student_id)
    second_token = _issue_token(logged_in_client, student_id)
    first_client = _student_client(app, "wx-first-identity")
    assert (
        first_client.post(
            "/api/v1/student/bind",
            json={"token": first_token},
        ).status_code
        == 200
    )

    second_client = _student_client(app, "wx-second-identity")
    response = second_client.post(
        "/api/v1/student/bind",
        json={"token": second_token},
    )

    assert response.status_code == 409
    with app.app_context():
        identities = db.session.execute(db.select(WechatIdentity)).scalars().all()
        assert len(identities) == 1


def test_student_binding_endpoint_requires_wechat_session(app):
    response = app.test_client().post(
        "/api/v1/student/bind",
        json={"token": "not-a-token"},
    )

    assert response.status_code == 401
    assert response.get_json()["code"] == 10002


def test_teacher_can_issue_token_when_student_is_in_multiple_classes(
    app, logged_in_client
):
    student_id = _create_student(app)
    with app.app_context():
        teacher = db.session.execute(db.select(Teacher)).scalar_one()
        second_class = ClassGroup(
            class_code="CLASS-SECOND",
            name="第二个班级",
            teacher_id=teacher.id,
        )
        db.session.add(second_class)
        db.session.flush()
        db.session.add(
            ClassStudent(class_id=second_class.id, student_id=student_id)
        )
        db.session.commit()

    response = logged_in_client.post(
        "/api/v1/enrollment-tokens",
        json={"student_id": student_id},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 200
    assert len(response.get_json()["data"]["token"]) >= 64


def test_enrollment_token_response_is_not_cacheable(
    app, logged_in_client
):
    student_id = _create_student(app, student_no="TOKEN-NO-STORE-1")

    response = logged_in_client.post(
        "/api/v1/enrollment-tokens",
        json={"student_id": student_id},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"


def test_enrollment_tokens_fail_closed_when_wrong_expired_or_reused(app):
    with app.app_context():
        student = Student(student_no="TOKEN-1", name="令牌测试")
        other = Student(student_no="TOKEN-2", name="其他测试")
        db.session.add_all([student, other])
        db.session.commit()

        raw_token = issue_enrollment_token(str(student.id))
        assert len(raw_token) >= 64
        assert consume_enrollment_token(raw_token, str(other.id)) is False
        assert consume_enrollment_token(raw_token, str(student.id)) is True
        assert consume_enrollment_token(raw_token, str(student.id)) is False

        expired_token = issue_enrollment_token(str(student.id))
        token_row = db.session.execute(
            db.select(EnrollmentToken)
            .filter_by(student_id=student.id, used_at=None)
            .order_by(EnrollmentToken.id.desc())
        ).scalars().first()
        token_row.expires_at = utcnow() - timedelta(seconds=1)
        db.session.flush()
        assert consume_enrollment_token(expired_token, str(student.id)) is False


def test_token_service_persists_issue_and_consumption_across_contexts(app):
    with app.app_context():
        student = Student(student_no="TOKEN-PERSIST", name="持久化测试")
        db.session.add(student)
        db.session.commit()
        student_id = student.id
        raw_token = issue_enrollment_token(str(student_id))

    with app.app_context():
        assert consume_enrollment_token(raw_token, str(student_id)) is True

    with app.app_context():
        assert consume_enrollment_token(raw_token, str(student_id)) is False
