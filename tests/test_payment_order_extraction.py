from decimal import Decimal

from sakhi_genai.genai.entity_extractor import EntityExtractor
from sakhi_genai.genai.extraction_service import (
    ExtractionContext,
    ProductReference,
    TrustedOrderReference,
    extract_utterance,
)
from sakhi_genai.genai.ledger_extraction import (
    LedgerEventExtraction,
    LedgerEventType as E,
    LedgerExtractionEnvelope,
    OrderOperation as O,
    PaymentStatus as P,
)
from sakhi_genai.genai.output_schemas import Language


def context(language="en", products=(), orders=()):
    return ExtractionContext(
        founder_id="trusted-founder-id",
        business_id="trusted-business-id",
        session_id="session-1",
        preferred_language=language,
        available_products=products,
        available_orders=orders,
    )


def extracted(kind, source_evidence, **fields):
    evidence = fields.pop("field_evidence", {})
    for field_name in (
        "product_mention", "quantity", "unit", "unit_price", "unit_selling_price",
        "total_amount", "stated_price", "amount", "paid_amount", "remaining_amount",
        "suggested_advance_amount", "date_wording", "deadline_wording",
        "order_reference_mention", "correction_target", "correction_value",
        "unsupported_operation",
    ):
        value = fields.get(field_name)
        if value is not None and str(value).casefold() in source_evidence.casefold():
            evidence.setdefault(field_name, str(value))
    status = fields.get("payment_status", P.UNKNOWN)
    if status != P.UNKNOWN:
        evidence.setdefault("payment_status", source_evidence)
    operation = fields.get("order_operation")
    if operation is not None:
        evidence.setdefault("order_operation", source_evidence)
    return LedgerEventExtraction(
        event_type=kind,
        source_evidence=source_evidence,
        field_evidence=evidence,
        **fields,
    )


class FakeExtractor:
    def __init__(self, envelope):
        self.envelope = envelope
        self.calls = []
        self.backend_calls = 0
        self.speech_calls = 0

    def extract_events(self, message, *, preferred_language=None):
        self.calls.append((message, preferred_language))
        return self.envelope


class FakeLLM:
    def __init__(self, envelope):
        self.envelope = envelope
        self.calls = []

    def generate_structured_response(self, **kwargs):
        self.calls.append(kwargs)
        return self.envelope


def run(source, event, ctx=None, language=Language.ENGLISH):
    extractor = FakeExtractor(LedgerExtractionEnvelope(language=language, events=(event,)))
    result = extract_utterance(source, ctx or context(), extractor=extractor)
    return result, extractor


def test_cash_sale_with_unit_price_needs_no_explicit_total_or_clarification():
    source = "I sold 10 bottles at 150 rupees each in cash."
    event = extracted(E.CASH_SALE, source, product_mention="bottles", quantity="10",
                      unit_price="150", payment_status=P.CASH)
    result, _ = run(source, event)
    item = result.events[0]
    assert item.validation.status.value == "ready"
    assert item.financial_facts.quantity == Decimal("10")
    assert item.financial_facts.unit_price == Decimal("150")
    assert item.financial_facts.total_amount is None
    assert item.payment_status == "cash"
    assert item.clarification_question is None


def test_credit_sale_is_explicit_and_does_not_infer_received_cash():
    source = "I sold 5 bottles on credit for 900 rupees."
    event = extracted(E.CREDIT_SALE, source, product_mention="bottles", quantity="5",
                      total_amount="900", payment_status=P.CREDIT)
    result, _ = run(source, event)
    assert result.events[0].payment_status == "credit"
    assert result.events[0].financial_facts.paid_amount is None
    assert result.events[0].financial_facts.remaining_amount is None


def test_unspecified_sale_payment_is_unknown_and_clarified_not_assumed_cash():
    source = "I sold 10 bottles for 1500 rupees."
    event = extracted(E.SALE, source, product_mention="bottles", quantity="10", total_amount="1500")
    result, _ = run(source, event)
    item = result.events[0]
    assert item.payment_status == "unknown"
    assert item.financial_facts.paid_amount is None
    assert "payment_status" in item.missing_fields
    assert "cash" in item.clarification_question
    assert item.backend_mapping_status == "adapter_required"


