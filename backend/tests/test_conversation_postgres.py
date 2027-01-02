"""Opt-in authenticated conversation tests with mock SDK or extraction dependency."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta
from decimal import Decimal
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
from app.models import EventDraft, Product, Utterance
from app.schemas.business import UtteranceCreate
from app.schemas.events import DraftUpdate
from app.schemas.extraction import ActivityBatch
from app.services.auth import AuthService
from app.services.conversation import ConversationService
from sakhi_genai.genai.activity_provider import (
    FlatActivityExtractionProvider, FlatProviderActivity, ProviderUnsupportedTurn,
)
from sakhi_genai.genai.config import Settings as GenAISettings
from sakhi_genai.genai.llm_client import LLMClient
from tests.test_auth_postgres import BASE, browser, cfg, login, phone, writers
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


def flat_provider_for_activity(source_text, **values):
    activity = dict.fromkeys(FlatProviderActivity.model_fields)
    activity.update(values, evidence=source_text)
    models = MockGeminiModels(json.dumps({
        "disposition": "activity_batch", "language": "mixed", "activities": [activity],
    }, ensure_ascii=False))
    sdk = SimpleNamespace(models=models)
    llm_client = LLMClient(GenAISettings("mock-key"), client=SimpleNamespace(aio=sdk))
    return FlatActivityExtractionProvider(
        llm_client, async_client=sdk, max_retries=0,
    ), models


def assert_persisted_review(service, saved, draft, intent, zone):
    with service.db.begin():
        original = service.db.get(Utterance, UUID(saved["id"]))
        row = service.db.get(EventDraft, UUID(draft["id"]))
        assert row.status == "pending" and row.utterance_id == original.id
        assert row.business_id == original.business_id
        assert row.payload["fields"] == draft["fields"]
        assert row.provenance["extraction_timezone"] == zone
        origin = row.provenance["adapter"]
        assert origin["language"] == original.language == saved["language"]
        assert origin["activity"]["intent"] == intent
        assert origin["activity"]["evidence"] == original.original_text == saved["original_text"]
        return origin["activity"]


def regional_review(founder, locale, text, fact, days_back):
    client, csrf, service = founder
    # Use a non-default calendar, then replay the review from another timezone.
    zone = "Pacific/Honolulu"
    headers = {**csrf, "X-Timezone": zone}
    assert client.put(BASE + "/businesses/me/opening-cash", headers=headers,
                      json={"opening_cash": "1000.00"}).status_code == 200
    post(service, "opening_stock", quantity=20)
    before, events = service.summary(), service.events()
    saved = client.post(BASE + "/utterances", headers=headers,
                        json={"original_text": text, "language": locale})
    assert saved.status_code == 201
    source_data = saved.json()
    assert source_data["original_text"] == text and source_data["draft_ids"] == []
    url = f"{BASE}/utterances/{source_data['id']}/understand"
    instance, models = flat_provider_for_activity(text, **fact)
    with app_provider(instance):
        response = client.post(url, headers=headers, json={})
        assert response.status_code == 200, response.text
        body = response.json()
        replay = client.post(url, headers={**csrf, "X-Timezone": "Pacific/Auckland"}, json={})
        assert replay.json() == body
    call, = models.calls
    assert call["model"] == "gemini-3.5-flash-lite" and text in call["contents"]
    assert body["language"] == locale
    draft, = body["drafts"]
    fields = draft["fields"]
    stored = assert_persisted_review(service, source_data, draft, fact["intent"], zone)
    assert stored["date_reference"] == fact["date_reference"]
    if days_back is None:
        assert fields["occurred_at"] is None and "occurred_at" in draft["missing_fields"]
    else:
        local = datetime.fromisoformat(source_data["created_at"]).astimezone(zone_for(zone))
        assert fields["occurred_at"] == (local.date() - timedelta(days=days_back)).isoformat()
        assert draft["activity_context"]["timezone"] == zone
    if fact.get("product_name"):
        assert fields["product_id"] == str(service.get_product().id)
        assert stored["unit"] == fact["unit"]
    if fact["intent"] == "sale":
        expected_payment = "cash" if "full payment mila" in text else fact["payment"]
        assert stored["payment"] == expected_payment
        assert stored["stated_total"] == fact.get("stated_total")
    assert service.events() == events and service.summary() == before
    return body, draft, url


@pytest.mark.parametrize("locale,text,fact,days,kind,quantity,amount,inventory,cash,due", [
    pytest.param("te-IN", "ఈరోజు 5 Pickle జార్లను ఒక్కొక్కటి 200 రూపాయలకు అప్పుగా అమ్మాను.",
                 dict(intent="sale", product_name="Pickle", unit="జార్లను", quantity="5",
                      unit_price="200.00", payment="credit", date_reference="ఈరోజు"),
                 0, "credit_sale", "5", "1000.00", 15, "1000", "1000", id="telugu"),
    pytest.param("te-IN", "Ninna mangoes kosam 250 rupees spend chesanu.",
                 dict(intent="expense", stated_total="250.00", date_reference="Ninna"),
                 1, "expense", None, "250.00", 20, "750", "0", id="telugu-english"),
    pytest.param("hi-IN", "आज तीन जार Pickle बनाया।",
                 dict(intent="production", product_name="Pickle", unit="जार",
                      quantity="तीन", date_reference="आज"),
                 0, "production", "3", None, 24, "1000", "0", id="hindi"),
    pytest.param("hi-IN", "Aaj 3 Pickle jars 100.25 rupees each beche, full payment mila.",
                 dict(intent="sale", product_name="Pickle", unit="jars", quantity="3",
                      unit_price="100.25", payment="unknown", date_reference="Aaj"),
                 0, "cash_sale", "3", "300.75", 17, "1300.75", "0", id="hindi-english"),
    pytest.param("kn-IN", "ನಿನ್ನೆ ಎರಡು ಜಾರ್ Pickle 200 ರೂಪಾಯಿಗೆ ಸಾಲಕ್ಕೆ ಮಾರಿದೆ.",
                 dict(intent="sale", product_name="Pickle", unit="ಜಾರ್", quantity="ಎರಡು",
                      stated_total="200.00", payment="credit", date_reference="ನಿನ್ನೆ"),
                 1, "credit_sale", "2", "200.00", 18, "1000", "200", id="kannada"),
    pytest.param("kn-IN", "Ninne oil ge 50.25 rupees spend madide.",
                 dict(intent="expense", stated_total=None, date_reference="Ninne"),
                 1, "expense", None, "50.25", 20, "949.25", "0", id="kannada-english"),
])
def test_regional_ledger_acceptance(founder, locale, text, fact, days, kind, quantity, amount,
                                    inventory, cash, due):
    client, headers, service = founder
    body, draft, url = regional_review(founder, locale, text, fact, days)
    assert body["status"] == "review_required" and not body["clarifications"]
    fields = draft["fields"]
    assert (fields["event_type"], fields["quantity"], fields["amount"]) == (kind, quantity, amount)
    if locale in ("hi-IN", "kn-IN"):
        message = body["read_backs"][draft["id"]]
        assert ("दर्ज" if locale == "hi-IN" else "ದಾಖಲಿಸಲೇ") in message
        assert (amount or quantity) in message and fields["occurred_at"] in message
    if fact.get("unit_price"):
        sale = body["original_sales"][draft["id"]]
        assert sale["total_source"] == "quantity_times_unit_price"
        assert Decimal(sale["exact_product"]) == Decimal(amount)
    path = f"{BASE}/drafts/{draft['id']}/confirm"
    request = {"fields": fields, "idempotency_key": "regional-review"}
    assert client.post(path, headers=headers, json={**request, "reply": "maybe"}).status_code == 422
    if (locale, kind) in {("hi-IN", "production"), ("kn-IN", "expense")}:
        patch = {"quantity": "4"} if kind == "production" else {"amount": "50.75"}
        edited = client.patch(path.removesuffix("/confirm"), headers=headers, json=patch)
        assert edited.status_code == 200
        stale = client.post(path, headers=headers, json=request)
        assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_draft"
        refresh = client.post(url, headers=headers, json={}).json()
        review = refresh["read_backs"][draft["id"]]
        assert ("4 jar Pickle" if kind == "production" else "₹50.75") in review
        assert ("उत्पादन" if kind == "production" else "ವೆಚ್ಚ") in review
        request["fields"] = edited.json()["fields"]
    assert len(service.events()) == 1
    posted = client.post(path, headers=headers, json=request)
    assert posted.status_code == 201, posted.text
    assert posted.json()["draft_id"] == draft["id"]
    assert all(posted.json()[key] == request["fields"][key] for key in
               ("event_type", "amount", "quantity", "product_id", "occurred_at"))
    assert client.post(path, headers=headers, json=request).json()["id"] == posted.json()["id"]
    assert client.post(path, headers=headers, json={**request, "idempotency_key": "other"}).status_code == 409
    assert service.get_draft(UUID(draft["id"])).status == "confirmed"
    assert len(service.events()) == 2
    after = service.summary()
    assert after.recorded_inventory.value == Decimal(inventory)
    assert after.available_cash.value == Decimal(cash)
    assert after.outstanding_receivables.value == Decimal(due)


@pytest.mark.parametrize("locale,text,fact,days,question,action", [
    pytest.param("hi-IN", "Kal 5 Pickle jars 500 rupees mein beche.",
                 dict(intent="sale", product_name="Pickle", unit="jars", quantity="5",
                      stated_total="500.00", payment="unknown", date_reference="Kal"),
                 None, "तारीख", "review_payment", id="ambiguous-kal"),
    pytest.param("kn-IN", "ಇಂದು 2 ಜಾರ್ Pickle 200 ರೂಪಾಯಿಗೆ ಮಾರಿದೆ.",
                 dict(intent="sale", product_name="Pickle", unit="ಜಾರ್", quantity="2",
                      stated_total="200.00", payment="unknown", date_reference="ಇಂದು"),
                 0, "ಸಾಲ", "review_payment", id="missing-payment"),
    pytest.param("hi-IN", "आज 2 जार Pickle 100.25 रुपये प्रति जार, कुल 220 रुपये नकद।",
                 dict(intent="sale", product_name="Pickle", unit="जार", quantity="2",
                      unit_price="100.25", stated_total="220.00", payment="cash", date_reference="आज"),
                 0, "मेल नहीं", "edit", id="contradiction"),
    pytest.param("kn-IN", "Ivattu 2 Pickle jars 200 rupees ge maaride, 80 paid, 120 baaki.",
                 dict(intent="sale", product_name="Pickle", unit="jars", quantity="2",
                      stated_total="200.00", payment="partial", paid="80.00", outstanding="120.00",
                      date_reference="Ivattu"),
                 0, None, "partial", id="partial"),
])
def test_regional_clarification_acceptance(founder, locale, text, fact, days, question, action):
    client, headers, service = founder
    body, draft, url = regional_review(founder, locale, text, fact, days)
    if action == "partial":
        assert body["status"] == "review_required" and not body["clarifications"]
        assert draft["fields"]["received"] == "80.00"
        assert body["original_sales"][draft["id"]]["balance_due"] == "120.00"
        assert client.post(BASE + "/drafts/" + draft["id"] + "/cancel", headers=headers).status_code == 200
        assert len(service.events()) == 1
        return
    assert body["status"] == "clarification_required" and not body["read_backs"]
    help_item, = body["clarifications"]
    assert help_item["action"] == action and any(question in q for q in help_item["questions"])
    assert draft["fields"]["amount"] == (fact["stated_total"] if action == "review_payment" else None)
    sale = body["original_sales"][draft["id"]]
    path = f"{BASE}/drafts/{draft['id']}"
    if action == "review_payment":
        assert "event_type" in draft["missing_fields"] and "payment" in sale["missing_fields"]
        if days is None:
            assert any("उधार" in q for q in help_item["questions"])
    else:
        assert draft["contradictions"] and sale["derived_total"] == "200.50"
        error = "financial_review"
        # A fully shaped confirmation must still fail the original financial checks.
        patch_fields = {"event_type": "cash_sale", "amount": fact["stated_total"]}
        edited = client.patch(path, headers=headers, json=patch_fields)
        assert edited.status_code == 200
        rejected = client.post(path + "/confirm", headers=headers, json={
            "fields": edited.json()["fields"], "idempotency_key": "invalid-sale"})
        assert rejected.status_code == 409 and rejected.json()["error"]["code"] == error
        assert client.post(url, headers=headers, json={}).json()["status"] == "clarification_required"
    assert client.post(path + "/cancel", headers=headers).json()["status"] == "rejected"
    assert service.summary().recorded_inventory.value == 20 and len(service.events()) == 1


def test_security_and_disabled_provider(founder):
    client, headers, service = founder
    url, _ = source(founder)
    assert client.post(url, json={}).status_code == 403
    assert client.post(url, headers={**headers, "Origin": "https://invalid.example"}, json={}).status_code == 403
    response = client.post(url, headers=headers, json={"private-key": SALE})
    assert response.status_code == 422 and "private-key" not in response.text
    assert client.post(url, headers=headers, content=b" " * 1024 + b"{}").status_code == 422
    with patch.dict(app.dependency_overrides, {extraction_provider: lambda: None}):
        disabled = client.post(url, headers=headers, json={})
    assert disabled.status_code == 503 and disabled.json()["error"]["code"] == "extraction_unavailable"
    other = setup_owner(service.db)
    foreign = other.save_utterance(UtteranceCreate(original_text="private"))
    path = f"{BASE}/utterances/{foreign.id}/understand"
    assert client.post(path, headers=headers, json={}).status_code == 404
    draft, = other.submit_extraction(foreign.id, result(SALE), timezone_name="UTC")
    assert client.post(url, headers=headers, json={"pending_draft_id": str(draft.id)}).status_code == 404


def test_saree_sale_requires_stock_and_posts_once_across_business_reads(browser):
    client, box = browser
    identity, _ = login(client, box, phone())
    headers = {"X-CSRF-Token": identity["csrf_token"], "X-Timezone": "Asia/Kolkata"}

    def send(path, body, status=200):
        result = client.post(BASE + path, headers=headers, json=body)
        assert result.status_code == status
        return result.json()

    def read(path):
        result = client.get(BASE + path, headers=headers)
        assert result.status_code == 200
        return result.json()

    def extract_draft(text, **facts):
        source = send("/utterances", {"original_text": text, "language": "en-IN"}, 201)
        instance, _ = flat_provider_for_activity(text, date_reference="today", **facts)
        with app_provider(instance):
            batch = send(f"/utterances/{source['id']}/understand", {})
        draft, = batch["drafts"]
        assert draft["status"] == "pending"
        return draft

    business = send("/businesses", {"name": "Saree shop"}, 201)
    product = send("/products", {"name": "Sarees", "unit": "Pieces"}, 201)
    assert client.put(BASE + "/businesses/me/opening-cash", headers=headers,
                      json={"opening_cash": "0.00"}).status_code == 200
    sale = extract_draft("I sold 5 sarees for 2500 rupees in cash today.",
                         intent="sale", product_name="sarees", unit="sarees",
                         quantity="5", stated_total="2500", payment="cash")
    assert not sale["missing_fields"]
    assert sale["fields"]["product_id"] == product["id"]
    assert Decimal(sale["fields"]["quantity"]) == 5
    path = "/drafts/" + sale["id"]
    approval = {"fields": sale["fields"], "idempotency_key": "sale-before-stock"}
    assert send(path + "/confirm", approval, 409)["error"]["code"] == "insufficient_stock"
    assert read(path)["status"] == "pending"
    assert read("/events") == [] and read("/records")["total_events"] == 0

    opening = extract_draft("My opening stock today is 20 pieces of Sarees.",
                            intent="opening_inventory", product_name="Sarees", unit="pieces", quantity="20")
    send(f"/drafts/{opening['id']}/confirm",
         {"fields": opening["fields"], "idempotency_key": "opening"}, 201)
    before = read("/summary")
    assert Decimal(before["recorded_inventory"]["value"]) == 20
    assert Decimal(before["available_cash"]["value"]) == 0
    approval["idempotency_key"] = "reviewed-sale"
    event = send(path + "/confirm", approval, 201)
    assert send(path + "/confirm", approval, 201)["id"] == event["id"]
    assert read(path)["status"] == "confirmed"
    assert event["business_id"] == business["id"] and event["product_id"] == product["id"]
    assert event["event_type"] == "cash_sale" and event["amount"] == "2500.00"
    summary = read("/summary")
    assert summary["product_id"] == product["id"]
    assert Decimal(summary["recorded_inventory"]["value"]) == 15
    assert Decimal(summary["available_cash"]["value"]) == 2500
    report = read("/records?offset=0&limit=5")
    assert report["total_events"] == 2
    assert Decimal(report["confirmed_activity"]["cash_sales"]) == 2500
    for rows in (read("/events"), report["events"]):
        assert [row for row in rows if row["event_type"] == "cash_sale"] == [event]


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
    provider_instance, models = flat_provider_for_activity(
        source_text, intent="sale", product_name="Pickle", unit="jars", quantity="12",
        unit_price="130.00", payment="cash", date_reference="today",
    )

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
        fact = assert_persisted_review(service, saved.json(), body["drafts"][0], "sale", "Asia/Kolkata")
        assert fact["stated_total"] is None and fact["unit_price"] == "130.00"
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
    provider_instance, models = flat_provider_for_activity(
        source_text, intent="sale", product_name="Chicken Pickle", unit="jars",
        quantity="five", stated_total="five hundred", payment="unknown", date_reference="yesterday",
    )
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


def ask(founder, provider, *items, previous=None):
    client, headers, _ = founder
    provider.extract.return_value = result(*items)
    url, _ = source(founder)
    body = {"previous_queries": previous} if previous else {}
    response = client.post(url, headers=headers, json=body)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("phrase", [
    "Improve my business",
    "How do I improve my business?",
    "I want to improve my performance.",
])
def test_understand_browser_guidance_precedes_quick_stock(founder, provider, phrase):
    client, csrf, service = founder
    headers = {**csrf, "X-Timezone": "Asia/Kolkata"}
    provider.extract.side_effect = ProviderUnsupportedTurn("unsupported")
    before = service.events()

    def submit(text, previous=None):
        saved = client.post(BASE + "/utterances", headers=headers,
                            json={"original_text": text, "language": "en-IN"})
        assert saved.status_code == 201
        source_id = saved.json()["id"]
        payload = {"quick_stock": True}
        if previous:
            payload["previous_queries"] = previous
        response = client.post(f"{BASE}/utterances/{source_id}/understand", headers=headers, json=payload)
        assert response.status_code == 200, response.text
        assert response.headers["X-Sakhi-Understanding"] == "deterministic-guidance"
        body = response.json()
        assert body["utterance_id"] == source_id
        assert body["status"] == "operations_proposed"
        assert body["drafts"] == [] and body["stock_intent"] is None
        answer, = body["answers"]
        assert answer["state"] == "guidance" and answer["timezone"] == "Asia/Kolkata"
        assert body["query_context"][0]["intent"] == answer["metric"]
        return answer, body["query_context"]

    with patch.object(ConversationService, "_stock_turn", side_effect=AssertionError("unexpected stock routing")):
        goal, previous = submit(phrase)
        assert goal["metric"] == "guide_goal_query"
        assert goal["choices"] == ["sales", "cash", "costs", "stock", "credit", "performance"]
        sales, _ = submit("Increase my sales", previous)
        assert sales["metric"] == "guide_sales_query"
    provider.extract.assert_not_awaited()
    assert service.events() == before


def test_guidance_goal_followup_and_owner_scope(founder, provider, writers):
    client, headers, service = founder
    post(service, "production", quantity=8)
    post(service, "cash_sale", quantity=2, amount="125.75")
    with writers() as db:
        other = setup_owner(db)
        post(other, "production", quantity=4)
        post(other, "cash_sale", quantity=1, amount=900)
        foreign = other.save_utterance(UtteranceCreate(original_text="How can I improve sales?"))
        response = client.post(f"{BASE}/utterances/{foreign.id}/understand", headers=headers,
                               json={"quick_stock": True})
        assert response.status_code == 404
    before = service.events()

    def turn(text, previous=()):
        saved = client.post(BASE + "/utterances", headers=headers, json={"original_text": text, "language": "en-IN"})
        path = BASE + "/utterances/" + saved.json()["id"] + "/understand"
        response = client.post(path, headers=headers, json={"quick_stock": True, "previous_queries": previous})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["drafts"] == [] and body["stock_intent"] is None
        with writers() as db:
            assert db.scalar(select(EventDraft.id).filter_by(utterance_id=UUID(body["utterance_id"]))) is None
        return body["answers"][0], body["query_context"]

    goal, previous = turn("I want to improve my performance.")
    assert goal["choices"] == ["sales", "cash", "costs", "stock", "credit", "performance"]
    sales, previous = turn("Sales", previous)
    assert sales["metric"] == "guide_sales_query"
    week, previous = turn("What about last week?", previous)
    more, _ = turn("How do I improve that?", previous)
    assert more["metric"] == week["metric"] == sales["metric"]
    assert more["dates"] == week["dates"] and more["tips"] != week["tips"]
    provider.extract.assert_not_awaited()
    report = ask(founder, provider, dict(intent="guide_performance_query", date_reference="2026-12-23"))
    advice, = report["answers"]
    amounts = {f["key"]: f["value"] for f in advice["facts"]}
    assert amounts == {"sales": "125.75", "upfront": "125.75", "made": "8", "sold": "2"}
    assert {"unknownCash", "history", "profit"} <= set(advice["notes"])
    assert service.events() == before


def test_guidance_compares_confirmed_activity_by_day(founder, provider):
    from app.schemas.events import DraftConfirm
    from tests.test_ledger_postgres import drafts

    _, _, service = founder
    product = service.get_product()

    def record(day, kind, **fields):
        draft, = drafts(service)
        fields.update(event_type=kind, occurred_at=day)
        if "quantity" in fields:
            fields["product_id"] = product.id
        service.correct(draft.id, DraftUpdate(**fields))
        service.confirm(draft.id, DraftConfirm(idempotency_key=str(draft.id), fields=fields))

    for day, produced, sold, revenue, spent in [
        ("2026-12-20", 10, 2, "80.00", "25.00"),
        ("2026-12-21", 12, 3, "120.00", "20.50"),
    ]:
        record(day, "production", quantity=produced)
        record(day, "cash_sale", quantity=sold, amount=revenue)
        record(day, "expense", amount=spent)
    record("2026-12-21", "damage", quantity=1)
    before = service.events()
    answer, = ask(founder, provider, dict(intent="guide_performance_query",
                                          date_reference="2026-12-21"))["answers"]
    facts = {item["key"]: item for item in answer["facts"]}
    assert facts["sales"]["change"] == facts["upfront"]["change"] == "40.00"
    assert facts["sales"]["percent"] == "50.00"
    assert facts["made"]["change"] == "2" and facts["sold"]["change"] == "1"
    assert facts["spent"]["change"] == "-4.50" and facts["spent"]["percent"] == "-18.00"
    assert "profit" in answer["notes"] and "profit" not in facts
    waste, = ask(founder, provider, dict(intent="guide_waste_query", date_reference="2026-12-21"))["answers"]
    assert {f["key"]: f["value"] for f in waste["facts"]}["damaged"] == "1"
    assert service.events() == before


def test_guidance_planning_stock_and_mixed_review(founder, provider):
    from app.schemas.business import OpeningCashConfirm
    from app.services.reconciliation import ReconciliationService
    from tests.test_orders_postgres import profile
    from tests.test_reconciliation_postgres import count

    _, _, service = founder
    missing = ask(founder, provider, dict(intent="guide_plan_query"))["answers"][0]
    assert {"unknownCash", "costMissing", "capacityMissing"} <= set(missing["notes"])
    service.initialize_cash(OpeningCashConfirm(opening_cash=100))
    service.put_profile(profile(service, capacity=20))
    post(service, "production", quantity=8)
    review = ReconciliationService(service.db, service.owner_id)
    pending = review.observe(count(review, 6))
    uncertain = ask(founder, provider, dict(intent="guide_stock_query"))["answers"][0]
    assert "uncertain" in uncertain["notes"]
    post(service, "production", quantity=1)
    plan = ask(founder, provider, dict(intent="guide_plan_query"))["answers"][0]
    facts = {f["key"]: f["value"] for f in plan["facts"]}
    assert facts["recorded"] == "9" and facts["count"].endswith(" · 6")
    assert facts["materials"] == "1810.00" and facts["capacity"] == "20"
    assert {"stale", "short"} <= set(plan["notes"])
    assert review.get_review(pending.id).confirmation_status == "pending"
    mixed = ask(founder, provider, dict(intent="expense", stated_total=90, date_reference="today"),
                dict(intent="guide_cash_query", date_reference="today"))
    assert mixed["drafts"][0]["status"] == "pending"
    assert {f["key"]: f["value"] for f in mixed["answers"][0]["facts"]}["cash"] == "100.00"
    assert len(service.events()) == 2


def test_query_current_combined_isolated_and_read_only(founder, provider, writers):
    from app.schemas.business import OpeningCashConfirm

    client, headers, service = founder
    with writers() as db:
        other = setup_owner(db)
        post(other, "expense", amount=900)
        foreign = other.save_utterance(UtteranceCreate(original_text="Cash?"))
        path = f"{BASE}/utterances/{foreign.id}/understand"
        assert client.post(path, headers=headers, json={}).status_code == 404
    queries = [{"intent": key} for key in ("cash_query", "inventory_query", "receivables_query")]
    reply = ask(founder, provider, *queries)
    assert reply["drafts"] == [] and service.events() == []
    cash, stock, due = reply["answers"]
    assert cash["state"] == "unknown" and cash["value"] is None
    assert (stock["product_name"], stock["unit"], stock["value"]) == ("Pickle", "jar", "0")
    assert due["value"] == "0.00" and due["state"] == "confirmed"
    with writers() as db:
        assert db.scalar(select(EventDraft.id).filter_by(utterance_id=UUID(reply["utterance_id"]))) is None
    service.initialize_cash(OpeningCashConfirm(opening_cash=0))
    cash, = ask(founder, provider, queries[0])["answers"]
    assert cash["value"] == "0.00" and cash["state"] == "confirmed"
    assert ask(founder, provider, dict(intent="inventory_query", product_name="Cake"))[
        "answers"][0]["state"] == "clarify_product"


def test_query_period_followup_mixed_and_reversal(founder, provider):
    from app.schemas.events import ReversalCreate

    _, _, service = founder
    post(service, "production", quantity=5)
    post(service, "cash_sale", quantity=2, amount="70.25")
    expense = post(service, "expense", amount=12)
    service.reverse(expense.id, ReversalCreate(idempotency_key="reverse-expense",
                                             occurred_at="2026-12-24T12:00:00Z"))
    first = ask(founder, provider, *(dict(intent=i, date_reference="2026-12-23")
                                     for i in ("sales_query", "expenses_query", "production_query")))
    assert [a["value"] for a in first["answers"]] == ["70.25", "12.00", "5"]
    later = ask(founder, provider, dict(intent="period_query", date_reference="2026-12-24"),
                previous=first["query_context"])
    assert [a["value"] for a in later["answers"]] == ["0.00", "-12.00", "0"]
    assert [a["metric"] for a in first["answers"]] == [a["metric"] for a in later["answers"]]
    assert ask(founder, provider, dict(intent="sales_query", date_reference="kal"))[
        "answers"][0]["state"] == "clarify_period"
    before = service.events()
    mixed = ask(founder, provider, dict(intent="expense", stated_total=90, date_reference="today"),
                dict(intent="expenses_query", date_reference="all time"))
    draft, = mixed["drafts"]
    assert draft["status"] == "pending" and mixed["answers"][0]["value"] == "0.00"
    assert service.events() == before


def test_query_orders_and_advance_are_separate_from_revenue(founder, provider):
    from app.schemas.business import OpeningCashConfirm
    from tests.test_orders_postgres import acceptance, profile, receipt, terms

    _, _, service = founder
    service.initialize_cash(OpeningCashConfirm(opening_cash=5000))
    post(service, "production", quantity=50)
    service.put_profile(profile(service))
    order = service.check(terms(service))
    service.accept(order.order_id, acceptance())
    service.advance(order.order_id, receipt(200))
    reply = ask(founder, provider, {"intent": "orders_query"},
                dict(intent="advances_query", date_reference="all time"),
                dict(intent="sales_query", date_reference="all time"))
    values = {a["metric"]: a["value"] for a in reply["answers"]}
    assert values["accepted_orders"] == "1" and values["advances_query"] == "200.00"
    assert values["sales_query"] == "0.00"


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


@pytest.mark.parametrize("locale,text,intent,answer,delta,expected", [
    ("en-IN", "Sold 5 Pickle jars", "sale", "2500 rupees, cash",
     dict(stated_total="2500", payment="cash"), "cash_sale"),
    ("te-IN", "5 Pickle jars అమ్మాను", "sale", "2500 రూపాయలు అరువు",
     dict(stated_total="2500", payment="credit"), "credit_sale"),
    ("te-IN", "Expense ayyindi", "expense", "250 rupees", dict(stated_total="250"), "expense"),
    ("hi-IN", "Pickle jars बनाए", "production", "पाँच", dict(quantity="5"), "production"),
    ("hi-IN", "5 Pickle jars beche", "sale", "2500 rupees full payment mila",
     dict(stated_total="2500", payment="cash"), "cash_sale"),
    ("kn-IN", "5 Pickle jars ಮಾರಿದೆ", "sale", "2500 ರೂಪಾಯಿ ಸಾಲಕ್ಕೆ",
     dict(stated_total="2500", payment="credit"), "credit_sale"),
    ("kn-IN", "Expense maadide", "expense", "250 rupees", dict(stated_total="250"), "expense"),
])
def test_contextual_answers_same_draft(founder, locale, text, intent, answer, delta, expected):
    client, headers, service = founder
    assert client.put(BASE + "/businesses/me/opening-cash", headers=headers,
                      json={"opening_cash": "1000.00"}).status_code == 200
    post(service, "opening_stock", quantity=20)
    saved = client.post(BASE + "/utterances", headers=headers, json={"original_text": text, "language": locale})
    url = BASE + "/utterances/" + saved.json()["id"] + "/understand"

    def turn(message, body, **values):
        instance, models = flat_provider_for_activity(message, intent=intent, **values)
        with app_provider(instance):
            response = client.post(url, headers=headers, json=body)
        assert response.status_code == 200, response.text
        if body:
            assert "answer_intent" in models.calls[0]["contents"]
        draft, = response.json()["drafts"]
        return draft

    facts = {} if intent == "expense" else dict(product_name="Pickle", unit="jars")
    if intent == "sale":
        facts["quantity"] = "5"
    draft = turn(text, {}, **facts)
    body = dict(pending_draft_id=draft["id"], revision=0, answer=answer)
    updated = turn(answer, body, **delta)
    assert updated["id"] == draft["id"] and updated["missing_fields"] == ["occurred_at"]
    assert updated["fields"]["event_type"] == expected
    assert client.post(url, headers=headers, json=body).status_code == 409
    day = {"te-IN": "ఈరోజు", "en-IN": "today", "hi-IN": "आज", "kn-IN": "ಇಂದು"}[locale]
    reviewed = turn(day, dict(body, revision=1, answer=day), date_reference=day)
    assert reviewed["id"] == draft["id"] and not reviewed["missing_fields"]
    assert len(service.events()) == 1
    assert client.post(url, headers=headers, json={}).json()["drafts"] == [reviewed]
    path = BASE + "/drafts/" + draft["id"] + "/confirm"
    approval = dict(fields=reviewed["fields"], idempotency_key="explicit")
    event = client.post(path, headers=headers, json=approval)
    assert event.status_code == 201 and event.json()["event_type"] == expected
    assert client.post(path, headers=headers, json=approval).json()["id"] == event.json()["id"]
    assert len(service.events()) == 2


def test_answer_rejects_unsafe_turns_and_updates_quantity_only(founder, provider):
    client, headers, service = founder
    url, _ = source(founder)
    provider.extract.return_value = result(dict(intent="sale", product_name="Pickle", unit="jar", quantity=5))
    draft, = client.post(url, headers=headers, json={}).json()["drafts"]
    body = dict(pending_draft_id=draft["id"], revision=0, answer="Actually 6 Pickle jars")
    other, _ = source(founder)
    assert client.post(other, headers=headers, json=body).status_code == 422
    for unsafe in (result(SALE, SALE), result(dict(intent="expense", stated_total=6)),
                   result(dict(intent="sale", payment="cash", paid=6, stated_total=10)),
                   result(dict(intent="sale", quantity=6, unit="kg")),
                   result(dict(intent="sale", product_name="Other", quantity=6))):
        provider.extract.return_value = unsafe
        assert client.post(url, headers=headers, json=body).status_code == 422
    provider.extract.return_value = result(dict(intent="correction", quantity=6, product_name="Pickle", unit="jars"))
    changed, = client.post(url, headers=headers, json=body).json()["drafts"]
    assert changed["id"] == draft["id"] and Decimal(changed["fields"]["quantity"]) == 6
    assert changed["provenance"]["quantity"]["state"] == "estimated"
    assert len(changed["corrections"]) == 1 and service.events() == []


def test_late_quantity_completes_price_without_repeating_the_total(founder, provider):
    client, headers, _ = founder
    url, _ = source(founder)
    provider.extract.return_value = result({**SALE, "quantity": None})
    draft, = client.post(url, headers=headers, json={}).json()["drafts"]
    assert draft["fields"]["amount"] is None
    provider.extract.return_value = result(dict(intent="sale", quantity=5))
    body = dict(pending_draft_id=draft["id"], revision=0, answer="5")
    updated, = client.post(url, headers=headers, json=body).json()["drafts"]
    assert updated["fields"]["amount"] == "650.00" and not updated["missing_fields"]
    assert updated["provenance"]["amount"]["state"] == "estimated"


def test_product_clarification_keeps_count_and_blocks_posting_before_resolution(founder, provider):
    client, headers, service = founder
    post(service, "opening_stock", quantity=20)
    url, _ = source(founder)
    provider.extract.return_value = result(dict(intent="sale", unit="jars", quantity=5,
                                                stated_total=2500, payment="cash", date_reference="today"))
    draft, = client.post(url, headers=headers, json={}).json()["drafts"]
    assert draft["missing_fields"] == ["product_id"] and Decimal(draft["fields"]["quantity"]) == 5
    path = BASE + "/drafts/" + draft["id"] + "/confirm"
    approval = dict(fields=draft["fields"], idempotency_key="unresolved")
    assert client.post(path, headers=headers, json=approval).status_code in (409, 422)
    provider.extract.return_value = result(dict(intent="sale", product_name="Pickle"))
    body = dict(pending_draft_id=draft["id"], revision=0, answer="Pickle")
    edited, = client.post(url, headers=headers, json=body).json()["drafts"]
    assert edited["id"] == draft["id"] and edited["missing_fields"] == []
    assert Decimal(edited["fields"]["quantity"]) == 5 and len(service.events()) == 1
    assert edited["fields"]["product_id"] == str(service.get_product().id)

@pytest.mark.parametrize("initial,payment", [(0, "cash"), (2, "credit")])
def test_review_stock_and_sale_atomically(founder, initial, payment):
    client, headers, service = founder
    if initial:
        post(service, "opening_stock", quantity=initial)
    def turn(text, body, status=200, **values):
        instance, models = flat_provider_for_activity(text, **values)
        with app_provider(instance):
            response = client.post(url, headers=headers, json=body)
        assert response.status_code == status, response.text
        return response.json()

    text = f"I sold 5 Pickle jars for 2500 on {payment} today"
    saved = client.post(BASE + "/utterances", headers=headers, json={"original_text": text, "language": "en-IN"})
    url = BASE + "/utterances/" + saved.json()["id"] + "/understand"
    first = turn(text, {}, intent="sale", quantity="5", product_name="Pickle", unit="jars",
                 payment=payment, date_reference="today", stated_total="2500")
    draft, = first["drafts"]
    key = draft["id"]
    check = first["inventory"][key]
    assert int(check["recorded"]) == initial and check["review_id"] is None
    assert check["kind"] == ("stock_adjustment" if initial else "opening_stock")
    def reply(text, number, status=200, **extra):
        body = dict(pending_draft_id=key, revision=0, answer=text, stock=dict(version=check["version"]))
        return turn(text, body, status, intent="stock_observation", quantity=number, **extra)
    reply("I had 3 jars", "3", 422)
    reply("10 jars left after the sale", "10", 422, unit="jars")
    reply("10 more jars", "10", 422, unit="jars")
    reply("I had jars", "10", 422)
    reply("I had 10 kg", "10", 422, unit="kg")
    reply("I had 10 Cake jars", "10", 422, product_name="Cake", unit="jars")
    answer = reply("Yes, I had ten jars before the sale", "ten", unit="jars")
    assert answer["drafts"] == first["drafts"]
    review = answer["inventory"][key]
    assert review["increase"] == str(10-initial) and review["remaining"] == "5"
    assert service.summary().recorded_inventory.value == initial
    assert client.post(url, headers=headers, json={}).json()["inventory"] == answer["inventory"]
    path = BASE + "/drafts/" + key + "/confirm"
    approval = dict(fields=draft["fields"], idempotency_key="joint-approval")
    assert client.post(path, headers=headers, json=approval).status_code == 409
    assert client.post(path, headers=headers, json=dict(approval, stock_review_id=str(UUID(int=1)))).status_code == 409
    approval["stock_review_id"] = review["review_id"]
    event = client.post(path, headers=headers, json=approval)
    assert event.status_code == 201, event.text
    assert client.post(path, headers=headers, json=approval).json()["id"] == event.json()["id"]
    assert client.post(path, headers=headers, json=dict(approval, idempotency_key="other")).status_code == 409
    rows = service.events()
    assert len(rows) == 2 + bool(initial)
    assert len([e for e in rows if e.event_type == "opening_stock"]) == 1
    if initial:
        adjustment, = [e for e in rows if e.event_type == "stock_adjustment"]
        assert adjustment.quantity == 8 and adjustment.reconciliation_id
        assert client.get(BASE + "/drafts/" + str(adjustment.draft_id), headers=headers).status_code == 200
    summary = service.summary()
    assert summary.recorded_inventory.value == 5
    assert summary.net_cash_movement.value == (2500 if payment == "cash" else 0)
    assert summary.outstanding_receivables.value == (2500 if payment == "credit" else 0)
    report = client.get(BASE + "/records", headers=headers).json()
    assert report["total_events"] == len(rows) and Decimal(report["products"][0]["period_production"]) == 0


def test_stock_review_race_and_cancel_never_post_stock(founder, provider):
    client, headers, service = founder
    url, _ = source(founder)
    initial = client.post(url, headers=headers, json={}).json()
    draft, = initial["drafts"]
    path = BASE + "/drafts/" + draft["id"]
    provider.extract.return_value = result(dict(intent="stock_observation", quantity=20))
    body = dict(pending_draft_id=draft["id"], answer="I had 20 jars", revision=0, stock={"version": 0})
    reviewed = client.post(url, headers=headers, json=body).json()["inventory"][draft["id"]]
    assert client.post(url, headers=headers, json=body).status_code == 409
    post(service, "production", quantity=1)
    approval = dict(fields=draft["fields"], idempotency_key="stale", stock_review_id=reviewed["review_id"])
    assert client.post(path + "/confirm", headers=headers, json=approval).status_code == 409
    assert client.post(path + "/cancel", headers=headers).status_code == 200
    assert client.post(path + "/confirm", headers=headers, json=approval).status_code == 409
    assert len(service.events()) == 1 and service.summary().recorded_inventory.value == 1


@pytest.mark.parametrize("initial", [0, 2, 10])
def test_partial_sale_with_optional_joint_count(founder, provider, initial):
    from app.schemas.events import ReversalCreate
    from app.services.ledger import LedgerError

    client, headers, service = founder
    if initial:
        post(service, "opening_stock", quantity=initial)
    provider.extract.return_value = result(dict(JARS, intent="sale", quantity=5, date_reference="today",
                                                stated_total=650, payment="partial", paid=400))
    url, _ = source(founder)
    first = client.post(url, headers=headers, json={}).json()
    draft, = first["drafts"]
    key = draft["id"]
    assert first["original_sales"][key]["balance_due"] == "250.00"
    path = BASE + "/drafts/" + key + "/confirm"
    approval = dict(fields=draft["fields"], revision=0, idempotency_key="partial-review")
    if initial < 5:
        assert client.post(path, headers=headers, json=approval).status_code == 409
        provider.extract.return_value = result(dict(intent="stock_observation", quantity=10))
        body = dict(pending_draft_id=key, revision=0, answer="10 jars",
                    stock={"version": first["inventory"][key]["version"]})
        check = client.post(url, headers=headers, json=body).json()["inventory"][key]
        approval["stock_review_id"] = check["review_id"]
    else:
        assert not first["inventory"]
    assert service.summary().recorded_inventory.value == initial
    response = client.post(path, headers=headers, json=approval)
    assert response.status_code == 201, response.text
    assert client.post(path, headers=headers, json=approval).json() == response.json()
    events = service.events()
    sale, = [e for e in events if e.event_type == "credit_sale"]
    payment, = [e for e in events if e.event_type == "credit_repayment"]
    assert sale.amount == 650 and sale.received == payment.amount == 400
    assert payment.related_event_id == sale.id and payment.quantity is None
    assert payment.occurred_at == sale.occurred_at
    for event in (sale, payment):
        with pytest.raises(LedgerError) as error:
            service.reverse(event.id, ReversalCreate(idempotency_key="reverse-" + str(event.id)))
        assert error.value.code == "linked_payment"
    summary = service.summary()
    assert summary.recorded_inventory.value == 5
    assert summary.net_cash_movement.value == 400
    assert summary.outstanding_receivables.value == 250
    report = client.get(BASE + "/records", headers=headers).json()["confirmed_activity"]
    assert Decimal(report["credit_sales"]) == 650 and Decimal(report["repayments"]) == 400
    queries = [dict(intent=i, date_reference="all time") for i in (
        "sales_query", "cash_sales_query", "credit_sales_query", "partial_sales_query",
        "repayments_query", "collections_query")]
    reply = ask(founder, provider, *queries, {"intent": "receivables_query"}, {"intent": "inventory_query"})
    assert [a["value"] for a in reply["answers"]] == [
        "650.00", "0.00", "650.00", "650.00", "0.00", "400.00", "250.00", "5"]
    diary = client.get(BASE + "/records?view=diary").json()
    assert diary["total_events"] == len(events) - 1
    assert [e["id"] for e in diary["immediate_receipts"]] == [str(payment.id)]
    assert not any(e["event_type"] == "credit_repayment" for e in diary["events"])
    assert diary["sale_receipts"] == {
        "total_sales": "650.00", "received_at_sale": "400.00",
        "immediate_partial_payments": "400.00", "later_repayments": "0.00",
    }
    advice = ask(founder, provider, dict(intent="guide_cash_query", date_reference="all time"))["answers"][0]
    facts = {f["key"]: f["value"] for f in advice["facts"]}
    assert facts == {"upfront": "400.00", "later": "0.00", "net": "400.00", "due": "250.00"}
    today = ask(founder, provider, dict(intent="repayments_query", date_reference="today"))
    assert today["answers"][0]["value"] == "0.00"


def test_diary_pairs_before_paging_and_preserves_later_collections(founder, provider):
    from app.schemas.events import DraftConfirm, ReversalCreate
    from tests.test_ledger_postgres import drafts

    client, headers, service = founder
    opening, = drafts(service)
    fields = dict(event_type="opening_stock", product_id=service.get_product().id,
                  quantity=20, occurred_at="2026-12-21")
    service.correct(opening.id, DraftUpdate(**fields))
    service.confirm(opening.id, DraftConfirm(idempotency_key="diary-opening", fields=fields))
    day = "2026-12-22"

    def sale(key):
        proposal = dict(JARS, intent="sale", quantity=5, stated_total=2500, payment="partial",
                        paid=1500, date_reference=day)
        draft, = ask(founder, provider, proposal)["drafts"]
        response = client.post(BASE + "/drafts/" + draft["id"] + "/confirm", headers=headers,
                               json=dict(fields=draft["fields"], revision=0, idempotency_key=key))
        assert response.status_code == 201, response.text
        return UUID(response.json()["id"])

    def diary(**params):
        response = client.get(BASE + "/records", params={"view": "diary", **params})
        assert response.status_code == 200, response.text
        return response.json()

    first = sale("diary-sale-one")
    later = post(service, "credit_repayment", amount=400, related_event_id=first)
    original = diary(start_date=day, end_date=day)
    assert original["total_events"] == 1
    event, = original["events"]
    assert Decimal(event["amount"]) - Decimal(event["received"]) == 1000
    assert original["current"]["outstanding_receivables"]["value"] == "600.00"
    assert original["confirmed_activity"]["net_cash_movement"] == "1500.00"
    assert original["sale_receipts"]["later_repayments"] == "0.00"
    reply = ask(founder, provider, *[dict(intent=intent, date_reference="all time") for intent in (
        "sales_query", "received_at_sale_query", "partial_receipts_query", "repayments_query",
        "collections_query", "net_cash_query")])
    assert [a["value"] for a in reply["answers"]] == [
        "2500.00", "1500.00", "1500.00", "400.00", "1900.00", "1900.00"]

    second = sale("diary-sale-two")
    unrelated = post(service, "credit_repayment", amount=1500)
    raw = client.get(BASE + "/records").json()
    assert raw["total_events"] == 7
    assert raw["confirmed_activity"]["repayments"] == "4900.00"
    offset = next(i for i, e in enumerate(raw["events"]) if e["id"] == raw["immediate_receipts"][0]["id"])
    isolated = client.get(BASE + "/records", params={"offset": offset, "limit": 1}).json()
    assert isolated["events"] == isolated["immediate_receipts"] == [raw["events"][offset]]
    pages = [diary(limit=1, offset=i) for i in range(5)]
    assert all(p["total_events"] == 5 and len(p["events"]) == 1 for p in pages)
    pairs = {p["events"][0]["id"]: p["immediate_receipts"][0] for p in pages if p["immediate_receipts"]}
    assert set(pairs) == {str(first), str(second)}
    assert len({r["id"] for r in pairs.values()}) == 2
    assert all(r["related_event_id"] == key and r["amount"] == "1500.00" for key, r in pairs.items())
    following = diary(start_date="2026-12-23")
    assert {e["id"] for e in following["events"] if e["event_type"] == "credit_repayment"} == {
        str(later.id), str(unrelated.id)}
    assert following["sale_receipts"]["later_repayments"] == "1900.00"
    assert following["sale_receipts"]["received_at_sale"] == "0.00"
    assert service.summary().recorded_inventory.value == 10
    # At this instant it is still the sale date in UTC, but the next day in Kolkata.
    class DashboardClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat("2026-12-22T19:00:00+00:00").astimezone(tz)

    with patch("app.services.reconciliation.datetime", DashboardClock):
        for zone, today, sold in (("UTC", day, 10), ("Asia/Kolkata", "2026-12-23", 0)):
            response = client.get(BASE + "/records/stock", headers={"X-Timezone": zone})
            assert response.status_code == 200, response.text
            stock = response.json()
            assert stock["timezone"] == zone and stock["today"] == today
            assert Decimal(stock["sold"]) == sold
            assert Decimal(stock["recorded"]["value"]) == 10
            history = stock["history"]
            assert stock["total"] == len(history) == 3  # Opening stock and two sales.
            sales = [row for row in history if row["kind"] == "credit_sale"]
            assert {row["id"] for row in sales} == {str(first), str(second)}
            assert all(row["partial"] and Decimal(row["change"]) == -5 for row in sales)
            assert sum(Decimal(row["change"]) for row in sales) == -10
            assert {row["id"] for row in history}.isdisjoint(r["id"] for r in pairs.values())
    service.reverse(unrelated.id, ReversalCreate(idempotency_key="reverse-diary-repayment"))
    corrected = diary()
    assert corrected["sale_receipts"]["later_repayments"] == "400.00"
    assert corrected["confirmed_activity"]["net_cash_movement"] == "3400.00"
    assert corrected["current"]["outstanding_receivables"]["value"] == "1600.00"


def test_partial_answer_correction_and_stale_approval(founder, provider):
    client, headers, service = founder
    post(service, "production", quantity=10)
    provider.extract.return_value = result(dict(JARS, intent="sale", quantity=5, stated_total=650))
    url, _ = source(founder)
    draft, = client.post(url, headers=headers, json={}).json()["drafts"]
    path = BASE + "/drafts/" + draft["id"]
    waiting = client.patch(path, headers=headers, json={"received": None}).json()
    assert waiting["missing_fields"] == ["received"]
    assert client.post(path + "/confirm", headers=headers, json=dict(
        fields=waiting["fields"], idempotency_key="incomplete")).status_code == 409
    for invalid in ("-1", "650.01"):
        assert client.patch(path, headers=headers, json={"received": invalid}).status_code == 422
    answer = dict(pending_draft_id=draft["id"], revision=1, answer="Paid 400 and owes 250")
    provider.extract.return_value = result(dict(intent="sale", paid=400, outstanding=250))
    edited, = client.post(url, headers=headers, json=answer).json()["drafts"]
    assert edited["fields"]["received"] == "400.00"
    for name in ("quantity", "product_id", "amount", "occurred_at"):
        assert edited["fields"][name] == draft["fields"][name]
    corrected = client.patch(path, headers=headers, json={"received": "410.25"}).json()
    assert corrected["fields"]["received"] == "410.25"
    stale = dict(fields=corrected["fields"], revision=2, idempotency_key="old-review")
    assert client.post(path + "/confirm", headers=headers, json=stale).status_code == 409
    assert client.post(path + "/cancel", headers=headers).status_code == 200
    assert len(service.events()) == 1 and service.summary().net_cash_movement.value == 0


@pytest.mark.parametrize("fail_at", ["credit_sale", "credit_repayment"])
def test_partial_failure_rolls_back_stock_sale_and_payment(founder, provider, fail_at):
    from app.services.transactions import LedgerService
    from app.services.ledger import LedgerError

    client, headers, service = founder
    provider.extract.return_value = result(dict(JARS, intent="sale", quantity=5, paid=400, stated_total=650))
    url, _ = source(founder)
    draft, = client.post(url, headers=headers, json={}).json()["drafts"]
    provider.extract.return_value = result(dict(intent="stock_observation", quantity=10))
    body = dict(pending_draft_id=draft["id"], revision=0, answer="10 jars", stock={"version": 0})
    review = client.post(url, headers=headers, json=body).json()["inventory"][draft["id"]]
    approval = dict(fields=draft["fields"], revision=0, stock_review_id=review["review_id"],
                    idempotency_key="atomic-partial")
    path = BASE + "/drafts/" + draft["id"] + "/confirm"
    original = LedgerService._post

    def fail(self, row, key, fields, **kwargs):
        if fields.event_type == fail_at:
            raise LedgerError(409, "forced_failure", "Synthetic failure")
        return original(self, row, key, fields, **kwargs)

    with patch.object(LedgerService, "_post", fail):
        response = client.post(path, headers=headers, json=approval)
        assert response.status_code == 409 and "forced_failure" in response.text
    assert not service.events()
    assert client.post(path, headers=headers, json=approval).status_code == 201
    assert len(service.events()) == 3



def test_failed_second_post_rolls_back_adjustment_and_can_retry(founder, provider):
    from app.services.ledger import LedgerError
    from app.services.transactions import LedgerService
    from app.models import Reconciliation, StockObservation

    client, headers, service = founder
    post(service, "production", quantity=1)
    url, _ = source(founder)
    first = client.post(url, headers=headers, json={}).json()
    draft, = first["drafts"]
    provider.extract.return_value = result(dict(intent="stock_observation", quantity=20))
    body = dict(pending_draft_id=draft["id"], answer="I had 20 jars", revision=0, stock={"version": 1})
    reviewed = client.post(url, headers=headers, json=body).json()["inventory"][draft["id"]]
    path = BASE + "/drafts/" + draft["id"] + "/confirm"
    approval = dict(fields=draft["fields"], idempotency_key="atomic", stock_review_id=reviewed["review_id"])
    original = LedgerService._post
    attempts = []

    def fail_sale(self, row, key, fields, **kwargs):
        attempts.append(fields.event_type)
        if fields.event_type == "cash_sale":
            raise LedgerError(409, "forced_failure", "Synthetic failure")
        return original(self, row, key, fields, **kwargs)

    with patch.object(LedgerService, "_post", fail_sale):
        assert client.post(path, headers=headers, json=approval).status_code == 409
    assert attempts == ["stock_adjustment", "cash_sale"]
    assert service.summary().recorded_inventory.value == 1 and len(service.events()) == 1
    with service.db.begin():
        for model in (Reconciliation, StockObservation):
            assert not service.db.scalar(select(model.id).filter_by(business_id=UUID(draft["business_id"])))
    assert client.post(path, headers=headers, json=approval).status_code == 201
    assert service.summary().recorded_inventory.value == 8 and len(service.events()) == 3


def test_opening_once_then_production_and_sufficient_sale(founder, provider):
    client, headers, service = founder

    def propose(intent, quantity):
        url, _ = source(founder)
        provider.extract.return_value = result(dict(JARS, intent=intent, quantity=quantity))
        draft, = client.post(url, headers=headers, json={}).json()["drafts"]
        return draft

    def confirm(draft):
        path = BASE + "/drafts/" + draft["id"] + "/confirm"
        return client.post(path, headers=headers, json={
            "fields": draft["fields"], "idempotency_key": draft["id"],
        })

    opening = propose("opening_inventory", 10)
    duplicate = propose("opening_inventory", 10)
    assert not service.events()
    assert opening["fields"]["event_type"] == "opening_stock"
    assert confirm(opening).status_code == 201
    assert confirm(opening).status_code == 201
    assert confirm(duplicate).status_code == 409
    production = propose("production", 3)
    assert service.summary().recorded_inventory.value == 10
    assert confirm(production).status_code == 201
    provider.extract.return_value = result(SALE)
    url, _ = source(founder)
    sale = client.post(url, headers=headers, json={}).json()
    assert not sale["inventory"]
    assert confirm(sale["drafts"][0]).status_code == 201
    assert service.summary().recorded_inventory.value == 1
    assert sorted(e.event_type for e in service.events()) == ["cash_sale", "opening_stock", "production"]


@pytest.mark.parametrize("intent", ["production", "sale"])
def test_correct_unit_retains_details(founder, provider, intent):
    client, headers, service = founder
    url, _ = source(founder)
    money = dict(stated_total=650, payment="cash") if intent == "sale" else {}
    provider.extract.return_value = result(dict(JARS, intent=intent, unit="kg", quantity=5, **money))
    initial = client.post(url, headers=headers, json={}).json()
    draft, = initial["drafts"]
    assert draft["fields"]["quantity"] is draft["fields"]["product_id"] is None
    assert initial["clarifications"][0]["suggested_unit"] == "jar"
    provider.extract.return_value = result(dict(intent=intent, unit="jars", quantity=2))
    answer = dict(pending_draft_id=draft["id"], revision=0, answer="2 jars")
    updated, = client.post(url, headers=headers, json=answer).json()["drafts"]
    assert updated["id"] == draft["id"]
    assert Decimal(updated["fields"]["quantity"]) == 2
    assert updated["fields"]["product_id"] == str(service.get_product().id)
    for key in ("occurred_at", "amount", "event_type"):
        assert updated["fields"][key] == draft["fields"][key]
    assert not service.events()


def test_later_production_blocks_historical_joint_confirmation(founder, provider):
    client, headers, service = founder
    provider.extract.return_value = result(dict(JARS, date_reference="today", intent="production", quantity=1))
    url, _ = source(founder)
    production, = client.post(url, headers=headers, json={}).json()["drafts"]
    path = BASE + "/drafts/" + production["id"] + "/confirm"
    assert client.post(path, headers=headers, json=dict(
        fields=production["fields"], idempotency_key="later-production")).status_code == 201
    provider.extract.return_value = result(SALE)
    url, _ = source(founder)
    draft, = client.post(url, headers=headers, json={}).json()["drafts"]
    provider.extract.return_value = result(dict(intent="stock_observation", quantity=20))
    body = dict(pending_draft_id=draft["id"], answer="20 jars", revision=0, stock={"version": 1})
    proposal = client.post(url, headers=headers, json=body).json()["inventory"][draft["id"]]
    path = BASE + "/drafts/" + draft["id"] + "/confirm"
    response = client.post(path, headers=headers, json=dict(
        fields=draft["fields"], stock_review_id=proposal["review_id"], idempotency_key="historical"))
    assert response.status_code == 409 and "historical_stock" in response.text
    assert len(service.events()) == 1 and service.summary().recorded_inventory.value == 1
