import asyncio
from dataclasses import dataclass
from decimal import Decimal
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

BACKEND_ROOT = str(Path(__file__).resolve().parents[1] / "backend")
if BACKEND_ROOT not in sys.path:
    sys.path.insert(0, BACKEND_ROOT)

from app.schemas.extraction import ActivityBatch
from app.services.financial import calculate_sale
from sakhi_genai.genai.activity_provider import (
    FlatActivityExtractionProvider,
    ProviderUnsupportedTurn,
    _flat_activity_gemini_schema,
)
from sakhi_genai.genai.config import Settings
from sakhi_genai.genai.llm_client import LLMClient


@dataclass(frozen=True)
class Product:
    name: str
    unit: str


@dataclass(frozen=True)
class Context:
    original_text: str
    preferred_language: str
    reference_time: str = "2026-12-27T10:00:00+05:30"
    timezone: str = "Asia/Kolkata"
    products: tuple[Product, ...] = (Product("Pickle", "jar"),)
    pending: object | None = None


class AsyncModels:
    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.calls = []

    async def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        output = self.outputs.pop(0)
        if isinstance(output, BaseException):
            raise output
        if hasattr(output, "text"):
            return output
        return SimpleNamespace(text=output)


def activity(intent, evidence, **values):
    fields = {
        "intent": intent,
        "product_name": None,
        "unit": None,
        "quantity": None,
        "unit_price": None,
        "stated_total": None,
        "payment": None,
        "paid": None,
        "outstanding": None,
        "date_reference": None,
        "apparently_current": None,
        "reference": None,
        "unresolved": None,
        "evidence": evidence,
    }
    fields.update(values)
    return fields


def flat_response(activities, language="en-IN", disposition="activity_batch"):
    return json.dumps({
        "disposition": disposition,
        "language": language,
        "activities": activities,
    }, ensure_ascii=False)


def build_provider(*outputs, retries=0):
    models = AsyncModels(*outputs)
    sdk = SimpleNamespace(models=models)
    client = LLMClient(Settings("test-key"), client=SimpleNamespace(aio=sdk))
    provider = FlatActivityExtractionProvider(
        client, async_client=sdk, max_retries=retries, rate_limited_exception=RuntimeError,
    )
    return provider, models


def run(coro):
    return asyncio.run(coro)


def test_flat_sdk_schema_has_one_uniform_activity_shape_and_all_intents():
    source = "Spent 20 rupees."
    item = activity("expense", source, stated_total="20")
    provider, models = build_provider(flat_response([item]))
    result = run(provider.extract(Context(source, "en-IN")))
    assert isinstance(result, ActivityBatch)

    sdk_schema = models.calls[0]["config"].model_dump(
        mode="json", by_alias=True, exclude_none=True
    )["responseJsonSchema"]
    assert sdk_schema == _flat_activity_gemini_schema()
    assert set(sdk_schema["properties"]) == {"disposition", "language", "activities"}
    assert "batch" not in sdk_schema["properties"]
    assert "oneOf" not in json.dumps(sdk_schema)
    assert "discriminator" not in json.dumps(sdk_schema)
    assert "additionalProperties" not in json.dumps(sdk_schema)
    definitions = sdk_schema["$defs"]
    assert not {"MovementActivity", "SaleActivity", "MoneyActivity", "OperationProposal"} & set(definitions)
    batch_items = sdk_schema["properties"]["activities"]["items"]
    assert set(batch_items) == {"$ref"}
    flat = definitions["FlatProviderActivity"]
    fields = {
        "intent", "product_name", "unit", "quantity", "unit_price", "stated_total",
        "payment", "paid", "outstanding", "date_reference", "apparently_current",
        "reference", "unresolved", "evidence",
    }
    assert set(flat["required"]) == fields
    assert set(flat["properties"]) == fields
    expected_intents = {
        "opening_inventory", "stock_received", "production", "gift", "damage", "sale", "expense",
        "credit_repayment", "stock_observation", "order_check", "order_acceptance",
        "order_reassessment", "advance", "balance_query", "cash_query", "inventory_query",
        "records", "correction", "draft_cancellation", "reversal",
        "receivables_query", "sales_query", "cash_sales_query", "credit_sales_query",
        "partial_sales_query", "expenses_query", "production_query", "repayments_query",
        "received_at_sale_query", "partial_receipts_query",
        "guide_goal_query", "guide_sales_query", "guide_cash_query", "guide_costs_query",
        "guide_waste_query", "guide_stock_query", "guide_credit_query", "guide_performance_query",
        "guide_plan_query", "guide_profit_query", "guide_more_query",
        "advances_query", "orders_query", "net_cash_query", "collections_query", "period_query",
    }
    assert set(flat["properties"]["intent"]["enum"]) == expected_intents
    for name in fields - {"intent", "evidence"}:
        assert {"type": "null"} in flat["properties"][name]["anyOf"]
    assert flat["properties"]["evidence"]["type"] == "string"


