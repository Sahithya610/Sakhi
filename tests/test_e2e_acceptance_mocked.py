"""Mocked bridge from the flat provider into the real backend extraction adapter.

These tests intentionally stop before LedgerService.submit_extraction: they
verify preparation and safe mapping without claiming authenticated DB E2E.
"""

import asyncio
import ast
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest

BACKEND_ROOT = str(Path(__file__).resolve().parents[1] / "backend")
if BACKEND_ROOT not in sys.path:
    sys.path.insert(0, BACKEND_ROOT)

from app.schemas.extraction import ActivityBatch
from app.services.conversation import ExtractionContext, ProductInfo, extract
from app.services.extraction import prepare_batch
from sakhi_genai.genai.activity_provider import FlatActivityExtractionProvider
from sakhi_genai.genai.config import Settings
from sakhi_genai.genai.llm_client import LLMClient


class MockModels:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = 0

    async def generate_content(self, **kwargs):
        self.calls += 1
        if self.error:
            raise self.error
        return SimpleNamespace(text=json.dumps(self.response, ensure_ascii=False))


def flat_activity(intent, evidence, **values):
    fields = {
        "intent": intent, "product_name": None, "unit": None,
        "quantity": None, "unit_price": None, "stated_total": None,
        "payment": None, "paid": None, "outstanding": None,
        "date_reference": "today", "apparently_current": None,
        "reference": None, "unresolved": None, "evidence": evidence,
    }
    fields.update(values)
    return fields


def make_provider(response=None, error=None):
    models = MockModels(response=response, error=error)
    sdk = SimpleNamespace(models=models)
    llm = LLMClient(Settings("mock-key"), client=SimpleNamespace(aio=sdk))
    provider = FlatActivityExtractionProvider(llm, async_client=sdk, max_retries=0)
    return provider, models


def context(source, language="en-IN"):
    return ExtractionContext(
        original_text=source,
        preferred_language=language,
        reference_time=datetime.fromisoformat("2026-12-27T10:00:00+05:30"),
        timezone="Asia/Kolkata",
        products=(ProductInfo("Pickle", "jar"),),
        pending=None,
    )


def response(activities, language="en-IN", disposition="activity_batch"):
    return {"disposition": disposition, "language": language, "activities": activities}


def run(coro):
    return asyncio.run(coro)


def prepare(batch, source):
    product_id = uuid4()
    utterance = SimpleNamespace(
        id=uuid4(), created_at=datetime.fromisoformat("2026-12-27T10:00:00+05:30")
    )
    products = [SimpleNamespace(id=product_id, name="Pickle", unit="jar", is_active=True)]
    result, origins = prepare_batch(batch, utterance, products, "Asia/Kolkata")
    return result, origins, product_id


def test_cash_sale_uses_real_backend_activity_batch_and_decimal_adapter():
    source = "I sold 2 Pickle jars at 100 rupees each in cash today."
    output = response([flat_activity(
        "sale", source, product_name="Pickle", unit="jar", quantity="2",
        unit_price="100", payment="cash",
    )])
    provider, models = make_provider(output)

    batch = run(extract(provider, context(source)))
    assert isinstance(batch, ActivityBatch)
    prepared, origins, product_id = prepare(batch, source)
    draft = prepared.drafts[0]
    assert draft.fields.event_type == "cash_sale"
    assert draft.fields.amount == Decimal("200.00")
    assert draft.fields.product_id == product_id
    assert origins[0]["activity"]["unit_price"] == "100.00"
    assert models.calls == 1
    # prepare_batch is pure: this test has no ledger/database service to write.


def test_missing_payment_stays_unknown_and_does_not_become_cash():
    source = "I sold 2 Pickle jars for 200 rupees today."
    output = response([flat_activity(
        "sale", source, product_name="Pickle", unit="jar", quantity="2",
        stated_total="200", payment="unknown",
    )])
    provider, _ = make_provider(output)

    batch = run(extract(provider, context(source)))
    prepared, _, _ = prepare(batch, source)
    draft = prepared.drafts[0]
    assert draft.fields.event_type is None
    assert draft.fields.amount == 200
    assert draft.fields.received is None
    assert any("paid in full, paid part or bought on credit" in issue for issue in draft.ambiguities)


def test_ordered_production_and_expense_prepare_as_two_drafts_without_lossy_mapping():
    source = "I made 10 Pickle jars and spent 200 rupees on mangoes."
    production = flat_activity("production", source, product_name="Pickle", unit="jar",
                               quantity="10", date_reference=None)
    production["evidence"] = "I made 10 Pickle jars"
    expense = flat_activity("expense", source, stated_total="200", date_reference=None)
    expense["evidence"] = "spent 200 rupees on mangoes"
    output = response([production, expense])
    provider, _ = make_provider(output)

    batch = run(extract(provider, context(source)))
    prepared, origins, product_id = prepare(batch, source)
    assert [draft.fields.event_type for draft in prepared.drafts] == ["production", "expense"]
    assert prepared.drafts[0].fields.product_id == product_id
    assert prepared.drafts[0].fields.quantity == Decimal("10")
    assert prepared.drafts[1].fields.product_id is None
    assert prepared.drafts[1].fields.amount == Decimal("200")
    assert "mangoes" in origins[1]["activity"]["evidence"]


def test_order_check_remains_inert_proposal_during_adapter_preparation():
    source = "Can I accept an order for 30 Pickle jars at 150 rupees each?"
    output = response([flat_activity(
        "order_check", source, product_name="Pickle", unit="jars", quantity="30",
        unit_price="150", reference=source, date_reference=None,
    )])
    provider, _ = make_provider(output)

    batch = run(extract(provider, context(source)))
    prepared, origins, _ = prepare(batch, source)
    assert prepared.drafts == []
    assert origins == []
    assert batch.activities[0].intent == "order_check"
    # The backend order-check route (which creates a pending order) is not called.


def test_provider_failure_maps_to_backend_unavailable_without_batch():
    provider, models = make_provider(error=RuntimeError("sanitized mock failure"))
    with pytest.raises(Exception) as caught:
        run(extract(provider, context("I sold 2 Pickle jars for cash.")))
    assert getattr(caught.value, "code", None) == "extraction_unavailable"
    assert models.calls == 1


def test_acceptance_plan_has_all_twenty_scenarios_and_contract_fields():
    path = Path(__file__).resolve().parents[1] / "evaluation" / "e2e_acceptance_cases.json"
    dataset = json.loads(path.read_text(encoding="utf-8"))
    cases = dataset["cases"]
    assert len(cases) == 20
    assert len({case["id"] for case in cases}) == 20
    required = {
        "input", "expected_extraction", "expected_backend_behavior",
        "clarification_required", "explicit_confirmation_required",
        "expected_database_effects", "coverage_status",
    }
    assert all(required <= case.keys() for case in cases)
    assert all(case["executed_tests"] for case in cases)
    statuses = {
        "executed_e2e", "executed_split_coverage", "executed_partial_coverage",
        "executed_safe_rejection",
    }
    assert all(case["coverage_status"] in statuses for case in cases)

    for case in cases:
        for reference in case["executed_tests"]:
            relative_path, test_name = reference.split("::", maxsplit=1)
            source = (path.parents[1] / relative_path).read_text(encoding="utf-8-sig")
            tree = ast.parse(source)
            names = {
                node.name for node in ast.walk(tree)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
            assert test_name in names, f"{case['id']} references missing test {reference}"

