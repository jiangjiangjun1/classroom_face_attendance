import base64
import io
import json
import math
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import create_app
from app.extensions import db
from app.models import (
    ClassGroup,
    ClassStudent,
    ConsentRecord,
    EnrollmentToken,
    FaceTemplate,
    Student,
    Teacher,
    utcnow,
)
from app.security import ensure_teacher
from app.services.crypto import TemplateCipher
from app.services.face import (
    FaceEngine,
    FaceValidationError,
    MockFaceEngine,
    MobileNetFaceEngine,
    ModelUnavailableError,
    create_face_engine,
    normalize_embedding,
)
from app.services.privacy import revoke_consent_and_delete
from app.services import tokens as token_service
from tests.attendance_helpers import make_test_image


TEST_KEY = bytes(range(32))


@pytest.fixture(autouse=True)
def configure_face_services(app):
    app.config.update(
        WECHAT_MODE="mock",
        WECHAT_ALLOW_MOCK=True,
        FACE_ENGINE="mock",
        FACE_ALLOW_MOCK=True,
        FACE_MODEL_VERSION="mock-v1",
        TEMPLATE_AES_KEY=base64.b64encode(TEST_KEY).decode("ascii"),
    )


def _create_student(app, student_no: str = "2550307103"):
    with app.app_context():
        teacher = db.session.execute(db.select(Teacher)).scalar_one()
        class_group = ClassGroup(
            class_code=f"FACE-{student_no}",
            name="人脸测试班",
            teacher_id=teacher.id,
        )
        student = Student(student_no=student_no, name="测试学生")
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


def _bound_student_client(app, logged_in_client, code: str = "face-student"):
    student_id = _create_student(app)
    token = _issue_token(logged_in_client, student_id)
    client = app.test_client()
    assert (
        client.post(
            "/api/v1/student/session",
            json={"code": code},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/student/bind",
            json={"token": token},
        ).status_code
        == 200
    )
    return client, student_id


def _grant_consent(client) -> str:
    current = client.get("/api/v1/student/consent")
    assert current.status_code == 200
    notice_version = current.get_json()["data"]["notice_version"]
    response = client.post(
        "/api/v1/student/consent",
        json={"notice_version": notice_version, "accepted": True},
    )
    assert response.status_code == 200
    return notice_version


class CountingEngine(MockFaceEngine):
    def __init__(self) -> None:
        super().__init__(model_version="mock-v1")
        self.calls = 0

    def extract(self, image_bytes: bytes) -> list[float]:
        self.calls += 1
        return super().extract(image_bytes)


def _enroll(client, content: bytes | None = None):
    return client.post(
        "/api/v1/faces/enroll",
        data={
            "image": (
                io.BytesIO(
                    make_test_image("enrollment")
                    if content is None
                    else content
                ),
                "face.png",
            )
        },
        content_type="multipart/form-data",
    )


def test_mock_face_engine_is_deterministic_128d_and_l2_normalized():
    engine = MockFaceEngine(model_version="mock-v1")

    assert isinstance(engine, FaceEngine)
    first = engine.extract(b"face-image")
    second = engine.extract(b"face-image")
    different = engine.extract(b"another-face-image")

    assert first == second
    assert first != different
    assert len(first) == 128
    assert math.isclose(
        math.sqrt(sum(value * value for value in first)),
        1.0,
        rel_tol=0,
        abs_tol=1e-9,
    )


def test_embedding_normalization_and_dimension_validation():
    normalized = normalize_embedding([3.0, 4.0] + [0.0] * 126)

    assert normalized[:2] == pytest.approx([0.6, 0.8])
    assert math.isclose(math.sqrt(sum(value**2 for value in normalized)), 1.0)
    with pytest.raises(FaceValidationError, match="128"):
        normalize_embedding([1.0] * 127)
    with pytest.raises(FaceValidationError):
        normalize_embedding([float("nan")] + [0.0] * 127)


def test_mobilenet_adapter_requires_weights_and_loads_lazily(tmp_path):
    with pytest.raises(ValueError, match="weights"):
        MobileNetFaceEngine(weights_path="")

    missing = MobileNetFaceEngine(weights_path=str(tmp_path / "missing.pt"))
    with pytest.raises(ModelUnavailableError, match="weights"):
        missing.extract(b"not-an-image")


