from __future__ import annotations

import io
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

import app.services.attendance as attendance_module
from app import create_app
from app.extensions import db
from app.models import (
    AttendanceAttempt,
    AttendanceRecord,
    ClassStudent,
    ConsentRecord,
    Student,
    Teacher,
    utcnow,
)
from app.services.attendance import CheckInResult, check_in
from app.services.face import MockFaceEngine
from tests.attendance_helpers import (
    TEST_TEMPLATE_KEY,
    bind_student_client,
    configure_attendance_services,
    create_class,
    create_encrypted_template,
    create_student,
    create_task,
    enroll,
    grant_consent,
)


class CountingEngine(MockFaceEngine):
    def __init__(self) -> None:
        super().__init__(model_version="mock-v1")
        self.calls = 0

    def extract(self, image_bytes: bytes) -> list[float]:
        self.calls += 1
        return super().extract(image_bytes)


def _post_checkin(
    client,
    public_id: str,
    *,
    idempotency_key: str = "checkin-key-1",
    image_bytes: bytes = b"mock face image",
    request_id: str | None = None,
):
    headers = {"Idempotency-Key": idempotency_key}
    if request_id is not None:
        headers["X-Request-ID"] = request_id
    return client.post(
        "/api/v1/checkin",
        data={
            "public_id": public_id,
            "image": (io.BytesIO(image_bytes), "checkin.jpg"),
        },
        headers=headers,
        content_type="multipart/form-data",
    )


def _student_with_task(
    app,
    logged_in_client,
    *,
    student_no: str,
    class_code: str,
    code: str,
    task_class_id: int | None = None,
):
    class_id = task_class_id or create_class(app, class_code=class_code)
    student_id = create_student(
        app,
        class_id=class_id,
        student_no=student_no,
        name="打卡学生",
    )
    task_id, public_id = create_task(app, class_id=class_id)
    student_client = bind_student_client(
        app, logged_in_client, student_id=student_id, code=code
    )
    return student_id, task_id, public_id, student_client, class_id


def test_checkin_requires_authenticated_student(app):
    response = _post_checkin(app.test_client(), "public-task")

    assert response.status_code == 401
    assert response.get_json()["code"] == 10002


@pytest.mark.parametrize(
    ("window", "expected_code"),
    [
        ("early", 20001),
        ("expired", 20002),
        ("cancelled", 20003),
    ],
)
def test_task_state_rejections_precede_face_inference(
    app, logged_in_client, monkeypatch, window, expected_code
):
    configure_attendance_services(app)
    fixed_now = utcnow()
    monkeypatch.setattr(attendance_module, "utcnow", lambda: fixed_now)
    class_id = create_class(app, class_code=f"CHECK-{window}")
    student_id = create_student(
        app,
        class_id=class_id,
        student_no=f"CHECK-{window}",
        name="状态测试",
    )
    if window == "early":
        start_at = fixed_now + timedelta(minutes=5)
        end_at = fixed_now + timedelta(minutes=20)
        cancelled_at = None
    elif window == "expired":
        start_at = fixed_now - timedelta(minutes=20)
        end_at = fixed_now
        cancelled_at = None
    else:
        start_at = fixed_now - timedelta(minutes=5)
        end_at = fixed_now + timedelta(minutes=20)
        cancelled_at = fixed_now - timedelta(minutes=1)
    _, public_id = create_task(
        app,
        class_id=class_id,
        start_at=start_at,
        end_at=end_at,
        cancelled_at=cancelled_at,
    )
    student_client = bind_student_client(
        app,
        logged_in_client,
        student_id=student_id,
        code=f"check-state-{window}",
    )
    engine = CountingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine

    response = _post_checkin(student_client, public_id)

    assert response.status_code == 409
    assert response.get_json()["code"] == expected_code
    assert engine.calls == 0
    with app.app_context():
        assert db.session.execute(db.select(AttendanceAttempt)).all() == []
        assert db.session.execute(db.select(AttendanceRecord)).all() == []


def test_out_of_class_student_is_rejected_before_face_inference(
    app, logged_in_client
):
    configure_attendance_services(app)
    target_class_id = create_class(app, class_code="CHECK-TARGET")
    other_class_id = create_class(app, class_code="CHECK-OTHER")
    student_id = create_student(
        app,
        class_id=other_class_id,
        student_no="CHECK-OUTSIDE",
        name="外班打卡学生",
    )
    _, public_id = create_task(app, class_id=target_class_id)
    student_client = bind_student_client(
        app,
        logged_in_client,
        student_id=student_id,
        code="check-outside-student",
    )
    engine = CountingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine

    response = _post_checkin(student_client, public_id)

    assert response.status_code == 403
    assert response.get_json()["code"] == 20004
    assert engine.calls == 0
    with app.app_context():
        assert db.session.execute(db.select(AttendanceRecord)).all() == []


