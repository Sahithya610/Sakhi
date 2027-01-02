import pytest
from fastapi.testclient import TestClient

from app.main import app, settings


@pytest.fixture
def client():
    with TestClient(app) as client:
        yield client


def test_default_lifespan_has_no_external_providers(client):
    assert app.state.genai_provider is None
    assert app.state.genai_initialized is False
    assert client.app_state["speech"] is None
    assert client.app_state["transcription"] is None


def test_root(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.json() == {"name": settings.app_name, "version": settings.app_version}


@pytest.mark.parametrize("path", ["/health", f"{settings.api_prefix}/health"])
def test_health(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_missing_route(client):
    response = client.get(f"{settings.api_prefix}/missing")
    assert response.status_code == 404
    assert response.json() == {"error": {"status": 404, "message": "Not Found"}}


def test_method_not_allowed(client):
    response = client.post(f"{settings.api_prefix}/health")
    assert response.status_code == 405
    assert response.json()["error"]["status"] == 405
    assert "GET" in response.headers["allow"]


def test_swagger(client):
    docs = client.get("/docs")
    assert docs.status_code == 200
    assert "SwaggerUIBundle" in docs.text
    assert "/openapi.json" in docs.text
    schema = client.get("/openapi.json").json()
    assert "get" in schema["paths"][f"{settings.api_prefix}/health"]


def test_cors(client):
    for url in settings.cors_origins:
        origin = str(url).rstrip("/")
        response = client.get("/health", headers={"Origin": origin})
        assert response.headers["access-control-allow-origin"] == origin
    response = client.get("/health", headers={"Origin": "https://untrusted.invalid"})
    assert "access-control-allow-origin" not in response.headers
