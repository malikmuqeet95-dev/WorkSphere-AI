from fastapi.testclient import TestClient

from app.main import create_app

client = TestClient(create_app())


def test_versioned_health_endpoint():
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_version_endpoint():
    response = client.get("/api/v1/version")

    assert response.status_code == 200
    assert response.json()["application"] == "WorkSphere AI"
    assert response.json()["version"]


def test_legacy_health_endpoint():
    response = client.get("/health")

    assert response.status_code == 200


def test_versioned_openapi_routes():
    response = client.get("/openapi.json")

    assert response.status_code == 200

    paths = response.json()["paths"]

    assert "/api/v1/health" in paths
    assert "/api/v1/version" in paths
    assert "/api/v1/ready" in paths