def test_consent_precedes_template_and_model_checks(app, logged_in_client):
    configure_attendance_services(app)
    student_id, _, public_id, student_client, _ = _student_with_task(
        app,
        logged_in_client,
        student_no="CHECK-CONSENT",
        class_code="CHECK-CONSENT",
        code="check-consent-student",
    )
    create_encrypted_template(app, student_id=student_id)
    engine = CountingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine

    response = _post_checkin(student_client, public_id)

    assert response.status_code == 409
    assert response.get_json()["code"] == 30006
    assert engine.calls == 0


def test_missing_or_incompatible_template_is_rejected_before_inference(
    app, logged_in_client
):
    configure_attendance_services(app)
    student_id, _, public_id, student_client, _ = _student_with_task(
        app,
        logged_in_client,
        student_no="CHECK-TEMPLATE",
        class_code="CHECK-TEMPLATE",
        code="check-template-student",
    )
    grant_consent(student_client)
    create_encrypted_template(
        app, student_id=student_id, model_version="old-model-v0"
    )
    engine = CountingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine

    response = _post_checkin(student_client, public_id)

    assert response.status_code == 409
    assert response.get_json()["code"] == 30004
    assert engine.calls == 0


def test_matching_face_creates_one_attempt_and_one_record(
    app, logged_in_client
):
    configure_attendance_services(app)
    student_id, task_id, public_id, student_client, _ = _student_with_task(
        app,
        logged_in_client,
        student_no="CHECK-SUCCESS",
        class_code="CHECK-SUCCESS",
        code="check-success-student",
    )
    grant_consent(student_client)
    enroll(student_client, b"enrolled face")

    response = _post_checkin(
        student_client, public_id, image_bytes=b"enrolled face"
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body["code"] == 0
    assert body["data"]["status"] == "present"
    assert body["data"]["duplicate"] is False
    assert body["data"]["source"] == "face_match"
    assert body["data"]["similarity"] == pytest.approx(1.0)
    with app.app_context():
        record = db.session.execute(db.select(AttendanceRecord)).scalar_one()
        attempt = db.session.execute(db.select(AttendanceAttempt)).scalar_one()
        assert record.task_id == task_id
        assert record.student_id == student_id
        assert record.status == "present"
        assert attempt.result_status == "present"
        assert attempt.request_id == "checkin-key-1"
        assert "image" not in record.__dict__
        assert "image" not in attempt.__dict__


def test_checkin_preserves_request_correlation_id(app, logged_in_client):
    configure_attendance_services(app)
    student_id, _, public_id, student_client, _ = _student_with_task(
        app,
        logged_in_client,
        student_no="CHECK-REQUEST-ID",
        class_code="CHECK-REQUEST-ID",
        code="check-request-id-student",
    )
    grant_consent(student_client)
    create_encrypted_template(app, student_id=student_id, image_bytes=b"same face")

    response = _post_checkin(
        student_client,
        public_id,
        idempotency_key="idempotency-separate",
        image_bytes=b"same face",
        request_id="correlation-id-123",
    )

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "correlation-id-123"
    assert response.get_json()["request_id"] == "correlation-id-123"
    assert (
        response.get_json()["data"]["request_id"] == "idempotency-separate"
    )


def test_face_mismatch_retains_each_failed_attempt_without_records(
    app, logged_in_client
):
    configure_attendance_services(app)
    student_id, _, public_id, student_client, _ = _student_with_task(
        app,
        logged_in_client,
        student_no="CHECK-MISMATCH",
        class_code="CHECK-MISMATCH",
        code="check-mismatch-student",
    )
    grant_consent(student_client)
    create_encrypted_template(app, student_id=student_id, image_bytes=b"enrolled")

    first = _post_checkin(
        student_client,
        public_id,
        idempotency_key="mismatch-1",
        image_bytes=b"different face",
    )
    second = _post_checkin(
        student_client,
        public_id,
        idempotency_key="mismatch-2",
        image_bytes=b"another different face",
    )

    assert first.status_code == 422
    assert first.get_json()["code"] == 30005
    assert second.status_code == 422
    with app.app_context():
        attempts = db.session.execute(
            db.select(AttendanceAttempt).order_by(AttendanceAttempt.id)
        ).scalars().all()
        assert [row.result_status for row in attempts] == [
            "recognition_failed",
            "recognition_failed",
        ]
        assert [row.request_id for row in attempts] == ["mismatch-1", "mismatch-2"]
        assert db.session.execute(db.select(AttendanceRecord)).all() == []


def test_same_idempotency_key_returns_first_result_without_reinference(
    app, logged_in_client
):
    configure_attendance_services(app)
    student_id, _, public_id, student_client, _ = _student_with_task(
        app,
        logged_in_client,
        student_no="CHECK-IDEMPOTENT",
        class_code="CHECK-IDEMPOTENT",
        code="check-idempotent-student",
    )
    grant_consent(student_client)
    create_encrypted_template(app, student_id=student_id, image_bytes=b"same face")
    engine = CountingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine

    first = _post_checkin(
        student_client,
        public_id,
        idempotency_key="same-request-key",
        image_bytes=b"same face",
    )
    second = _post_checkin(
        student_client,
        public_id,
        idempotency_key="same-request-key",
        image_bytes=b"same face",
    )

    assert first.get_json()["code"] == 0
    assert second.status_code == 200
    assert second.get_json()["code"] == 20005
    assert second.get_json()["data"]["duplicate"] is True
    assert (
        second.get_json()["data"]["checked_at"]
        == first.get_json()["data"]["checked_at"]
    )
    assert engine.calls == 1
    with app.app_context():
        assert len(db.session.execute(db.select(AttendanceRecord)).scalars().all()) == 1
        assert len(db.session.execute(db.select(AttendanceAttempt)).scalars().all()) == 1


def test_new_key_after_success_returns_duplicate_without_new_attempt(
    app, logged_in_client
):
    configure_attendance_services(app)
    student_id, _, public_id, student_client, _ = _student_with_task(
        app,
        logged_in_client,
        student_no="CHECK-DUPLICATE",
        class_code="CHECK-DUPLICATE",
        code="check-duplicate-student",
    )
    grant_consent(student_client)
    create_encrypted_template(app, student_id=student_id, image_bytes=b"same face")
    engine = CountingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine
    assert (
        _post_checkin(
            student_client,
            public_id,
            idempotency_key="first-success",
            image_bytes=b"same face",
        ).get_json()["code"]
        == 0
    )

    duplicate = _post_checkin(
        student_client,
        public_id,
        idempotency_key="later-duplicate",
        image_bytes=b"same face",
    )

    assert duplicate.get_json()["code"] == 20005
    assert duplicate.get_json()["data"]["duplicate"] is True
    assert duplicate.get_json()["data"]["request_id"] == "later-duplicate"
    assert engine.calls == 1
    with app.app_context():
        assert len(db.session.execute(db.select(AttendanceAttempt)).scalars().all()) == 1


def test_file_backed_sqlite_connections_enable_wal_and_busy_timeout(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "sqlite-concurrency-secret",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'wal.db'}",
            "AUTO_CREATE_DB": False,
        }
    )

    with app.app_context():
        journal_mode = db.session.execute(db.text("PRAGMA journal_mode")).scalar()
        busy_timeout = db.session.execute(db.text("PRAGMA busy_timeout")).scalar()

    assert str(journal_mode).lower() == "wal"
    assert busy_timeout == 30000