@pytest.mark.parametrize("intent", [
    "opening_inventory", "stock_received", "production", "gift", "damage", "sale", "expense",
    "credit_repayment", "stock_observation", "order_check", "order_acceptance",
    "order_reassessment", "advance", "balance_query", "cash_query", "inventory_query",
    "records", "correction", "draft_cancellation", "reversal",
    "receivables_query", "sales_query", "cash_sales_query", "credit_sales_query",
    "partial_sales_query", "expenses_query", "production_query", "repayments_query",
    "received_at_sale_query", "partial_receipts_query",
    "guide_goal_query", "guide_sales_query", "guide_cash_query", "guide_costs_query",
    "guide_waste_query", "guide_stock_query", "guide_credit_query", "guide_performance_query",
    "guide_plan_query", "guide_profit_query", "guide_more_query",
    "advances_query", "orders_query", "net_cash_query", "collections_query", "period_query",
])
def test_every_flat_intent_maps_to_the_same_backend_intent(intent):
    source = "I am reviewing this activity."
    provider, _ = build_provider(flat_response([activity(intent, source)]))
    result = run(provider.extract(Context(source, "en-IN")))
    assert result.activities[0].intent == intent
    expected_variant = (
        "SaleActivity" if intent == "sale" else
        "MovementActivity" if intent in {"opening_inventory", "stock_received", "production", "gift", "damage"}
        else "MoneyActivity" if intent in {"expense", "credit_repayment"}
        else "OperationProposal"
    )
    assert type(result.activities[0]).__name__ == expected_variant


def test_flat_cash_sale_preserves_intent_and_exact_financial_fields():
    source = "I sold 12 Pickle jars at 130 rupees each in cash today."
    item = activity("sale", source, product_name="Pickle", unit="jars", quantity="12",
                    unit_price="130", payment="cash", date_reference="today")
    provider, _ = build_provider(flat_response([item]))
    result = run(provider.extract(Context(source, "en-IN")))
    sale = result.activities[0]
    assert sale.intent == "sale"
    assert sale.quantity == Decimal("12")
    assert sale.unit_price == Decimal("130")
    assert sale.stated_total is None
    assert sale.payment == "cash"


def test_exact_failing_sentence_normalizes_number_words_and_full_payment_without_deriving():
    source = "Yesterday, I sold five jars of Chicken Pickle for five hundred rupees and received the full payment."
    item = activity(
        "sale", source, product_name="Chicken Pickle", unit="jars", quantity="five",
        stated_total="five hundred", payment="unknown", unit_price=None, paid=None,
        outstanding=None, date_reference="yesterday",
    )
    provider, _ = build_provider(flat_response([item]))
    result = run(provider.extract(Context(source, "en-IN", products=(Product("Chicken Pickle", "jar"),))))
    sale = result.activities[0]
    assert sale.intent == "sale"
    assert sale.product_name == "Chicken Pickle" and sale.unit == "jars"
    assert sale.quantity == Decimal("5") and sale.stated_total == Decimal("500")
    assert sale.unit_price is None
    assert sale.payment == "cash"
    assert sale.paid is None and sale.outstanding is None
    assert sale.date_reference == "Yesterday"
    assert sale.evidence == source


def test_telugu_number_words_are_normalized_only_in_numeric_fields():
    source = "ఐదు Pickle జార్లు ఐదు వందల రూపాయలకు అమ్మాను"
    item = activity("sale", source, product_name="Pickle", unit="జార్లు",
                    quantity="ఐదు", stated_total="ఐదు వందల", payment="cash")
    provider, _ = build_provider(flat_response([item], "te-IN"))
    result = run(provider.extract(Context(source, "te-IN", products=(Product("Pickle", "జార్లు"),))))
    assert result.activities[0].quantity == Decimal("5")
    assert result.activities[0].stated_total == Decimal("500")
    assert result.activities[0].evidence == source


