"""Opt-in authenticated conversation tests. Only the extraction dependency is mocked."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
import json
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID

import anyio
import pytest
from sqlalchemy import select

from app.api.access import database
from app.api.conversation import extraction_provider
from app.core.temporal import zone_for
from app.main import app
from app.models import EventDraft, Product
from app.schemas.business import UtteranceCreate
from app.schemas.events import DraftUpdate
from app.schemas.extraction import ActivityBatch
from app.services.auth import AuthService
from app.services.conversation import ConversationService
from sakhi_genai.genai.activity_provider import FlatActivityExtractionProvider, ProviderUnsupportedTurn
from sakhi_genai.genai.config import Settings as GenAISettings
from sakhi_genai.genai.llm_client import LLMClient
from tests.test_auth_postgres import BASE, browser, cfg, writers
from tests.test_extraction import JARS, SALE, batch
from tests.test_integration_postgres import founder
from tests.test_ledger_postgres import post, setup_owner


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


@contextmanager
def app_provider(value):
    previous = (
        getattr(app.state, "genai_provider", None),
        getattr(app.state, "genai_initialized", False),
        getattr(app.state, "genai_status", "not_started"),
    )
    app.state.genai_provider = value
    app.state.genai_initialized = True
    app.state.genai_status = "initialized_not_wired"
    try:
        yield
    finally:
        app.state.genai_provider, app.state.genai_initialized, app.state.genai_status = previous


class MockGeminiModels:
    def __init__(self, text):
        self.text = text
        self.calls = []

    async def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(text=self.text)


def flat_provider_for_sale(source_text, *, unit="jar"):
    activity = {
        "intent": "sale", "product_name": "Pickle", "unit": unit,
        "quantity": "12", "unit_price": "130.00", "stated_total": None,
        "payment": "cash", "paid": None, "outstanding": None,
        "date_reference": "today", "apparently_current": None,
        "reference": None, "unresolved": None, "evidence": source_text,
    }
    models = MockGeminiModels(json.dumps({
        "disposition": "activity_batch", "language": "en-IN", "activities": [activity],
    }, ensure_ascii=False))
    sdk = SimpleNamespace(models=models)
    llm_client = LLMClient(GenAISettings("mock-key"), client=SimpleNamespace(aio=sdk))
    return FlatActivityExtractionProvider(
        llm_client, async_client=sdk, max_retries=0,
    ), models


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


def test_app_scoped_flat_provider_authenticated_cash_sale_confirmation_and_replay(founder):
    client, headers, service = founder
    source_text = "I sold 12 Pickle jars at 130 rupees each in cash today."
    assert client.get(BASE + "/products", headers=headers).json()[0]["name"] == "Pickle"
    product = service.get_product()
    assert (product.name, product.unit) == ("Pickle", "jar")
    assert client.put(
        BASE + "/businesses/me/opening-cash", headers=headers,
        json={"opening_cash": "0.00"},
    ).status_code == 200
    opening_event = post(service, "opening_stock", quantity=20)
    before = service.summary()
    assert before.recorded_inventory.value == 20
    assert before.available_cash.value == 0

    saved = client.post(BASE + "/utterances", headers=headers, json={
        "original_text": source_text, "language": "en-IN",
    })
    assert saved.status_code == 201 and saved.json()["draft_ids"] == []
    url = BASE + "/utterances/" + saved.json()["id"] + "/understand"
    provider_instance, models = flat_provider_for_sale(source_text, unit="jars")

    with app_provider(provider_instance):
        first = client.post(url, headers=headers, json={})
        assert first.status_code == 200
        body = first.json()
        assert body["status"] == "review_required"
        assert len(body["drafts"]) == 1
        assert body["drafts"][0]["fields"]["event_type"] == "cash_sale"
        assert body["drafts"][0]["fields"]["amount"] == "1560.00"
        assert body["drafts"][0]["fields"]["product_id"] == str(product.id)
        assert body["drafts"][0]["fields"]["quantity"] == "12"
        assert models.calls and len(models.calls) == 1
        assert source_text in models.calls[0]["contents"]
        assert "Pickle" in models.calls[0]["contents"]
        assert [event.id for event in service.events()] == [opening_event.id]
        assert service.summary() == before

        replay = client.post(url, headers=headers, json={})
        assert replay.status_code == 200 and replay.json() == body
        assert len(models.calls) == 1
        assert service.summary() == before

        draft_id = UUID(body["drafts"][0]["id"])
        reviewed = client.get(f"{BASE}/drafts/{draft_id}", headers=headers)
        assert reviewed.status_code == 200
        assert reviewed.json()["status"] == "pending"
        assert reviewed.json()["fields"] == body["drafts"][0]["fields"]
        confirmation = {
            "idempotency_key": "phase12d5b-sale-confirmation",
            "fields": reviewed.json()["fields"],
        }
        confirmed = client.post(
            f"{BASE}/drafts/{draft_id}/confirm", headers=headers, json=confirmation,
        )
        assert confirmed.status_code == 201
        assert confirmed.json()["event_type"] == "cash_sale"
        assert confirmed.json()["amount"] == "1560.00"
        assert confirmed.json()["quantity"] == "12"
        assert confirmed.json()["product_id"] == str(product.id)

        repeated = client.post(
            f"{BASE}/drafts/{draft_id}/confirm", headers=headers, json=confirmation,
        )
        assert repeated.status_code == 201
        assert repeated.json()["id"] == confirmed.json()["id"]
        assert service.get_draft(draft_id).status == "confirmed"
        final = service.summary()
        assert final.recorded_inventory.value == 8
        assert final.available_cash.value == 1560
        assert final.net_cash_movement.value == 1560
        events = service.events()
        assert len(events) == 2
        sales = [event for event in events if event.event_type == "cash_sale"]
        assert len(sales) == 1
        assert sales[0].amount == 1560 and sales[0].quantity == 12

        after_confirmation_replay = client.post(url, headers=headers, json={})
        assert after_confirmation_replay.status_code == 200
        assert after_confirmation_replay.json()["drafts"][0]["status"] == "confirmed"
        assert after_confirmation_replay.json()["status"] == "closed"
        assert len(models.calls) == 1
        assert len([event for event in service.events() if event.event_type == "cash_sale"]) == 1


def test_exact_live_failure_sentence_creates_review_draft_without_ledger_effects(founder):
    client, headers, service = founder
    # The founder fixture allows one active product. Deactivate its seed product
    # in this isolated schema, then register the exact product used by the utterance.
    registered_product = service.db.get(Product, service.get_product().id)
    registered_product.is_active = False
    service.db.commit()
    registered = client.post(BASE + "/products", headers=headers,
                             json={"name": "Chicken Pickle", "unit": "jar"})
    assert registered.status_code == 201, registered.text
    registered_id = registered.json()["id"]
    source_text = (
        "Yesterday, I sold five jars of Chicken Pickle for five hundred rupees "
        "and received the full payment."
    )
    raw_activity = {
        "intent": "sale", "product_name": "Chicken Pickle", "unit": "jars",
        "quantity": "five", "unit_price": None, "stated_total": "five hundred",
        "payment": "unknown", "paid": None, "outstanding": None,
        "date_reference": "yesterday", "apparently_current": None,
        "reference": None, "unresolved": None, "evidence": source_text,
    }
    models = MockGeminiModels(json.dumps({
        "disposition": "activity_batch", "language": "en-IN", "activities": [raw_activity],
    }, ensure_ascii=False))
    sdk = SimpleNamespace(models=models)
    llm = LLMClient(GenAISettings("mock-key"), client=SimpleNamespace(aio=sdk))
    provider_instance = FlatActivityExtractionProvider(llm, async_client=sdk, max_retries=0)
    saved = client.post(BASE + "/utterances", headers=headers, json={
        "original_text": source_text, "language": "en-IN",
    })
    assert saved.status_code == 201
    url = BASE + "/utterances/" + saved.json()["id"] + "/understand"
    before_events = service.events()
    before_summary = service.summary()

    with app_provider(provider_instance):
        understood = client.post(url, headers=headers, json={})

    assert understood.status_code == 200
    body = understood.json()
    assert body["status"] == "review_required", body
    draft = body["drafts"][0]
    assert draft["fields"]["event_type"] == "cash_sale"
    assert draft["fields"]["amount"] == "500.00"
    assert draft["fields"]["quantity"] == "5"
    assert draft["fields"]["product_id"] == registered_id
    assert body["original_sales"][draft["id"]]["status"] == "ready_for_review"
    assert service.events() == before_events
    assert service.summary() == before_summary


def test_unsupported_turn_maps_to_safe_422_without_creating_draft(founder, writers):
    class UnsupportedProvider:
        async def extract(self, context):
            raise ProviderUnsupportedTurn("private model details must not escape")

    client, headers, service = founder
    saved = client.post(BASE + "/utterances", headers=headers, json={
        "original_text": "Maybe do something with that one.", "language": "en-IN",
    })
    assert saved.status_code == 201
    utterance_id = UUID(saved.json()["id"])
    url = BASE + "/utterances/" + str(utterance_id) + "/understand"

    with app_provider(UnsupportedProvider()):
        response = client.post(url, headers=headers, json={})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unsupported_utterance"
    assert "private model details" not in response.text
    with writers() as db:
        assert db.scalar(select(EventDraft.id).filter_by(utterance_id=utterance_id)) is None
    assert service.events() == []


def test_trusted_extraction_context_excludes_another_business_product(founder, writers):
    client, headers, service = founder
    saved = client.post(BASE + "/utterances", headers=headers, json={
        "original_text": "I made 2 Cake pieces today.", "language": "en-IN",
    })
    assert saved.status_code == 201
    with writers() as db:
        foreign_service = setup_owner(db)
        foreign_product = foreign_service.get_product()
        snapshot = ConversationService(db, service.owner_id).capture(
            UUID(saved.json()["id"]), None, "Asia/Kolkata",
        )
        assert foreign_product.name == "Cake"
        assert all(product.name != foreign_product.name for product in snapshot.context.products)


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
