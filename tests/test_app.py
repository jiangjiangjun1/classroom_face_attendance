def test_health_returns_request_id(client):
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.get_json()
    assert body["code"] == 0
    assert body["message"] == "ok"
    assert body["data"]["status"] == "healthy"
    assert body["request_id"]


def test_api_404_uses_unified_response(client):
    response = client.get("/api/v1/missing")

    assert response.status_code == 404
    body = response.get_json()
    assert body["code"] == 10004
    assert body["request_id"]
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