@pytest.mark.parametrize("payment,source", [
    ("cash", "I received the full payment."),
    ("credit", "Sold on credit, no payment received."),
    ("partial", "Customer paid 100 and 200 is pending."),
    ("unknown", "I sold jars."),
])
def test_payment_classification_is_preserved_and_only_explicit_full_payment_maps_to_cash(payment, source):
    item = activity("sale", source, product_name=None, unit=None, quantity="1",
                    stated_total="300", payment=payment)
    provider, _ = build_provider(flat_response([item]))
    result = run(provider.extract(Context(source, "en-IN")))
    assert result.activities[0].payment == payment


def test_unknown_payment_is_not_promoted_without_explicit_full_payment():
    source = "I sold one jar for five hundred rupees."
    item = activity("sale", source, product_name=None, unit="jar", quantity="one",
                    stated_total="five hundred", payment="unknown")
    provider, _ = build_provider(flat_response([item]))
    result = run(provider.extract(Context(source, "en-IN")))
    assert result.activities[0].payment == "unknown"
    assert result.activities[0].quantity == Decimal("1")
    assert result.activities[0].stated_total == Decimal("500")


def test_flat_telugu_credit_sale_and_code_mixed_partial_payment():
    te_source = "ఈరోజు 5 Pickle జార్లను 200 రూపాయలకు ఒక్కొక్కటి చొప్పున అప్పుగా అమ్మాను"
    te = activity("sale", te_source, product_name="Pickle", unit="జార్", quantity="5",
                  unit_price="200", payment="credit", date_reference="ఈరోజు")
    provider, _ = build_provider(flat_response([te], "te-IN"))
    credit = run(provider.extract(Context(te_source, "te-IN"))).activities[0]
    assert credit.intent == "sale"
    assert credit.payment == "credit"
    assert credit.unit == "జార్"

    mixed_source = "Ninna 3 Pickle jars 100 each, customer paid 100 and balance 200 pending."
    mixed = activity("sale", mixed_source, product_name="Pickle", unit="jars", quantity="3",
                     unit_price="100", payment="partial", paid="100", outstanding="200",
                     date_reference="Ninna")
    provider, _ = build_provider(flat_response([mixed], "mixed"))
    partial = run(provider.extract(Context(mixed_source, "mixed"))).activities[0]
    assert partial.payment == "partial"
    assert partial.paid == Decimal("100")
    assert partial.outstanding == Decimal("200")
    assert partial.stated_total is None


def test_targeted_telugu_credit_sale_preserves_all_expected_fields_and_evidence():
    source = "నిన్న 5 జార్ల చికెన్ పికిల్ 500 రూపాయలకు అప్పుగా అమ్మాను."
    item = activity(
        "sale", source, product_name="చికెన్ పికిల్", unit="జార్ల", quantity="5",
        stated_total="500", payment="credit", date_reference="నిన్న",
    )
    provider, _ = build_provider(flat_response([item], "te-IN"))
    result = run(provider.extract(Context(
        source, "te-IN", products=(Product("చికెన్ పికిల్", "జార్"),),
    )))
    sale = result.activities[0]
    assert sale.intent == "sale"
    assert sale.quantity == Decimal("5")
    assert sale.stated_total == Decimal("500")
    assert sale.payment == "credit"
    assert sale.date_reference == "నిన్న"
    assert sale.evidence == source and sale.evidence in source


def test_contradictory_total_is_preserved_without_calculation():
    source = "I sold 10 Pickle jars at 150 each; stated total was 1400."
    item = activity("sale", source, product_name="Pickle", unit="jars", quantity="10",
                    unit_price="150", stated_total="1400")
    provider, _ = build_provider(flat_response([item]))
    sale = run(provider.extract(Context(source, "en-IN"))).activities[0]
    assert sale.intent == "sale"
    assert sale.quantity == Decimal("10")
    assert sale.unit_price == Decimal("150")
    assert sale.stated_total == Decimal("1400")
    calculation = calculate_sale({
        "quantity": sale.quantity, "unit_price": sale.unit_price,
        "stated_total": sale.stated_total, "payment": "cash",
    })
    assert calculation.status == "contradictory_information"


