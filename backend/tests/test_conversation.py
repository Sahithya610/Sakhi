import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.requests import Request

from app.api.conversation import extraction_provider, router as conversation_router
from app.core.config import Settings as BackendSettings
from app.schemas.extraction import ActivityBatch
from app.services import conversation
from app.services.conversation import (
    ExtractionContext, ProductInfo, ProviderRateLimited, Snapshot, UnderstandRequest, extract, review,
)
from app.services.ledger import LedgerError
from sakhi_genai.genai.activity_provider import ProviderUnsupportedTurn
from tests.test_extraction import SALE, STAMP, batch

CONTEXT = ExtractionContext("Query", "te-IN", STAMP, "UTC", (), None)


@pytest.mark.parametrize("locale,unit,today,ambiguous,ask,payment", [
    ("hi-IN", "जार", "Aaj", "kal", "दर्ज", "उधार"),
    ("kn-IN", "ಜಾರ್", "ಇವತ್ತು", "ನಾಳೆ", "ದಾಖಲಿಸಲೇ", "ಸಾಲ"),
])
def test_localized_adapter_review(locale, unit, today, ambiguous, ask, payment):
    from decimal import Decimal
    from app.schemas.events import DraftResponse
    from app.services.drafts import missing
    from app.services.extraction import prepare_batch
    from tests.test_extraction import PRODUCT, SOURCE

    context = ExtractionContext("pickle", locale, STAMP, "UTC", (ProductInfo("Pickle", "jar"),), None)
    snapshot = Snapshot(uuid4(), SOURCE.id, (PRODUCT.id,), None, 0, context)

    def render(reference, settlement):
        row = dict(SALE, unit=unit, quantity="2", unit_price="1234567.89", payment=settlement,
                   date_reference=reference, evidence=f"{reference} 2 {unit} Pickle")
        activities = ActivityBatch.model_validate({"language": locale, "activities": [row]})
        result, origins = prepare_batch(activities, SOURCE, [PRODUCT], "UTC")
        fields = result.drafts[0].fields
        assert fields.quantity == 2
        assert fields.amount == Decimal("2469135.78")
        assert origins[0]["activity"]["evidence"] == row["evidence"]
        draft = DraftResponse(id=uuid4(), created_at=STAMP, business_id=snapshot.business_id,
                              utterance_id=SOURCE.id, status="pending", fields=fields,
                              provenance={}, corrections=[], missing_fields=missing(fields) + result.drafts[0].missing_fields)
        return review(snapshot, [draft], activities, "UTC")

    ready = render(today, "credit")
    text = ready.read_backs[ready.drafts[0].id]
    assert all(word in text for word in (ask, payment, "Pickle", "2469135.78", "2026-01-01"))
    unclear = render(ambiguous, "unknown")
    assert unclear.status == "clarification_required" and not unclear.read_backs
    assert len(unclear.clarifications[0].questions) == 2
    assert any(payment in question for question in unclear.clarifications[0].questions)
    partial = render(today, "partial")
    assert partial.clarifications[0].action == "edit" and not partial.read_backs
    assert "received" in partial.drafts[0].missing_fields


@pytest.mark.parametrize("extra", ["owner_id", "activities", "language", "timezone", "original_text"])
def test_untrusted_context_rejected(extra):
    with pytest.raises(ValidationError):
        UnderstandRequest.model_validate({extra: "private"})


@pytest.mark.parametrize("failure,status", [
    (TimeoutError("private"), 504), (ProviderRateLimited("private"), 429),
    (RuntimeError("private"), 503),
])
def test_safe_provider_errors(failure, status):
    provider = AsyncMock()
    provider.extract.side_effect = failure
    with pytest.raises(LedgerError) as error:
        asyncio.run(extract(provider, CONTEXT))
    assert error.value.status == status and "private" not in str(error.value)


def test_unsupported_turn_maps_to_safe_existing_error_envelope():
    provider = AsyncMock()
    provider.extract.side_effect = ProviderUnsupportedTurn("private model details")
    with pytest.raises(LedgerError) as error:
        asyncio.run(extract(provider, CONTEXT))
    assert error.value.status == 422
    assert error.value.code == "unsupported_utterance"
    assert "private model details" not in str(error.value)


