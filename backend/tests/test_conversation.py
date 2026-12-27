import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.extraction import ActivityBatch
from app.services import conversation
from app.services.conversation import (
    ExtractionContext, ProviderRateLimited, Snapshot, UnderstandRequest, extract, review,
)
from app.services.ledger import LedgerError
from tests.test_extraction import SALE, STAMP, batch

CONTEXT = ExtractionContext("Query", "te-IN", STAMP, "UTC", (), None)


@pytest.mark.parametrize("extra", ["owner_id", "activities", "language", "timezone", "original_text"])
def test_only_pending_reference_is_accepted(extra):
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