def test_multiple_flat_events_preserve_order_and_activity_specific_evidence():
    first_source = "I made 10 Pickle jars"
    second_source = "spent 200 rupees on mangoes"
    source = f"{first_source} and {second_source}."
    first = activity("production", source, product_name="Pickle", unit="jars", quantity="10")
    second = activity("expense", source, stated_total="200")
    first["evidence"] = first_source
    second["evidence"] = second_source
    items = [first, second]
    provider, _ = build_provider(flat_response(items))
    batch = run(provider.extract(Context(source, "en-IN")))
    assert [item.intent for item in batch.activities] == ["production", "expense"]
    assert [item.evidence for item in batch.activities] == [first_source, second_source]


def test_null_and_zero_remain_distinct_and_unknown_fields_are_not_calculated():
    source = "I counted zero Pickle jars."
    item = activity("stock_observation", source, product_name="Pickle", unit="jars",
                    quantity="0")
    provider, _ = build_provider(flat_response([item]))
    observation = run(provider.extract(Context(source, "en-IN"))).activities[0]
    assert observation.quantity == Decimal("0")
    assert observation.unit_price is None
    assert observation.stated_total is None


@pytest.mark.parametrize("source,raw_intent,expected", [
    ("Can I accept an order for 30 Pickle jars at 150 rupees each?",
     "order_check", "order_check"),
    ("Recheck the pending order for Pickle jars.", "order_check", "order_reassessment"),
    ("I decided to accept the existing order for Pickle jars.",
     "order_check", "order_acceptance"),
])
def test_order_intent_safeguards_remain_after_flat_mapping(source, raw_intent, expected):
    fields = {"reference": source}
    if "30 Pickle" in source:
        fields.update(product_name="Pickle", unit="jars", quantity="30", unit_price="150")
    item = activity(raw_intent, source, **fields)
    provider, _ = build_provider(flat_response([item]))
    result = run(provider.extract(Context(source, "en-IN")))
    assert result.activities[0].intent == expected


@pytest.mark.parametrize("intent,source", [
    ("correction", "Actually 12 bottles, not jars."),
    ("draft_cancellation", "Cancel that draft."),
])
def test_correction_and_cancellation_remain_non_executing_proposals(intent, source):
    item = activity(intent, source, reference=source)
    if intent == "correction":
        item["quantity"] = "12"
        item["unit"] = "bottles"
    provider, _ = build_provider(flat_response([item]))
    result = run(provider.extract(Context(source, "en-IN")))
    assert result.activities[0].intent == intent
    assert result.activities[0].reference == source


def test_flat_unsupported_turn_stays_unsupported():
    for disposition in ("unsupported", "ambiguous"):
        provider, _ = build_provider(flat_response([], disposition=disposition))
        with pytest.raises(ProviderUnsupportedTurn):
            run(provider.extract(Context("Tell me a joke.", "en-IN")))


@pytest.mark.parametrize("language,text,intent,when", [
    ("te-IN", "Na daggara entha stock undi?", "inventory_query", None),
    ("te-IN", "ఈరోజు ఎంత అమ్మాను?", "sales_query", "ఈరోజు"),
    ("hi-IN", "कितना उधार बाकी है?", "receivables_query", None),
    ("kn-IN", "ಇವತ್ತು ಎಷ್ಟು ಮಾರಾಟ ಮಾಡಿದೆ?", "sales_query", "ಇವತ್ತು"),
    ("en-IN", "What about yesterday?", "period_query", "yesterday"),
    ("en-IN", "How much did I receive at the time of sale today?", "received_at_sale_query", "today"),
    ("en-IN", "How much was paid upfront on partial sales yesterday?", "partial_receipts_query", "yesterday"),
    ("en-IN", "Am I doing better than last month?", "guide_performance_query", "last month"),
    ("te-IN", "Na sales ela penchali?", "guide_sales_query", None),
    ("hi-IN", "मेरा व्यापार कैसे बढ़ाऊँ?", "guide_goal_query", None),
    ("kn-IN", "ನನ್ನ ವ್ಯಾಪಾರವನ್ನು ಹೇಗೆ ಸುಧಾರಿಸಬಹುದು?", "guide_goal_query", None),
])
def test_query_evidence(language, text, intent, when):
    row = activity(intent, text, date_reference=when)
    provider, _ = build_provider(flat_response([row], language))
    item, = run(provider.extract(Context(text, language))).activities
    assert (item.intent, item.evidence, item.date_reference) == (intent, text, when)


@pytest.mark.parametrize("invalid", [{"stated_total": "999.00"}, {"date_reference": "yesterday"},
                                     {"business_id": "abc"}, {"value": "500.00"}])
