from __future__ import annotations

import io
import struct
import threading
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from time import sleep

import pytest

import app.services.attendance as attendance_module
from app import create_app
from app.extensions import db
from app.models import (
    AttendanceAttempt,
    AttendanceIdempotency,
    AttendanceRecord,
    AttendanceTask,
    ClassStudent,
    ConsentRecord,
    Student,
    Teacher,
    utcnow,
)
from app.services.attendance import CheckInResult, check_in
from app.services.face import MockFaceEngine
from app.security import hash_password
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
    make_test_image,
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
    image_bytes: bytes | None = None,
    request_id: str | None = None,
):
    headers = {"Idempotency-Key": idempotency_key}
    if request_id is not None:
        headers["X-Request-ID"] = request_id
    return client.post(
        "/api/v1/checkin",
        data={
            "public_id": public_id,
            "image": (
                io.BytesIO(
                    make_test_image("default")
                    if image_bytes is None
                    else image_bytes
                ),
                "checkin.jpg",
            ),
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
    enrolled_image = make_test_image("enrolled face")
    enroll(student_client, enrolled_image)

    response = _post_checkin(
        student_client, public_id, image_bytes=enrolled_image
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body["code"] == 0
    assert body["data"]["status"] == "present"
    assert body["data"]["duplicate"] is False
    assert body["data"]["source"] == "face_match"
    assert body["data"]["similarity"] == pytest.approx(1.0)
    assert body["data"]["checked_at"].endswith("Z")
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
    same_face = make_test_image("same face")
    create_encrypted_template(app, student_id=student_id, image_bytes=same_face)

    response = _post_checkin(
        student_client,
        public_id,
        idempotency_key="idempotency-separate",
        image_bytes=same_face,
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
    enrolled_image = make_test_image("enrolled")
    create_encrypted_template(
        app, student_id=student_id, image_bytes=enrolled_image
    )

    first = _post_checkin(
        student_client,
        public_id,
        idempotency_key="mismatch-1",
        image_bytes=make_test_image("different face"),
    )
    second = _post_checkin(
        student_client,
        public_id,
        idempotency_key="mismatch-2",
        image_bytes=make_test_image("another different face"),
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
    same_face = make_test_image("same face")
    create_encrypted_template(app, student_id=student_id, image_bytes=same_face)
    engine = CountingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine

    first = _post_checkin(
        student_client,
        public_id,
        idempotency_key="same-request-key",
        image_bytes=same_face,
    )
    second = _post_checkin(
        student_client,
        public_id,
        idempotency_key="same-request-key",
        image_bytes=same_face,
    )

    assert first.get_json()["code"] == 0
    assert second.status_code == 200
    assert second.get_json()["code"] == first.get_json()["code"]
    assert second.get_json()["data"] == first.get_json()["data"]
    assert engine.calls == 1
    with app.app_context():
        assert len(db.session.execute(db.select(AttendanceRecord)).scalars().all()) == 1
        assert len(db.session.execute(db.select(AttendanceAttempt)).scalars().all()) == 1


def test_same_key_after_stale_precheck_returns_terminal_success(
    app, logged_in_client, monkeypatch
):
    configure_attendance_services(app)
    student_id, task_id, public_id, student_client, _ = _student_with_task(
        app,
        logged_in_client,
        student_no="CHECK-STALE-PRECHECK",
        class_code="CHECK-STALE-PRECHECK",
        code="check-stale-precheck-student",
    )
    grant_consent(student_client)
    same_face = make_test_image("stale precheck face")
    create_encrypted_template(app, student_id=student_id, image_bytes=same_face)
    engine = CountingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine

    first = _post_checkin(
        student_client,
        public_id,
        idempotency_key="stale-precheck-key",
        image_bytes=same_face,
    )
    assert first.status_code == 200
    assert first.get_json()["code"] == 0

    original_lookup = attendance_module._idempotency_row
    lookup_count = 0

    def miss_initial_lookup_once(*args, **kwargs):
        nonlocal lookup_count
        lookup_count += 1
        if lookup_count == 1:
            return None
        return original_lookup(*args, **kwargs)

    monkeypatch.setattr(
        attendance_module,
        "_idempotency_row",
        miss_initial_lookup_once,
    )
    with app.app_context():
        student = db.session.get(Student, student_id)
        task = db.session.get(AttendanceTask, task_id)
        replay = check_in(
            student,
            task,
            same_face,
            "stale-precheck-key",
        )

    assert replay.code == 0
    assert replay.duplicate is False
    assert replay.request_id == "stale-precheck-key"
    assert engine.calls == 1


def test_failed_attempt_replay_returns_original_terminal_response(
    app, logged_in_client
):
    configure_attendance_services(app)
    student_id, _, public_id, student_client, _ = _student_with_task(
        app,
        logged_in_client,
        student_no="CHECK-FAILURE-REPLAY",
        class_code="CHECK-FAILURE-REPLAY",
        code="check-failure-replay",
    )
    grant_consent(student_client)
    create_encrypted_template(
        app, student_id=student_id, image_bytes=make_test_image("enrolled")
    )
    engine = CountingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine

    first = _post_checkin(
        student_client,
        public_id,
        idempotency_key="failure-replay",
        image_bytes=make_test_image("mismatch"),
    )
    replay = _post_checkin(
        student_client,
        public_id,
        idempotency_key="failure-replay",
        image_bytes=make_test_image("different-mismatch"),
    )

    assert first.get_json()["message"] == "人脸相似度不足"
    assert replay.get_json()["code"] == first.get_json()["code"]
    assert replay.get_json()["message"] == first.get_json()["message"]
    assert replay.get_json()["data"] == first.get_json()["data"]
    assert engine.calls == 1
    with app.app_context():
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
    same_face = make_test_image("same face")
    create_encrypted_template(app, student_id=student_id, image_bytes=same_face)
    engine = CountingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine
    assert (
        _post_checkin(
            student_client,
            public_id,
            idempotency_key="first-success",
            image_bytes=same_face,
        ).get_json()["code"]
        == 0
    )

    duplicate = _post_checkin(
        student_client,
        public_id,
        idempotency_key="later-duplicate",
        image_bytes=same_face,
    )

    assert duplicate.get_json()["code"] == 20005
    assert duplicate.get_json()["data"]["duplicate"] is True
    assert duplicate.get_json()["data"]["request_id"] == "later-duplicate"
    assert engine.calls == 1
    with app.app_context():
        assert len(db.session.execute(db.select(AttendanceAttempt)).scalars().all()) == 1


def test_new_key_after_success_returns_duplicate_after_consent_revoked(
    app, logged_in_client
):
    configure_attendance_services(app)
    student_id, _, public_id, student_client, _ = _student_with_task(
        app,
        logged_in_client,
        student_no="CHECK-DUPLICATE-REVOKED",
        class_code="CHECK-DUPLICATE-REVOKED",
        code="check-duplicate-revoked",
    )
    grant_consent(student_client)
    same_face = make_test_image("same face before revocation")
    create_encrypted_template(app, student_id=student_id, image_bytes=same_face)
    engine = CountingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine

    first = _post_checkin(
        student_client,
        public_id,
        idempotency_key="success-before-revocation",
        image_bytes=same_face,
    )
    revoked = student_client.post("/api/v1/student/consent/revoke")
    duplicate = _post_checkin(
        student_client,
        public_id,
        idempotency_key="success-after-revocation",
        image_bytes=same_face,
    )

    assert first.get_json()["code"] == 0
    assert revoked.status_code == 200
    assert duplicate.get_json()["code"] == 20005
    assert duplicate.get_json()["data"]["status"] == "present"
    assert duplicate.get_json()["data"]["duplicate"] is True
    assert duplicate.get_json()["data"]["request_id"] == (
        "success-after-revocation"
    )
    assert duplicate.get_json()["data"]["checked_at"] == (
        first.get_json()["data"]["checked_at"]
    )
    assert engine.calls == 1
    with app.app_context():
        records = db.session.execute(db.select(AttendanceRecord)).scalars().all()
        attempts = db.session.execute(db.select(AttendanceAttempt)).scalars().all()
        assert len(records) == 1
        assert len(attempts) == 1
        assert records[0].status == "present"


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


def _file_backed_checkin_app(tmp_path, *, prefix: str):
    database_path = tmp_path / f"{prefix}.db"
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": f"{prefix}-secret",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{database_path}",
            "SQLALCHEMY_ENGINE_OPTIONS": {"connect_args": {"timeout": 30}},
            "AUTO_CREATE_DB": False,
            "TEACHER_USERNAME": f"{prefix}-teacher",
            "TEACHER_PASSWORD": "test-password-123",
            "TEACHER_MUST_CHANGE_PASSWORD": False,
            "SESSION_COOKIE_SECURE": False,
        }
    )
    configure_attendance_services(app)
    with app.app_context():
        db.create_all()
        teacher = Teacher(
            username=f"{prefix}-teacher",
            password_hash=hash_password("test-password-123"),
            must_change_password=False,
        )
        db.session.add(teacher)
        db.session.flush()
        from app.models import ClassGroup

        class_group = ClassGroup(
            class_code=prefix,
            name="并发测试班",
            teacher_id=teacher.id,
        )
        student = Student(student_no=prefix, name="并发学生")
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
    task_id, public_id = create_task(
        app, class_id=class_id, teacher_id=teacher_id, course_name="并发课堂"
    )
    return app, task_id, public_id, student_id


def test_identical_failure_keys_infer_once_and_persist_one_terminal_attempt(
    tmp_path,
):
    app, _, public_id, student_id = _file_backed_checkin_app(
        tmp_path, prefix="CHECK-CONCURRENT-FAIL"
    )
    enrolled_image = make_test_image("enrolled")
    mismatch_image = make_test_image("mismatch")
    create_encrypted_template(
        app, student_id=student_id, image_bytes=enrolled_image
    )
    engine = CountingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine
    request_count = 20
    barrier = threading.Barrier(request_count)

    def worker() -> CheckInResult:
        barrier.wait(timeout=10)
        with app.app_context():
            student = db.session.get(Student, student_id)
            task = db.session.execute(
                db.select(AttendanceTask).filter_by(public_id=public_id)
            ).scalar_one()
            return check_in(student, task, mismatch_image, "identical-failure")

    with ThreadPoolExecutor(max_workers=request_count) as executor:
        results = list(executor.map(lambda _: worker(), range(request_count)))

    assert {result.code for result in results} == {30005}
    assert engine.calls == 1
    with app.app_context():
        attempts = db.session.execute(db.select(AttendanceAttempt)).scalars().all()
        assert len(attempts) == 1
        assert attempts[0].result_status == "recognition_failed"
        assert db.session.execute(db.select(AttendanceRecord)).all() == []

        replay = check_in(
            db.session.get(Student, student_id),
            db.session.execute(
                db.select(AttendanceTask).filter_by(public_id=public_id)
            ).scalar_one(),
            make_test_image("another mismatch"),
            "identical-failure",
        )
    assert replay == results[0]
    assert engine.calls == 1


class BlockingEngine(MockFaceEngine):
    def __init__(self) -> None:
        super().__init__(model_version="mock-v1")
        self.started = threading.Event()
        self.release = threading.Event()
        self.calls = 0

    def extract(self, image_bytes: bytes) -> list[float]:
        self.calls += 1
        self.started.set()
        assert self.release.wait(timeout=10)
        return super().extract(image_bytes)


@pytest.mark.parametrize("changed_precondition", ["consent", "roster"])
def test_precondition_change_during_inference_prevents_attendance_record(
    tmp_path, changed_precondition
):
    app, _, public_id, student_id = _file_backed_checkin_app(
        tmp_path, prefix=f"CHECK-BLOCK-{changed_precondition.upper()}"
    )
    image = make_test_image("blocking")
    create_encrypted_template(app, student_id=student_id, image_bytes=image)
    engine = BlockingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine
    results = []
    failures = []

    def worker() -> None:
        try:
            with app.app_context():
                student = db.session.get(Student, student_id)
                task = db.session.execute(
                    db.select(AttendanceTask).filter_by(public_id=public_id)
                ).scalar_one()
                results.append(check_in(student, task, image, "blocking-key"))
        except Exception as exc:  # pragma: no cover - surfaced below
            failures.append(exc)

    thread = threading.Thread(target=worker)
    thread.start()
    assert engine.started.wait(timeout=10)
    try:
        with app.app_context():
            if changed_precondition == "consent":
                consent = db.session.execute(db.select(ConsentRecord)).scalar_one()
                consent.revoked_at = utcnow()
            else:
                roster_link = db.session.execute(
                    db.select(ClassStudent)
                ).scalar_one()
                roster_link.is_active = False
            db.session.commit()
    finally:
        engine.release.set()
    thread.join(timeout=10)

    assert not thread.is_alive()
    assert failures == []
    expected = 30006 if changed_precondition == "consent" else 20004
    assert results[0].code == expected
    with app.app_context():
        assert db.session.execute(db.select(AttendanceRecord)).all() == []


def test_revocation_during_failed_inference_prevents_attempt_persistence(
    tmp_path,
):
    app, _, public_id, student_id = _file_backed_checkin_app(
        tmp_path, prefix="CHECK-FAIL-REVOKE"
    )
    create_encrypted_template(
        app,
        student_id=student_id,
        image_bytes=make_test_image("enrolled mismatch baseline"),
    )
    engine = BlockingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine
    results = []
    failures = []

    def worker() -> None:
        try:
            with app.app_context():
                student = db.session.get(Student, student_id)
                task = db.session.execute(
                    db.select(AttendanceTask).filter_by(public_id=public_id)
                ).scalar_one()
                results.append(
                    check_in(
                        student,
                        task,
                        make_test_image("different mismatch candidate"),
                        "failed-revocation-key",
                    )
                )
        except Exception as exc:  # pragma: no cover - surfaced below
            failures.append(exc)

    thread = threading.Thread(target=worker)
    thread.start()
    assert engine.started.wait(timeout=10)
    try:
        with app.app_context():
            consent = db.session.execute(db.select(ConsentRecord)).scalar_one()
            consent.revoked_at = utcnow()
            db.session.commit()
    finally:
        engine.release.set()
    thread.join(timeout=10)

    assert not thread.is_alive()
    assert failures == []
    assert results[0].code == 30006
    assert results[0].similarity is None
    with app.app_context():
        assert db.session.execute(db.select(AttendanceAttempt)).all() == []
        idempotency = db.session.execute(
            db.select(AttendanceIdempotency)
        ).scalar_one()
        assert idempotency.state == "complete"
        assert idempotency.similarity is None


def test_precondition_failure_replays_exactly_without_second_inference(
    tmp_path,
):
    app, _, public_id, student_id = _file_backed_checkin_app(
        tmp_path, prefix="CHECK-EXACT-REPLAY"
    )
    image = make_test_image("exact replay")
    create_encrypted_template(app, student_id=student_id, image_bytes=image)
    engine = BlockingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine

    login_client = app.test_client()
    csrf_token = login_client.get("/api/v1/auth/csrf").get_json()["data"][
        "csrf_token"
    ]
    login = login_client.post(
        "/api/v1/auth/login",
        json={
            "username": "CHECK-EXACT-REPLAY-teacher",
            "password": "test-password-123",
        },
        headers={"X-CSRF-Token": csrf_token},
    )
    assert login.status_code == 200
    login_client.csrf_headers = {"X-CSRF-Token": csrf_token}
    student_client = bind_student_client(
        app,
        login_client,
        student_id=student_id,
        code="exact-replay-student",
    )

    results = []
    failures = []

    def worker() -> None:
        try:
            with app.app_context():
                student = db.session.get(Student, student_id)
                task = db.session.execute(
                    db.select(AttendanceTask).filter_by(public_id=public_id)
                ).scalar_one()
                results.append(check_in(student, task, image, "exact-replay-key"))
        except Exception as exc:  # pragma: no cover - surfaced below
            failures.append(exc)

    thread = threading.Thread(target=worker)
    thread.start()
    assert engine.started.wait(timeout=10)
    try:
        with app.app_context():
            consent = db.session.execute(db.select(ConsentRecord)).scalar_one()
            consent.revoked_at = utcnow()
            db.session.commit()
    finally:
        engine.release.set()
    thread.join(timeout=10)

    assert not thread.is_alive()
    assert failures == []
    first = results[0]
    assert first.code == 30006
    assert first.request_id == "exact-replay-key"

    with app.app_context():
        replay = check_in(
            db.session.get(Student, student_id),
            db.session.execute(
                db.select(AttendanceTask).filter_by(public_id=public_id)
            ).scalar_one(),
            image,
            "exact-replay-key",
        )
    assert replay == first
    assert engine.calls == 1

    response = student_client.post(
        "/api/v1/checkin",
        data={
            "public_id": public_id,
            "image": (io.BytesIO(image), "replay.png"),
        },
        headers={"Idempotency-Key": "exact-replay-key"},
        content_type="multipart/form-data",
    )
    assert response.status_code == first.http_status
    assert response.get_json()["code"] == first.code
    assert response.get_json()["message"] == first.message
    assert response.get_json()["data"] == attendance_module.check_in_result_data(first)
    assert engine.calls == 1
    with app.app_context():
        assert db.session.execute(db.select(AttendanceAttempt)).all() == []
        assert db.session.execute(db.select(AttendanceRecord)).all() == []
        assert len(
            db.session.execute(db.select(AttendanceIdempotency)).scalars().all()
        ) == 1


def test_expired_pending_claim_is_taken_over_and_completed(tmp_path):
    app, _, public_id, student_id = _file_backed_checkin_app(
        tmp_path, prefix="CHECK-STALE-CLAIM"
    )
    image = make_test_image("stale claim")
    create_encrypted_template(app, student_id=student_id, image_bytes=image)
    engine = CountingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine
    with app.app_context():
        task = db.session.execute(
            db.select(AttendanceTask).filter_by(public_id=public_id)
        ).scalar_one()
        db.session.add(
            AttendanceIdempotency(
                task_id=task.id,
                student_id=student_id,
                idempotency_key="stale-key",
                state="pending",
                lease_token="crashed-owner",
                lease_expires_at=utcnow() - timedelta(minutes=1),
            )
        )
        db.session.commit()

    with app.app_context():
        repaired = check_in(
            db.session.get(Student, student_id),
            db.session.execute(
                db.select(AttendanceTask).filter_by(public_id=public_id)
            ).scalar_one(),
            image,
            "stale-key",
        )
    assert repaired.code == 0
    assert repaired.request_id == "stale-key"
    assert engine.calls == 1

    with app.app_context():
        claim = db.session.execute(
            db.select(AttendanceIdempotency).filter_by(
                idempotency_key="stale-key"
            )
        ).scalar_one()
        assert claim.state == "complete"
        assert claim.response_code == 0
        replay = check_in(
            db.session.get(Student, student_id),
            db.session.execute(
                db.select(AttendanceTask).filter_by(public_id=public_id)
            ).scalar_one(),
            image,
            "stale-key",
        )
        assert replay == repaired
        attempts = db.session.execute(
            db.select(AttendanceAttempt)
        ).scalars().all()
        records = db.session.execute(
            db.select(AttendanceRecord)
        ).scalars().all()
        assert len(attempts) == 1
        assert len(records) == 1
    assert engine.calls == 1


class FirstOwnerBlockingEngine(MockFaceEngine):
    def __init__(self) -> None:
        super().__init__(model_version="mock-v1")
        self._lock = threading.Lock()
        self.first_started = threading.Event()
        self.release_first = threading.Event()
        self.calls = 0

    def extract(self, image_bytes: bytes) -> list[float]:
        with self._lock:
            self.calls += 1
            call_number = self.calls
        if call_number == 1:
            self.first_started.set()
            assert self.release_first.wait(timeout=10)
        return super().extract(image_bytes)


def test_stale_live_owner_cannot_complete_after_claim_takeover(tmp_path):
    app, _, public_id, student_id = _file_backed_checkin_app(
        tmp_path, prefix="CHECK-CLAIM-TAKEOVER"
    )
    image = make_test_image("claim takeover")
    create_encrypted_template(app, student_id=student_id, image_bytes=image)
    engine = FirstOwnerBlockingEngine()
    app.config.update(
        FACE_ENGINE_INSTANCE=engine,
        IDEMPOTENCY_LEASE_SECONDS=0.1,
        IDEMPOTENCY_WAIT_SECONDS=2,
    )
    first_results: list[CheckInResult] = []
    takeover_results: list[CheckInResult] = []
    failures: list[BaseException] = []

    def worker(results: list[CheckInResult]) -> None:
        try:
            with app.app_context():
                student = db.session.get(Student, student_id)
                task = db.session.execute(
                    db.select(AttendanceTask).filter_by(public_id=public_id)
                ).scalar_one()
                results.append(
                    check_in(student, task, image, "takeover-key")
                )
        except BaseException as exc:  # pragma: no cover - surfaced below
            failures.append(exc)

    first_thread = threading.Thread(target=worker, args=(first_results,))
    first_thread.start()
    assert engine.first_started.wait(timeout=10)
    sleep(0.15)

    takeover_thread = threading.Thread(
        target=worker, args=(takeover_results,)
    )
    takeover_thread.start()
    takeover_thread.join(timeout=10)
    engine.release_first.set()
    first_thread.join(timeout=10)

    assert not first_thread.is_alive()
    assert not takeover_thread.is_alive()
    assert failures == []
    assert first_results == takeover_results
    assert first_results[0].code == 0
    assert engine.calls == 2
    with app.app_context():
        attempts = db.session.execute(
            db.select(AttendanceAttempt)
        ).scalars().all()
        records = db.session.execute(
            db.select(AttendanceRecord)
        ).scalars().all()
        assert len(attempts) == 1
        assert len(records) == 1
        assert attempts[0].request_id == "takeover-key"


def _decompression_bomb_png() -> bytes:
    payload = bytearray(make_test_image("bomb"))
    payload[16:24] = struct.pack(">II", 10_000, 10_000)
    payload[29:33] = struct.pack(
        ">I", zlib.crc32(bytes(payload[12:29])) & 0xFFFFFFFF
    )
    return bytes(payload)


def _image_rejection_fixture(app, logged_in_client, *, suffix: str):
    configure_attendance_services(app)
    student_id, _, public_id, student_client, _ = _student_with_task(
        app,
        logged_in_client,
        student_no=f"CHECK-IMG-{suffix}",
        class_code=f"CHECK-IMG-{suffix}",
        code=f"check-image-{suffix}",
    )
    grant_consent(student_client)
    create_encrypted_template(
        app, student_id=student_id, image_bytes=make_test_image("valid")
    )
    engine = CountingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine
    return public_id, student_client, engine


@pytest.mark.parametrize(
    ("image_bytes", "response_message"),
    [
        (
            make_test_image("gif", image_format="GIF"),
            "仅支持 JPEG 或 PNG",
        ),
        (
            make_test_image("wide", size=(4097, 1)),
            "图片宽高不能超过 4096 像素",
        ),
        (
            make_test_image("small") + (b"\0" * (5 * 1024 * 1024)),
            "图片不能超过 5 MB",
        ),
        (
            _decompression_bomb_png(),
            "图片尺寸异常",
        ),
    ],
)
def test_checkin_rejects_unsafe_images_before_inference(
    app, logged_in_client, image_bytes, response_message
):
    public_id, student_client, engine = _image_rejection_fixture(
        app,
        logged_in_client,
        suffix=str(abs(hash(image_bytes))),
    )

    response = _post_checkin(
        student_client, public_id, image_bytes=image_bytes
    )

    assert response.status_code == 400
    assert response.get_json()["code"] == 40001
    assert response.get_json()["message"] == response_message
    assert engine.calls == 0
    with app.app_context():
        assert db.session.execute(db.select(AttendanceAttempt)).all() == []
        assert db.session.execute(db.select(AttendanceRecord)).all() == []


def test_checkin_accepts_real_jpeg(app, logged_in_client):
    configure_attendance_services(app)
    student_id, _, public_id, student_client, _ = _student_with_task(
        app,
        logged_in_client,
        student_no="CHECK-VALID-JPEG",
        class_code="CHECK-VALID-JPEG",
        code="check-valid-jpeg",
    )
    grant_consent(student_client)
    jpeg = make_test_image("jpeg", image_format="JPEG")
    create_encrypted_template(app, student_id=student_id, image_bytes=jpeg)

    response = _post_checkin(
        student_client, public_id, image_bytes=jpeg
    )

    assert response.status_code == 200
    assert response.get_json()["code"] == 0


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
    same_face = make_test_image("same face")
    create_encrypted_template(app, student_id=student_id, image_bytes=same_face)
    engine = CountingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine
    request_count = 20
    barrier = threading.Barrier(request_count)

    def worker(key: str) -> CheckInResult:
        barrier.wait(timeout=10)
        with app.app_context():
            student = db.session.get(Student, student_id)
            task = db.session.execute(
                db.select(AttendanceTask).filter_by(public_id=public_id)
            ).scalar_one()
            return check_in(student, task, same_face, key)

    keys = [
        "concurrent-identical"
        if identical_keys
        else f"concurrent-{index}"
        for index in range(request_count)
    ]
    with ThreadPoolExecutor(max_workers=request_count) as executor:
        results = list(executor.map(worker, keys))

    if identical_keys:
        assert [result.code for result in results].count(0) == request_count
        assert engine.calls == 1
    else:
        assert [result.code for result in results].count(0) == 1
        assert [result.code for result in results].count(20005) == request_count - 1
    with app.app_context():
        records = db.session.execute(db.select(AttendanceRecord)).scalars().all()
        attempts = db.session.execute(db.select(AttendanceAttempt)).scalars().all()
        assert len(records) == 1
        assert records[0].student_id == student_id
        if identical_keys:
            assert len(attempts) == 1