def test_provider_cancellation_propagates_without_generic_mapping():
    provider = AsyncMock()
    provider.extract.side_effect = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(extract(provider, CONTEXT))


def test_correction_with_container_description_requires_registered_product_clarification():
    source = "Correction: 12 glass bottles, not 10 jars."
    activity = {
        "intent": "correction", "product_name": "glass bottles", "unit": "bottles",
        "quantity": 12, "reference": source, "evidence": source,
    }
    extracted = ActivityBatch.model_validate(batch(activity))
    snapshot = Snapshot(
        uuid4(), uuid4(), (uuid4(),), uuid4(), 0,
        ExtractionContext(source, "en-IN", STAMP, "UTC", (ProductInfo("Pickle", "jar"),), None),
    )

    result = review(snapshot, [], extracted, "UTC")

    assert result.status == "clarification_required"
    assert result.drafts == []
    assert result.proposals[0].product_name == "glass bottles"
    assert result.proposals[0].unit == "bottles"
    assert result.proposals[0].unresolved
    assert extracted.activities[0].unresolved == []


def test_correction_with_exact_registered_name_and_explicit_unit_stays_non_executing():
    source = "Correction: 12 Pickle jars, not 10."
    extracted = ActivityBatch.model_validate(batch({
        "intent": "correction", "product_name": "  pickle  ", "unit": "jars",
        "quantity": 12, "reference": source, "evidence": source,
    }))
    snapshot = Snapshot(
        uuid4(), uuid4(), (uuid4(),), uuid4(), 0,
        ExtractionContext(source, "en-IN", STAMP, "UTC", (ProductInfo("Pickle", "jar"),), None),
    )

    result = review(snapshot, [], extracted, "UTC")

    assert result.status == "operations_proposed"
    assert result.drafts == []
    assert result.proposals[0].intent == "correction"


def test_deadline(monkeypatch):
    monkeypatch.setattr(conversation, "TIMEOUT_SECONDS", 0.01)

    async def wait(context):
        await asyncio.sleep(10)

    provider = AsyncMock()
    provider.extract.side_effect = wait
    with pytest.raises(LedgerError) as error:
        asyncio.run(extract(provider, CONTEXT))
    assert error.value.code == "extraction_timeout"


@pytest.mark.parametrize("value", [
    {"prompt": "private"},
    ActivityBatch.model_construct(language="en-IN", activities=[]),
    ActivityBatch.model_validate(batch({**SALE, "evidence": "bad\x00data"})),
    ActivityBatch.model_validate(batch(*[{**SALE, "unresolved": ["x" * 1000] * 12}] * 6)),
])
def test_invalid_or_oversized_result(value):
    provider = AsyncMock()
    provider.extract.return_value = value
    with pytest.raises(LedgerError) as error:
        asyncio.run(extract(provider, CONTEXT))
    assert error.value.code == "invalid_extraction"


def test_first_response_and_saved_batch_use_same_decimal_scale():
    provider = AsyncMock()
    provider.extract.return_value = ActivityBatch.model_validate(batch(SALE))
    value = asyncio.run(extract(provider, CONTEXT))
    saved = ActivityBatch.model_validate(value.model_dump(mode="json", exclude_unset=True))
    first = conversation.original_sale(value.activities[0])
    replay = conversation.original_sale(saved.activities[0])
    assert first.model_dump(mode="json") == replay.model_dump(mode="json")


def test_actions_are_typed_and_non_executing():
    intents = ["cash_query", "inventory_query", "balance_query", "stock_observation",
               "order_check", "order_reassessment", "order_acceptance", "advance",
               "records", "correction", "draft_cancellation", "reversal"]
    result = ActivityBatch.model_validate(batch(*[dict(intent=i) for i in intents]))
    snapshot = Snapshot(uuid4(), uuid4(), (), None, 0, CONTEXT)
    response = review(snapshot, [], result, "UTC")
    assert response.status == "operations_proposed" and response.drafts == []
    assert [action.intent for action in response.proposals] == intents
    result.activities[0].unresolved.append("Which period?")
    assert review(snapshot, [], result, "UTC").status == "clarification_required"