def test_query_rejects_invented_results_or_dates(invalid):
    text = "How much did I sell today?"
    provider, _ = build_provider(flat_response([activity("sales_query", text, **invalid)]))
    with pytest.raises(ValidationError):
        run(provider.extract(Context(text, "en-IN")))


@pytest.mark.parametrize("invalid", [{"quantity": "10"}, {"stated_total": "150.00"}, {"reference": "owner"}])
def test_guidance_cannot_supply_financial_facts_or_identifiers(invalid):
    text = "Help me manage my money"
    provider, _ = build_provider(flat_response([activity("guide_cash_query", text, **invalid)]))
    with pytest.raises(ValidationError):
        run(provider.extract(Context(text, "en-IN")))


def test_flat_mapping_rejects_populated_fields_backend_cannot_represent():
    source = "I spent 20 rupees on mangoes and sold 3 jars."
    item = activity("expense", source, stated_total="20", quantity="3")
    provider, _ = build_provider(flat_response([item]))
    with pytest.raises(ValidationError) as caught:
        run(provider.extract(Context(source, "en-IN")))
    assert caught.value.stage == "backend_mapping_validation"
    assert caught.value.diagnostic == {
        "intent": "expense", "incompatible_fields": ["quantity"]
    }

    # The user's purchase purpose remains source-grounded in evidence, but the
    # current MoneyActivity has no structured product_name field.
    multi_source = "I made 10 Pickle jars and spent 200 rupees on mangoes."
    production_evidence = "I made 10 Pickle jars"
    expense_evidence = "spent 200 rupees on mangoes"
    production = activity("production", multi_source, product_name="Pickle", unit="jars",
                          quantity="10")
    production["evidence"] = production_evidence
    expense = activity("expense", multi_source, product_name="mangoes", stated_total="200")
    expense["evidence"] = expense_evidence
    provider, _ = build_provider(flat_response([production, expense]))
    with pytest.raises(ValidationError) as caught:
        run(provider.extract(Context(multi_source, "en-IN")))
    assert caught.value.stage == "backend_mapping_validation"
    assert caught.value.diagnostic == {
        "intent": "expense", "incompatible_fields": ["product_name"]
    }


def test_flat_output_is_validated_by_real_backend_models_and_extra_fields_fail():
    source = "Spent 20 rupees."
    item = activity("expense", source, stated_total="20")
    provider, _ = build_provider(flat_response([item]))
    batch = run(provider.extract(Context(source, "en-IN")))
    ActivityBatch.model_validate(batch.model_dump(mode="python", exclude_unset=True))

    malformed = dict(item, sale_total="20")
    provider, _ = build_provider(flat_response([malformed]))
    with pytest.raises(ValidationError) as caught:
        run(provider.extract(Context(source, "en-IN")))
    assert caught.value.stage == "provider_schema_validation"


@pytest.mark.parametrize("source,fields,stage", [
    ("I sold 2 Pickle jars.", {"product_name": "Pickle", "unit": "jar",
                               "quantity": "2", "evidence": "Sold two Pickle jars."},
     "evidence_validation"),
    ("I sold 2 Pickle jars.", {"product_name": "Pickle", "unit": "bottle",
                               "quantity": "2"}, "unit_grounding_validation"),
    ("I sold 2 Pickle jars.", {"product_name": "Pickle", "unit": "jars",
                               "quantity": "2", "date_reference": "yesterday"},
     "temporal_validation"),
])
def test_flat_path_keeps_evidence_unit_and_temporal_validation(source, fields, stage):
    values = dict(fields)
    evidence = values.pop("evidence", source)
    item = activity("sale", source, **values)
    item["evidence"] = evidence
    provider, _ = build_provider(flat_response([item]))
    with pytest.raises(ValidationError) as caught:
        run(provider.extract(Context(source, "en-IN")))
    assert caught.value.stage == stage


@pytest.mark.parametrize("evidence", ["", "I sold five jars yesterday", "I sold 5 jars."])
def test_missing_empty_or_fabricated_evidence_remains_rejected(evidence):
    source = "Yesterday, I sold five Pickle jars."
    item = activity("sale", source, product_name="Pickle", unit="jars", quantity="5")
    item["evidence"] = evidence
    provider, _ = build_provider(flat_response([item]))
    with pytest.raises(ValidationError) as caught:
        run(provider.extract(Context(source, "en-IN")))
    assert caught.value.stage == "evidence_validation"