def test_engine_factory_caches_instance_and_loads_model_once(
    tmp_path, monkeypatch
):
    weights_path = tmp_path / "unique-weights.pt"
    weights_path.write_bytes(b"test fixture")
    config = {
        "FACE_ENGINE": "mobilenet",
        "FACE_MODEL_WEIGHTS": str(weights_path),
        "FACE_MODEL_VERSION": "cache-test-v1",
    }

    first = create_face_engine(config)
    second = create_face_engine(config)

    assert first is second
    load_count = 0

    def fake_load(engine):
        nonlocal load_count
        load_count += 1
        return (object(), object())

    monkeypatch.setattr(MobileNetFaceEngine, "_load_model_impl", fake_load)
    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(lambda _: first._load_model(), range(16)))

    assert load_count == 1


def test_face_enrollment_requires_authenticated_student(client):
    response = _enroll(client)

    assert response.status_code == 401
    assert response.get_json()["code"] == 10002


def test_face_enrollment_requires_current_consent(app, logged_in_client):
    student_client, _ = _bound_student_client(app, logged_in_client)

    response = _enroll(student_client)

    assert response.status_code == 409
    assert response.get_json()["code"] == 40006
    with app.app_context():
        assert db.session.execute(db.select(FaceTemplate)).scalar_one_or_none() is None


def test_face_enrollment_request_overflow_uses_image_error_code(
    app, logged_in_client
):
    student_client, _ = _bound_student_client(app, logged_in_client)
    _grant_consent(student_client)

    response = student_client.post(
        "/api/v1/faces/enroll",
        data={
            "image": (
                io.BytesIO(b"x" * (6 * 1024 * 1024 + 1)),
                "oversized.png",
            )
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 413
    assert response.get_json()["code"] == 40001


def test_face_enrollment_stores_only_encrypted_normalized_template(
    app, logged_in_client
):
    student_client, student_id = _bound_student_client(app, logged_in_client)
    _grant_consent(student_client)

    image_bytes = make_test_image("enrollment")
    response = _enroll(student_client, image_bytes)

    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["dimension"] == 128
    assert data["model_version"] == "mock-v1"
    assert data["status"] == "active"
    with app.app_context():
        template = db.session.execute(db.select(FaceTemplate)).scalar_one()
        assert template.student_id == student_id
        assert template.status == "active"
        assert template.encrypted_blob
        cipher = TemplateCipher(
            TEST_KEY,
            student_id=str(template.student_id),
            model_version=template.model_version,
        )
        decrypted = cipher.decrypt(
            {
                "ciphertext": template.encrypted_blob,
                "nonce": template.nonce,
                "tag": template.tag,
            }
        )
        stored = json.loads(decrypted)
        assert len(stored["embedding"]) == 128
        assert "embedding" not in template.encrypted_blob
        assert image_bytes not in template.encrypted_blob.encode("ascii")


def test_face_enrollment_accepts_real_jpeg(app, logged_in_client):
    student_client, _ = _bound_student_client(app, logged_in_client)
    _grant_consent(student_client)

    response = _enroll(
        student_client,
        make_test_image("enrollment jpeg", image_format="JPEG"),
    )

    assert response.status_code == 200
    with app.app_context():
        assert db.session.execute(db.select(FaceTemplate)).scalar_one()


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (
            make_test_image("enrollment gif", image_format="GIF"),
            "仅支持 JPEG 或 PNG",
        ),
        (
            make_test_image("enrollment wide", size=(4097, 1)),
            "图片宽高不能超过 4096 像素",
        ),
        (
            make_test_image("enrollment tall", size=(1, 4097)),
            "图片宽高不能超过 4096 像素",
        ),
        (
            make_test_image("enrollment small") + (b"\0" * (5 * 1024 * 1024)),
            "图片不能超过 5 MB",
        ),
    ],
)
def test_face_enrollment_rejects_unsafe_images_before_inference(
    app, logged_in_client, content, message
):
    student_client, _ = _bound_student_client(app, logged_in_client)
    _grant_consent(student_client)
    engine = CountingEngine()
    app.config["FACE_ENGINE_INSTANCE"] = engine

    response = _enroll(student_client, content)

    assert response.status_code == 400
    assert response.get_json()["code"] == 40001
    assert response.get_json()["message"] == message
    assert engine.calls == 0
    with app.app_context():
        assert db.session.execute(db.select(FaceTemplate)).scalar_one_or_none() is None


def test_enrollment_rejects_non_128d_engine_output(
    app, logged_in_client
):
    student_client, _ = _bound_student_client(app, logged_in_client)
    _grant_consent(student_client)

    class ShortEngine:
        model_version = "short-v1"

        def extract(self, image_bytes):
            return [1.0] * 127

    app.config["FACE_ENGINE_INSTANCE"] = ShortEngine()
    response = _enroll(student_client)

    assert response.status_code == 422
    assert response.get_json()["code"] == 40008
    with app.app_context():
        assert db.session.execute(db.select(FaceTemplate)).scalar_one_or_none() is None