def test_partial_sale_keeps_total_paid_and_outstanding_separate():
    source = "The sale total was 1500 rupees; the customer paid 500 and said 1000 remains."
    event = extracted(E.PARTIAL_SALE, source, product_mention="sale", quantity="10",
                      total_amount="1500", paid_amount="500", remaining_amount="1000",
                      payment_status=P.PARTIAL)
    result, _ = run(source, event)
    facts = result.events[0].financial_facts
    assert result.events[0].validation.status.value == "ready"
    assert facts.total_amount == Decimal("1500")
    assert facts.paid_amount == Decimal("500")
    assert facts.remaining_amount == Decimal("1000")
    assert result.events[0].backend_mapping_status == "adapter_required"


def test_partial_sale_does_not_derive_outstanding_amount():
    source = "Sale total 1500; customer paid 500."
    event = extracted(E.PARTIAL_SALE, source, product_mention="sale", quantity="10",
                      total_amount="1500", paid_amount="500", payment_status=P.PARTIAL)
    result, _ = run(source, event)
    assert result.events[0].financial_facts.remaining_amount is None


def test_credit_repayment_is_not_classified_as_a_new_sale():
    source = "The customer paid 500 rupees toward old udhaar."
    event = extracted(E.CREDIT_REPAYMENT, source, amount="500")
    result, _ = run(source, event)
    assert result.events[0].event_type == E.CREDIT_REPAYMENT
    assert result.events[0].financial_facts.amount == Decimal("500")
    assert result.events[0].financial_facts.total_amount is None


def test_explicit_conflicting_amount_facts_are_all_preserved_without_replacement():
    source = "Sold 10 bottles at 150 each; total 1400; customer paid 500; 800 remains."
    event = extracted(E.PARTIAL_SALE, source, product_mention="bottles", quantity="10",
                      unit_price="150", total_amount="1400", paid_amount="500",
                      remaining_amount="800", payment_status=P.PARTIAL)
    result, _ = run(source, event)
    facts = result.events[0].financial_facts
    assert facts.quantity == Decimal("10")
    assert facts.unit_price == Decimal("150")
    assert facts.total_amount == Decimal("1400")
    assert facts.paid_amount == Decimal("500")
    assert facts.remaining_amount == Decimal("800")


def test_explicit_zero_is_not_converted_to_unknown():
    source = "Sale total was 100; outstanding amount is 0."
    event = extracted(E.SALE, source, product_mention="sale", quantity="1",
                      total_amount="100", remaining_amount="0")
    result, _ = run(source, event)
    facts = result.events[0].financial_facts
    assert facts.remaining_amount == Decimal("0")
    assert facts.paid_amount is None
    assert "payment_status" in result.events[0].missing_fields


def test_explicit_zero_transaction_value_is_preserved_as_zero():
    source = "The ingredient cost was explicitly 0 rupees."
    event = extracted(E.EXPENSE, source, product_mention="ingredient", amount="0")
    result, _ = run(source, event)
    assert result.events[0].financial_facts.amount == Decimal("0")
    assert result.events[0].financial_facts.amount is not None


def test_order_price_zero_is_preserved_when_explicit():
    source = "Can I fulfill 10 jars by Friday at 0 rupees each?"
    product = ProductReference(reference_id="product-free", display_name="jars")
    event = extracted(E.ORDER_FEASIBILITY, source, product_mention="jars", quantity="10",
                      unit_selling_price="0", deadline_wording="Friday",
                      order_operation=O.NEW_FEASIBILITY_CHECK)
    result, _ = run(source, event, context(products=(product,)))
    assert result.events[0].financial_facts.unit_selling_price == Decimal("0")
    assert result.events[0].financial_facts.unit_selling_price is not None


def test_order_feasibility_resolves_only_exact_trusted_active_product_reference():
    source = "Can I make 100 pickle jars by Friday at 120 rupees each?"
    product = ProductReference(reference_id="trusted-product-uuid", display_name="Pickle",
                               aliases=("pickle jars",), unit_name="jar")
    event = extracted(E.ORDER_FEASIBILITY, source, product_mention="pickle jars", quantity="100",
                      unit_selling_price="120", deadline_wording="Friday",
                      order_operation=O.NEW_FEASIBILITY_CHECK)
    result, extractor = run(source, event, context(products=(product,)))
    item = result.events[0]
    assert item.validation.status.value == "ready"
    assert item.resolved_product_reference_id == "trusted-product-uuid"
    assert item.relative_date_wording == "Friday"
    assert item.financial_facts.unit_selling_price == Decimal("120")
    assert item.financial_facts.total_amount is None
    assert "trusted-product-uuid" not in extractor.calls[0][0]