def test_provider_dependency_reuses_initialized_app_scoped_instance():
    app = FastAPI()
    provider = AsyncMock()
    app.state.genai_provider = provider
    app.state.genai_initialized = True
    first = request_for_app(app)
    second = request_for_app(app)
    assert extraction_provider(first) is provider
    assert extraction_provider(second) is provider


def test_provider_dependency_returns_none_when_runtime_is_disabled():
    app = FastAPI()
    app.state.genai_provider = AsyncMock()
    app.state.genai_initialized = False
    assert extraction_provider(request_for_app(app)) is None


def test_conversation_provider_dependency_override_still_takes_precedence():
    app = FastAPI()
    app.state.genai_provider = object()
    app.state.genai_initialized = True
    replacement = object()
    app.dependency_overrides[extraction_provider] = lambda: replacement

    @app.get("/provider-is-override")
    def selected(provider=Depends(extraction_provider)):
        return {"selected": provider is replacement}

    with TestClient(app) as client:
        assert client.get("/provider-is-override").json() == {"selected": True}


def test_unauthenticated_request_does_not_invoke_app_scoped_provider():
    app = FastAPI()
    app.state.settings = BackendSettings()
    provider = AsyncMock()
    app.state.genai_provider = provider
    app.state.genai_initialized = True
    app.include_router(conversation_router, prefix="/api/v1")
    path = f"/api/v1/utterances/{uuid4()}/understand"
    with TestClient(app) as client:
        response = client.post(path, json={})
    assert response.status_code == 401
    provider.extract.assert_not_awaited()


def request_for_app(app):
    return Request({"type": "http", "app": app, "headers": []})


@pytest.mark.parametrize("locale,text,word,item", [
    ("en-IN", "Yes, I had ten sarees", "ten", "sarees"),
    ("te-IN", "నా దగ్గర పది చీరలు ఉన్నాయి", "పది", "చీరలు"),
    ("te-IN", "padi sarees unde", "padi", "sarees"),
    ("hi-IN", "मेरे पास दस साड़ियाँ थीं", "दस", "साड़ियाँ"),
    ("hi-IN", "mere paas das sarees thi", "das", "sarees"),
    ("kn-IN", "ಹತ್ತು ಸೀರೆಗಳು ಇದ್ದವು", "ಹತ್ತು", "ಸೀರೆಗಳು"),
    ("kn-IN", "hattu sarees idvu", "hattu", "sarees"),
])
def test_stock_counts_multilingual(locale, text, word, item):
    from dataclasses import replace
    from decimal import Decimal
    from types import SimpleNamespace
    from app.services.conversation import PendingInfo, count_answer
    from app.services.sale_stock import StockReview
    from tests.test_conversation_postgres import flat_provider_for_activity

    product = SimpleNamespace(name="Saree", unit="pieces", is_active=True, id=uuid4())
    pending = PendingInfo("cash_sale", Decimal(5), Decimal(2500), STAMP.date(), product.name,
                          "stock_observation", ("quantity",), product.unit)
    context = replace(CONTEXT, preferred_language=locale, original_text=text,
                      products=(ProductInfo(product.name, product.unit),), pending=pending)
    provider, models = flat_provider_for_activity(text, intent="stock_observation", product_name=item,
                                                quantity=word)
    extracted = asyncio.run(extract(provider, context))
    assert "stock_observation" in models.calls[0]["contents"]
    check = StockReview(version=1, recorded=2, kind="stock_adjustment", product="Saree", unit="pieces")
    assert count_answer(extracted, context, product, check) == 10
    assert pending.quantity == 5 and pending.amount == 2500


@pytest.mark.parametrize("language,reply", [
    ("en-IN", "10 more jars"), ("en-IN", "10 left"),
    ("te-IN", "10 జార్లు మిగిలాయి"), ("hi-IN", "10 जार बचे हैं"),
    ("kn-IN", "10 jars ಉಳಿದಿವೆ"), ("hi-IN", "sale ke baad 10 jars"),
])
def test_remaining_or_additional_stock_is_not_a_pre_sale_count(language, reply):
    from decimal import Decimal
    from sakhi_genai.genai.activity_provider import stated_count

    assert not stated_count(reply, Decimal(10), language)