def test_consent_revocation_disables_template_and_blocks_enrollment(
    app, logged_in_client
):
    student_client, _ = _bound_student_client(app, logged_in_client)
    _grant_consent(student_client)
    assert _enroll(student_client).status_code == 200

    revoked = student_client.post("/api/v1/student/consent/revoke")

    assert revoked.status_code == 200
    assert revoked.get_json()["data"]["templates_revoked"] == 1
    with app.app_context():
        template = db.session.execute(db.select(FaceTemplate)).scalar_one()
        assert template.status == "revoked"
    blocked = _enroll(student_client)
    assert blocked.status_code == 409
    assert blocked.get_json()["code"] == 40006


def test_reenrollment_requires_token_and_replaces_active_template(
    app, logged_in_client
):
    student_client, student_id = _bound_student_client(app, logged_in_client)
    _grant_consent(student_client)
    assert _enroll(student_client).status_code == 200

    without_token = _enroll(student_client)
    assert without_token.status_code == 409
    assert without_token.get_json()["code"] == 40007

    token = _issue_token(logged_in_client, student_id)
    replacement = _enroll_with_token(student_client, token)

    assert replacement.status_code == 200
    with app.app_context():
        templates = db.session.execute(
            db.select(FaceTemplate).order_by(FaceTemplate.id)
        ).scalars().all()
        assert [template.status for template in templates] == [
            "replaced",
            "active",
        ]


def test_reenrollment_preserves_latest_three_templates_and_one_active(
    app, logged_in_client
):
    student_client, student_id = _bound_student_client(app, logged_in_client)
    _grant_consent(student_client)
    with app.app_context():
        db.session.add_all(
            [
                FaceTemplate(
                    student_id=student_id,
                    encrypted_blob=f"ciphertext-{sample_no}",
                    nonce=f"nonce-{sample_no}",
                    tag=f"tag-{sample_no}",
                    model_version="mock-v1",
                    sample_no=sample_no,
                    status="active",
                )
                for sample_no in (1, 2, 3)
            ]
        )
        db.session.commit()

    token = _issue_token(logged_in_client, student_id)
    response = _enroll_with_token(student_client, token)

    assert response.status_code == 200
    with app.app_context():
        templates = db.session.execute(
            db.select(FaceTemplate).order_by(FaceTemplate.id)
        ).scalars().all()
        assert [template.status for template in templates] == [
            "replaced",
            "replaced",
            "replaced",
            "active",
        ]
        assert sum(
            template.status == "active"
            and template.model_version == "mock-v1"
            for template in templates
        ) == 1


def test_reenrollment_after_revocation_also_requires_teacher_token(
    app, logged_in_client
):
    student_client, student_id = _bound_student_client(app, logged_in_client)
    _grant_consent(student_client)
    assert _enroll(student_client).status_code == 200
    assert (
        student_client.post("/api/v1/student/consent/revoke").status_code == 200
    )
    _grant_consent(student_client)

    without_token = _enroll(student_client)
    assert without_token.status_code == 409
    assert without_token.get_json()["code"] == 40007

    token = _issue_token(logged_in_client, student_id)
    with_token = _enroll_with_token(student_client, token)
    assert with_token.status_code == 200


def _enroll_with_token(client, token: str):
    return client.post(
        "/api/v1/faces/enroll",
        data={
            "image": (
                io.BytesIO(make_test_image("replacement face")),
                "face.png",
            ),
            "enrollment_token": token,
        },
        content_type="multipart/form-data",
    )


def _file_app(tmp_path, prefix: str):
    return create_app(
        {
            "TESTING": True,
            "SECRET_KEY": f"{prefix}-secret",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / prefix}.db",
            "SQLALCHEMY_ENGINE_OPTIONS": {"connect_args": {"timeout": 30}},
            "AUTO_CREATE_DB": False,
            "TEACHER_USERNAME": f"{prefix}-teacher",
            "TEACHER_PASSWORD": "test-password-123",
            "TEACHER_MUST_CHANGE_PASSWORD": False,
            "SESSION_COOKIE_SECURE": False,
            "WECHAT_MODE": "mock",
            "WECHAT_ALLOW_MOCK": True,
            "FACE_ENGINE": "mock",
            "FACE_ALLOW_MOCK": True,
            "FACE_MODEL_VERSION": "mock-v1",
            "TEMPLATE_AES_KEY": base64.b64encode(TEST_KEY).decode("ascii"),
        }
    )