def test_real_entity_extractor_call_receives_no_trusted_founder_or_reference_ids():
    source = "Can I make 100 pickle jars by Friday at 120 rupees each?"
    product = ProductReference(reference_id="private-product-uuid", display_name="Pickle",
                               aliases=("pickle jars",))
    order = TrustedOrderReference(reference_id="private-order-uuid", display_name="prior order", status="pending")
    event = extracted(E.ORDER_FEASIBILITY, source, product_mention="pickle jars", quantity="100",
                      unit_selling_price="120", deadline_wording="Friday",
                      order_operation=O.NEW_FEASIBILITY_CHECK)
    envelope = LedgerExtractionEnvelope(language=Language.ENGLISH, events=(event,))
    llm = FakeLLM(envelope)
    result = extract_utterance(source, context(products=(product,), orders=(order,)),
                               extractor=EntityExtractor(llm))
    assert len(llm.calls) == 1
    prompt = llm.calls[0]["prompt"]
    for secret in ("trusted-founder-id", "trusted-business-id", "private-product-uuid", "private-order-uuid"):
        assert secret not in prompt
    assert result.events[0].resolved_product_reference_id == "private-product-uuid"


def test_missing_or_ambiguous_active_product_reference_requests_clarification():
    source = "Check whether I can deliver 20 jars by Friday at 10 each."
    event = extracted(E.ORDER_FEASIBILITY, source, product_mention="jars", quantity="20",
                      unit_selling_price="10", deadline_wording="Friday",
                      order_operation=O.NEW_FEASIBILITY_CHECK)
    result, _ = run(source, event)
    assert result.events[0].resolved_product_reference_id is None
    assert "product_reference" in result.events[0].missing_fields
    assert "active product" in result.events[0].clarification_question


def test_existing_order_reassessment_uses_unique_trusted_context_not_model_uuid():
    source = "Please reassess that order."
    order = TrustedOrderReference(reference_id="trusted-order-uuid", display_name="pickle order", status="pending")
    event = extracted(E.ORDER_FEASIBILITY, source,
                      order_operation=O.EXISTING_ORDER_REASSESSMENT)
    result, extractor = run(source, event, context(orders=(order,)))
    assert result.events[0].resolved_order_reference_id == "trusted-order-uuid"
    assert result.events[0].validation.status.value == "ready"
    assert "trusted-order-uuid" not in extractor.calls[0][0]


def test_ambiguous_existing_order_reference_is_not_resolved_by_guessing():
    source = "Recheck my pickle order."
    orders = (
        TrustedOrderReference(reference_id="order-a", display_name="morning pickle order", aliases=("pickle order",), status="pending"),
        TrustedOrderReference(reference_id="order-b", display_name="evening pickle order", aliases=("pickle order",), status="pending"),
    )
    event = extracted(E.ORDER_FEASIBILITY, source, order_operation=O.EXISTING_ORDER_REASSESSMENT,
                      order_reference_mention="pickle order")
    result, _ = run(source, event, context(orders=orders))
    assert result.events[0].resolved_order_reference_id is None
    assert "order_reference" in result.events[0].missing_fields
    assert result.events[0].validation.status.value == "incomplete"


def test_order_acceptance_request_is_only_classified_and_never_executed():
    source = "I want to accept the pickle order."
    order = TrustedOrderReference(reference_id="trusted-order-id", display_name="pickle order",
                                  aliases=("pickle order",), status="pending")
    event = extracted(E.ORDER_ACCEPTANCE_REQUEST, source, order_reference_mention="pickle order")
    result, extractor = run(source, event, context(orders=(order,)))
    assert result.events[0].event_type == E.ORDER_ACCEPTANCE_REQUEST
    assert result.events[0].resolved_order_reference_id == "trusted-order-id"
    assert result.events[0].backend_mapping_status == "adapter_required"
    assert extractor.backend_calls == extractor.speech_calls == 0


def test_acceptance_does_not_resolve_an_already_accepted_order():
    source = "I want to accept the pickle order."
    order = TrustedOrderReference(reference_id="accepted-order", display_name="pickle order", status="accepted")
    event = extracted(E.ORDER_ACCEPTANCE_REQUEST, source, order_reference_mention="pickle order")
    result, _ = run(source, event, context(orders=(order,)))
    assert result.events[0].resolved_order_reference_id is None
    assert "order_reference" in result.events[0].missing_fields