def test_diagnostic_log_is_sanitized_and_identifies_validation_stage(caplog):
    source = "SENSITIVE_SOURCE Yesterday, sold five jars."
    response_secret = "MODEL_PRIVATE_RESPONSE"
    item = activity("sale", source, product_name="Pickle", unit="jars", quantity="5")
    item["evidence"] = "Yesterday sold five jars."
    provider, _ = build_provider(flat_response([item]))
    with pytest.raises(ValidationError):
        run(provider.extract(Context(source, "en-IN")))
    logged = caplog.text
    assert "stage=evidence_validation" in logged
    assert "attempt_count=1" in logged and "latency_ms=" in logged
    assert "gemini-3.5-flash-lite" in logged
    assert source not in logged and response_secret not in logged and "test-key" not in logged


def test_flat_malformed_response_uses_the_existing_single_repair_budget():
    source = "Spent 20 rupees."
    valid = activity("expense", source, stated_total="20")
    provider, models = build_provider(
        '{"disposition":"activity_batch",', flat_response([valid]), retries=1
    )
    result = run(provider.extract(Context(source, "en-IN")))
    assert result.activities[0].intent == "expense"
    assert len(models.calls) == 2
    assert "JSON REPAIR" in models.calls[1]["contents"]


HI_KN_CASES = json.loads((Path(__file__).parents[1] / "evaluation/activity_provider_hi_kn.json")
                         .read_text(encoding="utf8"))["cases"]


@pytest.mark.parametrize("case", HI_KN_CASES, ids=lambda case: case["id"])
def test_regional_flat_contract(case):
    from collections import Counter
    assert Counter(c["group"] for c in HI_KN_CASES) == dict.fromkeys(("hi", "kn", "hi_en", "kn_en"), 6)
    expected, = case["expected"]["activities"]
    row = activity(**expected)
    if case["id"].endswith("_cash"):
        if case["group"] in ("hi", "kn"):
            row["quantity"] = "पाँच" if case["group"] == "hi" else "ಐದು"
        if case["language"] == "hi-IN":
            row["payment"] = "unknown"
    if case["id"].endswith("_production"):
        row["quantity"] = case["input"].split()[1]
    provider, _ = build_provider(flat_response([row], language="mixed"))
    result = run(provider.extract(Context(case["input"], case["language"],
                                          products=tuple(Product(**p) for p in case["products"]))))
    assert result.language == case["language"]
    assert result.activities[0].evidence == case["input"]
    assert result == ActivityBatch.model_validate({"language": result.language, "activities": [expected]})


@pytest.mark.parametrize("locale,amount", [
    ("hi-en", "paanch sau"), ("kn-en", "aidu nooru"), ("hi-IN", "पाँच सौ"), ("kn-IN", "ಐನೂರು"),
])
def test_regional_amount_words(locale, amount):
    source = f"{amount} rupees"
    provider, _ = build_provider(flat_response([activity("expense", source, stated_total=amount)]))
    batch = run(provider.extract(Context(source, locale)))
    assert batch.language == locale[:2] + "-IN"
    assert batch.activities[0].stated_total == Decimal("500")
    assert batch.activities[0].evidence == source


@pytest.mark.parametrize("value", ["पाँच या छह", "paanchish", "10.001", "five or six", "five six", "five-six"])
def test_uncertain_or_overprecise_amount_is_never_coerced(value):
    provider, _ = build_provider(flat_response([activity("expense", value, stated_total=value)]))
    with pytest.raises(ValidationError):
        run(provider.extract(Context(value, "hi-IN")))


@pytest.mark.parametrize("reply", ["जी", "ಸರಿ", "ಹೌದು?", "हाँ दर्ज करें"])
def test_review_only_turn_never_reaches_extraction(reply):
    provider, models = build_provider()
    with pytest.raises(ProviderUnsupportedTurn):
        run(provider.extract(Context(reply, "hi-IN")))
    assert not models.calls


def test_full_payment_is_local_to_one_activity_and_never_inferred_from_negation():
    first = "Aaj 5 pickle jars 500 rupees mein beche, full payment mila."
    second = "Aaj 2 pickle jars 200 rupees mein beche, full payment nahi mila."
    rows = [activity("sale", evidence, payment="unknown") for evidence in (first, second)]
    provider, _ = build_provider(flat_response(rows))
    batch = run(provider.extract(Context(first + " " + second, "hi-IN")))
    assert [row.payment for row in batch.activities] == ["cash", "unknown"]


