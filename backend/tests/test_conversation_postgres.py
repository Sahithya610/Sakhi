"""Opt-in authenticated conversation tests. Only the extraction dependency is mocked."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from threading import Barrier
from unittest.mock import AsyncMock, patch
from uuid import UUID

import anyio
import pytest
from sqlalchemy import select

from app.api.access import database
from app.api.conversation import extraction_provider
from app.core.temporal import zone_for
from app.main import app
from app.models import EventDraft
from app.schemas.business import UtteranceCreate
from app.schemas.events import DraftUpdate
from app.schemas.extraction import ActivityBatch
from app.services.auth import AuthService
from tests.test_auth_postgres import BASE, browser, cfg, writers
from tests.test_extraction import JARS, SALE, batch
from tests.test_integration_postgres import founder
from tests.test_ledger_postgres import setup_owner


def source(founder):
    client, headers, _ = founder
    response = client.post(BASE + "/utterances", headers=headers,
                           json={"original_text": "12 jars at 130", "language": "te-IN"})
    assert response.status_code == 201 and response.json()["draft_ids"] == []
    return BASE + "/utterances/" + response.json()["id"] + "/understand", response.json()


def result(*items):
    return ActivityBatch.model_validate(batch(*items))


@pytest.fixture
def provider(browser):
    mock = AsyncMock()
    mock.extract.return_value = result(SALE)
    with patch.dict(app.dependency_overrides, {extraction_provider: lambda: mock}):
        yield mock


def test_security_and_disabled_provider(founder):
    client, headers, service = founder
    url, _ = source(founder)
    assert client.post(url, json={}).status_code == 403
    assert client.post(url, headers={**headers, "Origin": "https://invalid.example"}, json={}).status_code == 403
    response = client.post(url, headers=headers, json={"private-key": SALE})
    assert response.status_code == 422 and "private-key" not in response.text
    assert client.post(url, headers=headers, content=b" " * 1024 + b"{}").status_code == 422
    disabled = client.post(url, headers=headers, json={})
    assert disabled.status_code == 503 and disabled.json()["error"]["code"] == "extraction_unavailable"
    other = setup_owner(service.db)
    foreign = other.save_utterance(UtteranceCreate(original_text="private"))
    path = f"{BASE}/utterances/{foreign.id}/understand"
    assert client.post(path, headers=headers, json={}).status_code == 404
    draft, = other.submit_extraction(foreign.id, result(SALE), timezone_name="UTC")
    assert client.post(url, headers=headers, json={"pending_draft_id": str(draft.id)}).status_code == 404


def test_review_retry_and_correction(founder, provider, writers):
    client, headers, service = founder
    url, item = source(founder)
    before = service.summary()
    sessions = []

    @contextmanager
    def tracked():
        with writers() as db:
            sessions.append(db)
            yield db

    async def respond(context):
        assert sessions and all(not db.in_transaction() for db in sessions)
        assert context.original_text == item["original_text"] and context.preferred_language == "te-IN"
        assert context.pending is None and context.products[0].name == "Pickle"
        return result(SALE, dict(**JARS, intent="gift", quantity=3), {"intent": "records"})

    provider.extract.side_effect = respond
    with patch.dict(app.dependency_overrides, {database: lambda: tracked}):
        response = client.post(url, headers=headers, json={})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "review_required" and body["language"] == "te-IN"
    sale, gift = body["drafts"]
    assert sale["status"] == gift["status"] == "pending"
    assert sale["fields"]["amount"] == "1560.00" and gift["fields"]["quantity"] == "3"
    assert sale["provenance"]["amount"]["state"] == "estimated"
    path = BASE + "/drafts/" + sale["id"]
    edited = client.patch(path, headers=headers, json={"quantity": 11, "amount": 1430}).json()
    stale = {"fields": sale["fields"], "idempotency_key": "prior-review"}
    assert client.post(path + "/confirm", headers=headers, json=stale).status_code == 409
    retry = client.post(url, headers=headers, json={}).json()
    assert retry["drafts"] == [edited, gift] and retry["proposals"] == body["proposals"]
    provider.extract.assert_awaited_once()
    assert service.events() == [] and service.summary() == before


def test_clarifications_and_price_replacement(founder, provider):
    client, headers, service = founder
    url, source_data = source(founder)
    provider.extract.return_value = result(
        dict(intent="gift", quantity=3, apparently_current=True),
        dict(intent="damage", product_name="Unknown", date_reference="last summer", apparently_current=True),
        dict(intent="expense", date_reference=None, apparently_current=True),
        {**SALE, "stated_total": 999},
    )
    response = client.post(url, json={}, headers={**headers, "X-Timezone": "Pacific/Honolulu"}).json()
    assert response["status"] == "clarification_required"
    first, unknown, ambiguous, conflict = response["clarifications"]
    local = datetime.fromisoformat(source_data["created_at"]).astimezone(zone_for("Pacific/Honolulu"))
    assert first["suggested_date"] == local.date().isoformat()
    assert first["suggested_product_id"] == str(service.get_product().id)
    assert unknown["suggested_product_id"] is None
    assert unknown["suggested_date"] is ambiguous["suggested_date"] is None
    fields = response["drafts"][0]["fields"]
    assert fields["product_id"] is fields["occurred_at"] is None
    assert response["drafts"][3]["contradictions"]
    assert response["original_sales"][conflict["draft_id"]]["derived_total"] == "1560.00"
    assert "cancel and replace" in conflict["questions"][0]
    path = BASE + "/drafts/" + conflict["draft_id"]
    assert client.post(path + "/cancel", headers=headers).json()["status"] == "rejected"
    replacement, _ = source(founder)
    provider.extract.return_value = result(SALE)
    new = client.post(replacement, json={}, headers=headers).json()["drafts"][0]
    assert new["id"] != conflict["draft_id"] and service.events() == []


def test_explicit_pending_context_rechecked(founder, provider):
    client, headers, service = founder
    url, _ = source(founder)
    draft = client.post(url, headers=headers, json={}).json()["drafts"][0]
    second, _ = source(founder)

    async def change(context):
        assert context.pending.amount == 1560
        service.correct(UUID(draft["id"]), DraftUpdate(amount=100))
        return result(SALE)

    provider.extract.side_effect = change
    response = client.post(second, headers=headers, json={"pending_draft_id": draft["id"]})
    assert response.status_code == 409 and response.json()["error"]["code"] == "context_changed"
    assert service.events() == []


@pytest.mark.parametrize("conflicting", [False, True])
def test_two_requests_one_batch(founder, provider, conflicting):
    client, headers, service = founder
    url, _ = source(founder)
    barrier = Barrier(2, timeout=8)

    async def concurrent(context):
        position = await anyio.to_thread.run_sync(barrier.wait)
        return result({**SALE, "quantity": 13}) if conflicting and position else result(SALE)

    provider.extract.side_effect = concurrent

    def understand(_):
        return client.post(url, headers=headers, json={})

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = sorted(pool.map(understand, range(2)), key=lambda r: r.status_code)
    assert first.status_code == 200 and len(first.json()["drafts"]) == 1
    if conflicting:
        assert second.status_code == 409 and second.json()["error"]["code"] == "extraction_conflict"
    else:
        assert second.status_code == 200 and first.json() == second.json()
    assert understand(None).json() == first.json()
    assert provider.extract.await_count == 2
    assert service.events() == []


@pytest.mark.parametrize("action", ["delete_account", "logout"])
def test_revoked_during_extraction(founder, provider, writers, cfg, browser, action):
    client, headers, _ = founder
    url, item = source(founder)
    token = client.cookies.get("__Host-sakhi")

    async def revoke(context):
        with writers() as db:
            getattr(AuthService(db, cfg, browser[1]), action)(token)
        return result(SALE)

    provider.extract.side_effect = revoke
    assert client.post(url, headers=headers, json={}).status_code == 401
    with writers() as db:
        assert db.scalar(select(EventDraft.id).filter_by(utterance_id=UUID(item["id"]))) is None


def test_failure_then_proposal_only_retry(founder, provider):
    client, headers, service = founder
    url, _ = source(founder)
    provider.extract.side_effect = [TimeoutError("private"), {"debug": "private"},
                                    result({"intent": "advance"}), result({"intent": "cash_query"})]
    for code in [504, 502]:
        response = client.post(url, headers=headers, json={})
        assert response.status_code == code and "private" not in response.text
    for intent in ["advance", "cash_query"]:
        response = client.post(url, headers=headers, json={}).json()
        assert not response["drafts"] and response["proposals"][0]["intent"] == intent
    assert service.events() == []