def test_actual_advance_receipt_requires_amount_and_trusted_order_context():
    source = "The customer gave 2000 rupees as an advance."
    event = extracted(E.ADVANCE, source, amount="2000")
    result, _ = run(source, event)
    assert result.events[0].financial_facts.amount == Decimal("2000")
    assert "order_reference" in result.events[0].missing_fields
    assert "existing order" in result.events[0].clarification_question

    accepted = TrustedOrderReference(reference_id="accepted-order", display_name="pickle order", status="accepted")
    resolved, _ = run(source, event, context(orders=(accepted,)))
    assert resolved.events[0].resolved_order_reference_id == "accepted-order"
    assert resolved.events[0].validation.status.value == "ready"


def test_suggested_advance_is_not_an_actual_receipt():
    source = "I asked for a 2000 rupee advance on order ABC; they have not paid it."
    event = extracted(E.ORDER_FEASIBILITY, source, order_operation=O.ADVANCE_ADVISORY,
                      order_reference_mention="order ABC", suggested_advance_amount="2000")
    order = TrustedOrderReference(reference_id="order-abc-id", display_name="Order ABC", aliases=("order ABC",), status="accepted")
    result, _ = run(source, event, context(orders=(order,)))
    facts = result.events[0].financial_facts
    assert result.events[0].event_type == E.ORDER_FEASIBILITY
    assert facts.suggested_advance_amount == Decimal("2000")
    assert facts.amount is None
    assert result.events[0].backend_mapping_status == "adapter_required"


def test_romanized_telugu_code_mixed_sale_and_order_deadline_preserve_original_words():
    source = "Ninna 10 pickle bottles okkoti 150 rupees ki cash lo ammanu."
    event = extracted(E.CASH_SALE, source, product_mention="pickle bottles", quantity="10",
                      unit_price="150", payment_status=P.CASH, date_wording="Ninna")
    result, _ = run(source, event, context("code_mixed"), Language.CODE_MIXED)
    assert result.original_utterance == source
    assert result.events[0].relative_date_wording == "Ninna"
    assert result.events[0].financial_facts.total_amount is None
    assert result.events[0].payment_status == "cash"


def test_telugu_partial_sale_keeps_received_and_outstanding_values_separate():
    source = (
        "\u0c28\u0c47\u0c28\u0c41 10 bottles \u0c15\u0c41 1500 \u0c30\u0c42\u0c2a\u0c3e\u0c2f\u0c32 total; "
        "customer 500 \u0c30\u0c42\u0c2a\u0c3e\u0c2f\u0c32\u0c41 \u0c07\u0c1a\u0c4d\u0c1a\u0c3e\u0c30\u0c41."
    )
    evidence = source
    event = extracted(E.PARTIAL_SALE, evidence, quantity="10", product_mention="bottles",
                      total_amount="1500", paid_amount="500", payment_status=P.PARTIAL)
    result, _ = run(source, event, context("te"), Language.CODE_MIXED)
    facts = result.events[0].financial_facts
    assert result.original_utterance == source
    assert facts.total_amount == Decimal("1500")
    assert facts.paid_amount == Decimal("500")
    assert facts.remaining_amount is None


def test_multiple_events_keep_different_payment_statuses_separate():
    source = "Sold 2 jars for 200 in cash; sold 3 jars for 450 on credit."
    cash_text = "Sold 2 jars for 200 in cash"
    credit_text = "sold 3 jars for 450 on credit"
    events = (
        extracted(E.CASH_SALE, cash_text, product_mention="jars", quantity="2", total_amount="200", payment_status=P.CASH),
        extracted(E.CREDIT_SALE, credit_text, product_mention="jars", quantity="3", total_amount="450", payment_status=P.CREDIT),
    )
    extractor = FakeExtractor(LedgerExtractionEnvelope(language=Language.ENGLISH, events=events))
    result = extract_utterance(source, context(), extractor=extractor)
    assert [item.payment_status for item in result.events] == ["cash", "credit"]
    assert [item.financial_facts.total_amount for item in result.events] == [Decimal("200"), Decimal("450")]


def test_new_check_and_advance_advisory_are_not_executed_or_sent_to_backend_or_speech():
    source = "Can I take an order for 10 jars by Friday?"
    event = extracted(E.ORDER_FEASIBILITY, source, product_mention="jars", quantity="10",
                      deadline_wording="Friday", order_operation=O.NEW_FEASIBILITY_CHECK)
    product = ProductReference(reference_id="prod-private-id", display_name="Jars", aliases=("jars",))
    result, extractor = run(source, event, context(products=(product,)))
    assert result.events[0].backend_mapping_status == "adapter_required"
    assert extractor.backend_calls == 0
    assert extractor.speech_calls == 0
    assert len(extractor.calls) == 1
