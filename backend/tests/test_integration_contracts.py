from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.events import ExtractionResult
from app.schemas.operations import ReconciliationCreate, ReconciliationExplanations


def mock_extraction(utterance_id, *items):
    """Local fixture data, never a call into the GenAI project."""
    return ExtractionResult.model_validate({
        "utterance_id": utterance_id,
        "drafts": [
            {
                "fields": fields,
                "provenance": {
                    name: {"state": "estimated", "confidence": 0.8}
                    if value is not None else {"state": "unknown"}
                    for name, value in fields.items()
                },
            }
            for fields in items
        ],
    })


def test_empty_and_multiple_extractions():
    source = uuid4()
    assert mock_extraction(source).drafts == []
    result = mock_extraction(source, {"event_type": "gift"}, {"amount": None})
    assert result.drafts[0].provenance["event_type"].state == "estimated"
    assert result.drafts[1].provenance["amount"].state == "unknown"
    with pytest.raises(ValidationError):
        mock_extraction(source, *([{}] * 51))


@pytest.mark.parametrize("invalid", [
    {"fields": {"event_type": "customer_return"}, "provenance": {}},
    {"fields": {"quantity": "2"}, "provenance": {"quantity": {"state": "confirmed"}}},
    {"fields": {"quantity": "2"}, "provenance": {}},
    {"fields": {}, "provenance": {}, "status": "confirmed"},
    {"fields": {"amount": "1.001"}, "provenance": {"amount": {"state": "estimated"}}},
    {"fields": {}, "provenance": {}, "product_name": "   "},
])
def test_untrusted_output(invalid):
    with pytest.raises(ValidationError):
        ExtractionResult(utterance_id=uuid4(), drafts=[invalid])


def test_explanations_only_accept_draft_ids():
    assert ReconciliationExplanations(draft_ids=[]).draft_ids == []
    with pytest.raises(ValidationError):
        ReconciliationExplanations(draft_ids=[], business_id=uuid4())
    with pytest.raises(ValidationError):
        ReconciliationCreate(observation={"product_id": uuid4(), "quantity": 0,
                                          "observed_at": "2025-01-01T00:00:00Z"},
                             idempotency_key=" ")