def test_five_case_dataset_is_an_unchanged_subset():
    path = Path(__file__).parents[1] / "evaluation/activity_provider_hi_kn_five.json"
    cases = json.loads(path.read_text(encoding="utf8"))["cases"]
    ids = {"kn_cash", "kn_en_credit", "kn_en_partial", "kn_en_expense", "hi_en_unknown"}
    assert {case["id"] for case in cases} == ids
    assert cases == [case for case in HI_KN_CASES if case["id"] in ids]


@pytest.mark.parametrize("case_id,wrong_fields", [
    ("kn_cash", {"paid": "500"}),
    ("kn_en_credit", {"unit_price": "200", "stated_total": None}),
    ("kn_en_partial", {"unit_price": "200.00", "stated_total": None}),
    ("kn_en_expense", {"stated_total": None}),
])
def test_kannada_financial_field_recovery(case_id, wrong_fields):
    # The safe report records presence only. These are simulated values.
    case = next(c for c in HI_KN_CASES if c["id"] == case_id)
    expected, = case["expected"]["activities"]
    row = activity(**{**expected, **wrong_fields})
    provider, _ = build_provider(flat_response([row]))
    result = run(provider.extract(Context(case["input"], "kn-IN")))
    assert result == ActivityBatch.model_validate({"language": "kn-IN", "activities": [expected]})
    actual, = result.activities
    assert actual.evidence == case["input"]
    if case_id == "kn_en_partial":
        sale = calculate_sale(dict(
            quantity=actual.quantity, unit_price=actual.unit_price, stated_total=actual.stated_total,
            paid=actual.paid, outstanding=actual.outstanding, payment=actual.payment,
        ))
        assert sale.status == "ready_for_review"
        assert sale.settlement == "partial"
        assert sale.proposed_total == Decimal("200.00")
        assert sale.received == Decimal("80.00")
        assert sale.balance_due == Decimal("120.00")
        assert sale.unsupported_partial is False


@pytest.mark.parametrize("phrase,amount", [
    ("50.25", Decimal("50.25")), ("ಐವತ್ತು", Decimal(50)), ("aivattu", Decimal(50)),
    ("eradu nooru", Decimal(200)), ("50 or 60", None), ("50.123", None), ("about 50", None),
])
def test_expense_recovery_requires_one_exact_amount(phrase, amount):
    text = f"Monne oil ge {phrase} rupees spend madide."
    provider, _ = build_provider(flat_response([activity("expense", text)]))
    item, = run(provider.extract(Context(text, "kn-IN"))).activities
    assert item.stated_total == amount and item.evidence == text


@pytest.mark.parametrize("suffix,basis", [
    ("each", "each"), ("per jar", "each"), ("total", "total"),
    ("", "unclear"), ("each or total?", "unclear"),
])
def test_kannada_price_basis_is_grounded_before_financial_review(suffix, basis):
    text = f"Ivattu 2 pickle jars 123.45 rupees {suffix}."
    row = activity("sale", text, product_name="pickle", quantity="2", unit="jars",
                   unit_price=None if basis == "each" else "123.45",
                   stated_total="123.45" if basis == "each" else None, payment="credit")
    provider, _ = build_provider(flat_response([row]))
    sale, = run(provider.extract(Context(text, "kn-IN"))).activities
    assert sale.evidence == text
    assert sale.unit_price == (Decimal("123.45") if basis == "each" else None)
    assert sale.stated_total == (Decimal("123.45") if basis == "total" else None)
    assert bool(sale.unresolved) == (basis == "unclear")


def test_cash_receipt_explicitly_repeated_is_retained():
    text = "ಇಂದು 5 ಜಾರ್ ಉಪ್ಪಿನಕಾಯಿ 500 ರೂಪಾಯಿಗೆ ಮಾರಿದೆ, 500 ರೂಪಾಯಿ ನಗದು ಸಿಕ್ಕಿತು."
    row = activity("sale", text, quantity="5", unit="ಜಾರ್", stated_total="500",
                   paid="500.00", payment="cash")
    provider, _ = build_provider(flat_response([row]))
    sale, = run(provider.extract(Context(text, "kn-IN"))).activities
    assert sale.paid == sale.stated_total == Decimal(500)
