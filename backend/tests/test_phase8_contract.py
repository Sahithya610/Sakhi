"""Phase 8 contract checks that need no database."""
import pytest
from fastapi.testclient import TestClient

from app.main import app, settings


@pytest.mark.parametrize("method,path,body", [
    ("GET", "/records", None),
    ("GET", "/records?view=diary", None),
    ("DELETE", "/users/me", {"confirmation": "DELETE MY ACCOUNT"}),
])
def test_phase8_requires_session(method, path, body):
    with TestClient(app) as client:
        response = client.request(method, settings.api_prefix + path, json=body,
                                  headers={"X-User-Id": "spoofed"})
        assert response.status_code == 401
        assert response.json() == {"error": {
            "status": 401, "code": "unauthorized", "message": "Authentication required",
        }}
        assert response.headers["cache-control"] == "no-store"


def test_phase8_openapi():
    paths = app.openapi()["paths"]
    get = paths[settings.api_prefix + "/records"]["get"]
    assert {p["name"] for p in get["parameters"] if p["in"] == "query"} == {
        "start_date", "end_date", "limit", "offset", "view",
    }
    view = next(p["schema"] for p in get["parameters"] if p["name"] == "view")
    assert view["default"] == "ledger" and set(view["enum"]) == {"ledger", "diary"}
    delete = paths[settings.api_prefix + "/users/me"]["delete"]
    assert delete["requestBody"]["required"]
    assert "content" not in delete["responses"]["204"]
