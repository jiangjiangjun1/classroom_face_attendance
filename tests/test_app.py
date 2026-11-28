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