def _bind_file_student(app, code: str) -> tuple[object, int]:
    with app.app_context():
        db.create_all()
        ensure_teacher(app)
        teacher = db.session.execute(db.select(Teacher)).scalar_one()
        class_group = ClassGroup(
            class_code=f"RACE-{code}",
            name="并发人脸班",
            teacher_id=teacher.id,
        )
        student = Student(student_no=f"RACE-{code}", name="并发人脸学生")
        db.session.add_all([class_group, student])
        db.session.flush()
        db.session.add(
            ClassStudent(class_id=class_group.id, student_id=student.id)
        )
        db.session.commit()
        student_id = student.id
        teacher_username = teacher.username

    teacher_client = app.test_client()
    csrf = teacher_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    login = teacher_client.post(
        "/api/v1/auth/login",
        json={
            "username": teacher_username,
            "password": "test-password-123",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert login.status_code == 200
    student_client = app.test_client()
    assert (
        student_client.post(
            "/api/v1/student/session", json={"code": f"{code}-wechat"}
        ).status_code
        == 200
    )
    token = teacher_client.post(
        "/api/v1/enrollment-tokens",
        json={"student_id": student_id},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["token"]
    bound = student_client.post(
        "/api/v1/student/bind", json={"token": token}
    )
    assert bound.status_code == 200
    granted = student_client.post(
        "/api/v1/student/consent",
        json={
            "notice_version": app.config["CONSENT_NOTICE_VERSION"],
            "accepted": True,
        },
    )
    assert granted.status_code == 200
    return student_client, student_id


def test_consent_revoked_during_enrollment_inference_prevents_active_template(
    tmp_path,
):
    app = _file_app(tmp_path, "ENROLL-RACE")
    student_client, student_id = _bind_file_student(app, "ENROLL-RACE")
    result = {}

    class MutatingEngine(MockFaceEngine):
        def extract(self, image_bytes):
            def revoke():
                with app.app_context():
                    consent = db.session.execute(
                        db.select(ConsentRecord).filter_by(
                            student_id=student_id,
                            revoked_at=None,
                        )
                    ).scalar_one()
                    consent.revoked_at = utcnow()
                    db.session.commit()

            worker = threading.Thread(target=revoke)
            worker.start()
            worker.join(timeout=10)
            assert not worker.is_alive()
            result["embedding"] = super().extract(image_bytes)
            return result["embedding"]

    app.config["FACE_ENGINE_INSTANCE"] = MutatingEngine()

    response = _enroll(student_client)

    assert response.status_code == 409
    assert response.get_json()["code"] == 40006
    with app.app_context():
        assert (
            db.session.execute(db.select(FaceTemplate)).scalar_one_or_none()
            is None
        )


def test_deletion_during_enrollment_inference_prevents_active_template(
    tmp_path,
):
    app = _file_app(tmp_path, "ENROLL-DELETE")
    student_client, student_id = _bind_file_student(app, "ENROLL-DELETE")

    class DeletingEngine(MockFaceEngine):
        def extract(self, image_bytes):
            def delete():
                with app.app_context():
                    revoke_consent_and_delete(student_id)

            worker = threading.Thread(target=delete)
            worker.start()
            worker.join(timeout=10)
            assert not worker.is_alive()
            return super().extract(image_bytes)

    app.config["FACE_ENGINE_INSTANCE"] = DeletingEngine()

    response = _enroll(student_client)

    assert response.status_code == 401
    assert response.get_json()["code"] == 10002
    with app.app_context():
        assert (
            db.session.execute(db.select(FaceTemplate)).scalar_one_or_none()
            is None
        )


def test_concurrent_reenrollment_reuses_token_once(tmp_path, monkeypatch):
    app = _file_app(tmp_path, "TOKEN-RACE")
    _, student_id = _bind_file_student(app, "TOKEN-RACE")
    with app.app_context():
        raw_token = token_service.issue_enrollment_token(str(student_id))

    original = token_service.active_enrollment_token
    barrier = threading.Barrier(2)

    def synchronized_lookup(raw_token_value):
        token = original(raw_token_value)
        barrier.wait(timeout=10)
        return token

    monkeypatch.setattr(
        token_service, "active_enrollment_token", synchronized_lookup
    )

    def consume():
        with app.app_context():
            return token_service.consume_enrollment_token(
                raw_token, str(student_id)
            )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: consume(), range(2)))

    assert sorted(results) == [False, True]
    with app.app_context():
        token = db.session.execute(
            db.select(EnrollmentToken).order_by(EnrollmentToken.id.desc())
        ).scalars().first()
        assert token.used_at is not None
