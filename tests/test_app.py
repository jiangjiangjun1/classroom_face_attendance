def test_health_returns_request_id(client):
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.get_json()
    assert body["code"] == 0
    assert body["message"] == "ok"
    assert body["data"]["status"] == "healthy"
    assert body["data"]["checks"]["database"]["status"] == "ok"
    assert body["data"]["checks"]["face_model"]["configured"] is True
    assert body["data"]["checked_at"].endswith("Z")
    assert body["request_id"]


def test_api_404_uses_unified_response(client):
    response = client.get("/api/v1/missing")

    assert response.status_code == 404
    body = response.get_json()
    assert body["code"] == 10004
    assert body["request_id"]


def test_health_reports_model_configuration_without_exposing_path(app):
    missing_path = "/definitely-not-present/private-face-weights.pt"
    app.config.update(
        FACE_ENGINE="mobilenet",
        FACE_MODEL_WEIGHTS=missing_path,
        FACE_ALLOW_MOCK=False,
    )

    response = app.test_client().get("/api/v1/health")

    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["status"] == "degraded"
    model = data["checks"]["face_model"]
    assert model["configured"] is False
    assert model["status"] == "unconfigured"
    assert missing_path not in response.get_data(as_text=True)


def test_health_probes_cached_model_readiness_without_exposing_failure(
    app,
):
    from app.services.face import ModelUnavailableError

    class BrokenReadinessEngine:
        model_version = "broken-v1"

        def __init__(self):
            self.probes = 0

        def warmup(self):
            self.probes += 1
            raise ModelUnavailableError(
                "/private/path/should-not-leak.pt is corrupt"
            )

    engine = BrokenReadinessEngine()
    app.config.update(
        FACE_ENGINE="mobilenet",
        FACE_ENGINE_INSTANCE=engine,
        FACE_MODEL_WEIGHTS="/private/path/should-not-leak.pt",
    )

    response = app.test_client().get("/api/v1/health")

    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["status"] == "degraded"
    assert data["checks"]["face_model"]["configured"] is False
    assert data["checks"]["face_model"]["status"] == "unconfigured"
    assert engine.probes == 1
    assert "/private/path" not in response.get_data(as_text=True)


def test_health_reports_database_unavailability():
    from app import create_app
    from app.config import Config

    broken = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "SQLALCHEMY_DATABASE_URI": (
                "sqlite:////definitely-missing-directory/attendance.db"
            ),
            "AUTO_CREATE_DB": False,
            "FACE_ENGINE": "mock",
            "FACE_ALLOW_MOCK": True,
            "FACE_MODEL_VERSION": "mock-v1",
            "TEACHER_USERNAME": None,
            "TEACHER_PASSWORD": None,
        }
    )

    response = broken.test_client().get("/api/v1/health")

    assert response.status_code == 503
    body = response.get_json()
    assert body["code"] == 50001
    assert body["data"]["status"] == "unavailable"
    assert body["data"]["checks"]["database"]["status"] == "unavailable"
    assert "definitely-missing-directory" not in response.get_data(as_text=True)
import pytest

from app import create_app




def test_production_requires_explicit_secret_key():
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app(
            {
                "TESTING": False,
                "SECRET_KEY": "",
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                "AUTO_CREATE_DB": False,
            }
        )
