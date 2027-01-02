from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app, settings

ID = str(uuid4())
WHEN = "2026-01-01T00:00:00Z"
ACTION = {"idempotency_key": "example", "occurred_at": WHEN}
CASES = [
    ("GET", "/products", None, 200),
    ("POST", "/drafts/{id}/cancel", None, 200),
    ("GET", "/orders/{id}/decision", None, 200),
    ("GET", "/reconciliations/{id}", None, 200),
    ("PUT", "/reconciliations/{id}/drafts/{utterance_id}", {
        "product_id": ID, "event_type": "production", "quantity": "2", "occurred_at": WHEN}, 200),
    ("PUT", "/reconciliations/{id}/explanations", {"draft_ids": []}, 200),
    ("POST", "/reconciliations/{id}/cancel", None, 200),
    ("PUT", "/businesses/me/opening-cash", {"opening_cash": "0.00"}, 200),
    ("POST", "/businesses", {"name": "Shop"}, 201),
    ("GET", "/businesses/me", None, 200),
    ("POST", "/products", {"name": "Box", "unit": "piece"}, 201),
    ("POST", "/utterances", {"original_text": "5 boxes అమ్మాను"}, 201),
    ("GET", "/drafts/{id}", None, 200),
    ("POST", "/utterances/{id}/understand", {}, 200),
    ("PATCH", "/drafts/{id}", {"quantity": "1.5"}, 200),
    ("POST", "/drafts/{id}/confirm", {"idempotency_key": "example", "fields": {
        "event_type": "expense", "amount": "5.25", "occurred_at": WHEN}}, 201),
    ("GET", "/events", None, 200),
    ("POST", "/events/{id}/reverse", ACTION, 201),
    ("GET", "/summary", None, 200),
    ("POST", "/reconciliations", {"observation": {
        "product_id": ID, "quantity": 0, "observed_at": WHEN}}, 201),
    ("POST", "/reconciliations/{id}/confirm", {"idempotency_key": "key", "draft_ids": []}, 200),
    ("PUT", "/cost-profile", {"product_id": ID, "batch_quantity": 10,
                              "batch_material_cost": "50.00"}, 200),
    ("POST", "/orders/check", {"product_id": ID, "quantity": 2,
                               "unit_selling_price": "10.50", "deadline": "2099-01-01T00:00:00Z"}, 200),
    ("POST", "/orders/{id}/accept", ACTION, 200),
    ("POST", "/orders/{id}/advance", {**ACTION, "amount": "2.50"}, 201),
    ("GET", "/records", None, 200),
    ("POST", "/stock/confirm", {"idempotency_key": "stock", "product_id": ID,
                                "kind": "stock_received", "quantity": "2", "confirmed": True}, 201),
    ("GET", "/records/stock", None, 200),
    ("POST", "/speech/tts", {"text": "Hello", "language_code": "en-IN"}, 200),
    ("POST", "/speech/stt", None, 200),
    ("DELETE", "/users/me", None, 204),
]


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize("method,path,body,status", CASES)
def test_contract(client, method, path, body, status):
    url = settings.api_prefix + path
    operation = client.get("/openapi.json").json()["paths"][url][method.lower()]
    assert {str(status), "400", "401", "403", "404", "409", "422", "500", "501"} <= set(
        operation["responses"]
    )
    if body is not None:
        assert operation["requestBody"]["required"]
    response = client.request(method, url.format(id=ID, utterance_id=ID), json=body)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert response.headers["X-Error-Code"] == "unauthorized"


def test_health_and_routes(client):
    paths = client.get("/openapi.json").json()["paths"]
    auth_paths = {settings.api_prefix + "/auth/" + action
                  for action in ["request-otp", "verify-otp", "register", "login", "me", "logout"]}
    for action, success in [("register", "201"), ("login", "200")]:
        operation = paths[settings.api_prefix + "/auth/" + action]["post"]
        assert operation["requestBody"]["required"]
        assert {success, "401", "403", "409", "422", "429", "503"} <= set(operation["responses"])
    assert set(paths) == auth_paths | {"/", "/health", settings.api_prefix + "/health"} | {
        settings.api_prefix + path for _, path, _, _ in CASES
    }
    for path in ["/health", settings.api_prefix + "/health"]:
        assert client.get(path).json() == {"status": "ok"}


def test_safe_errors(client):
    response = client.get(settings.api_prefix + "/drafts/bad-id")
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["location"] == ["path", "id"]
    response = client.post(settings.api_prefix + "/businesses", json={"owner_id": "private-value"})
    assert response.status_code == 422
    assert "private-value" not in response.text
    assert {d["code"] for d in response.json()["error"]["details"]} == {"missing", "extra_forbidden"}
    assert client.get(settings.api_prefix + "/missing").headers["X-Error-Code"] == "not_found"