@pytest.mark.parametrize("identical_keys", [False, True])
def test_twenty_concurrent_checkin_requests_keep_one_success_record(
    tmp_path, identical_keys
):
    database_path = tmp_path / "concurrent-checkin.db"
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "concurrent-test-secret",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{database_path}",
            "SQLALCHEMY_ENGINE_OPTIONS": {"connect_args": {"timeout": 30}},
            "AUTO_CREATE_DB": False,
            "TEACHER_USERNAME": "concurrent-teacher",
            "TEACHER_PASSWORD": "test-password-123",
            "TEACHER_MUST_CHANGE_PASSWORD": False,
            "SESSION_COOKIE_SECURE": False,
        }
    )
    configure_attendance_services(app)
    with app.app_context():
        db.create_all()
        teacher = Teacher(
            username="concurrent-teacher",
            password_hash="not-used",
            must_change_password=False,
        )
        db.session.add(teacher)
        db.session.flush()
        from app.models import ClassGroup

        class_group = ClassGroup(
            class_code="CHECK-CONCURRENT",
            name="并发测试班",
            teacher_id=teacher.id,
        )
        student = Student(student_no="CHECK-CONCURRENT", name="并发学生")
        db.session.add_all([class_group, student])
        db.session.flush()
        db.session.add(
            ClassStudent(class_id=class_group.id, student_id=student.id)
        )
        db.session.add(
            ConsentRecord(
                student_id=student.id,
                notice_version="2026-11-28-v1",
                granted_at=utcnow(),
            )
        )
        db.session.commit()
        class_id = class_group.id
        student_id = student.id
        teacher_id = teacher.id

    _, public_id = create_task(
        app, class_id=class_id, teacher_id=teacher_id, course_name="并发课堂"
    )
    create_encrypted_template(app, student_id=student_id, image_bytes=b"same face")
    request_count = 20
    barrier = threading.Barrier(request_count)

    def worker(key: str) -> CheckInResult:
        barrier.wait(timeout=10)
        with app.app_context():
            student = db.session.get(Student, student_id)
            from app.models import AttendanceTask

            task = db.session.execute(
                db.select(AttendanceTask).filter_by(public_id=public_id)
            ).scalar_one()
            return check_in(student, task, b"same face", key)

    keys = [
        "concurrent-identical"
        if identical_keys
        else f"concurrent-{index}"
        for index in range(request_count)
    ]
    with ThreadPoolExecutor(max_workers=request_count) as executor:
        results = list(executor.map(worker, keys))

    assert [result.code for result in results].count(0) == 1
    assert [result.code for result in results].count(20005) == request_count - 1
    with app.app_context():
        records = db.session.execute(db.select(AttendanceRecord)).scalars().all()
        assert len(records) == 1
        assert records[0].student_id == student_id
