"""Normalize a validated batch using only the locked business and utterance context."""
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Callable
import unicodedata
from uuid import UUID

from app.core.temporal import upper_bound, zone_for
from app.schemas.common import calendar_input
from app.schemas.events import DraftFields, ExtractedDraft, ExtractionResult
from app.schemas.extraction import (
    ActivityBatch, AdapterResult, MoneyActivity, OperationProposal, ProductMention, SaleActivity,
)
from app.services.financial import SaleInput, calculate_sale
from app.services.ledger import LedgerError

if TYPE_CHECKING:
    from app.models import Product, Utterance
    from app.services.transactions import LedgerService

SALES = {"cash": "cash_sale", "credit": "credit_sale"}

# Explicit lexical aliases only. These keys are comparison labels, not unit
# conversions: gram/kilogram and jar/bottle remain distinct.
UNIT_ALIASES = {
    "jar": "jar", "jars": "jar",
    "bottle": "bottle", "bottles": "bottle",
    "packet": "packet", "packets": "packet",
    "piece": "piece", "pieces": "piece", "pcs": "piece",
    "पीस": "piece", "ಪೀಸ್": "piece", "పీసులు": "piece",
    "kilogram": "kilogram", "kilograms": "kilogram", "kg": "kilogram",
    "కిలో": "kilogram", "కిలోలు": "kilogram", "కిలోగ్రాము": "kilogram",
    "కిలోగ్రాములు": "kilogram", "किलोग्राम": "kilogram", "ಕಿಲೋಗ್ರಾಂ": "kilogram",
    "gram": "gram", "grams": "gram", "g": "gram",
    "litre": "litre", "litres": "litre", "liter": "litre", "liters": "litre",
    "जार": "jar", "जारों": "jar", "ಜಾರ್": "jar", "ಜಾರ್‌ಗಳು": "jar", "ಜಾರ್ಗಳು": "jar",
    "बोतल": "bottle", "बोतलें": "bottle", "ಬಾಟಲಿ": "bottle", "ಬಾಟಲಿಗಳು": "bottle",
    "पैकेट": "packet", "ಪ್ಯಾಕೆಟ್": "packet", "किलो": "kilogram", "ಕಿಲೋ": "kilogram",
    "ग्राम": "gram", "ಗ್ರಾಂ": "gram", "लीटर": "litre", "ಲೀಟರ್": "litre",
    # Explicit Telugu forms observed in the synthetic MVP extraction data.
    "జార్": "jar", "జార్లు": "jar", "జార్లను": "jar",
    "సీసా": "bottle", "సీసాలు": "bottle",
}


def _normalized_label(value: str) -> str:
    """NFC, case-folded text with surrounding and repeated whitespace removed."""
    folded = " ".join(unicodedata.normalize("NFC", value).split()).casefold()
    return unicodedata.normalize("NFC", folded)


def normalize_product_name(value: str) -> str:
    """Exact product-name comparison; no aliases, token dropping, or fuzzy match."""
    return _normalized_label(value)


def normalize_unit(value: str) -> str:
    """Map explicit unit spelling to a comparison key, never a quantity conversion."""
    normalized = _normalized_label(value)
    return UNIT_ALIASES.get(normalized, normalized)


RELATIVE_DAYS = {"today": 0, "yesterday": 1, "day before yesterday": 2,
                 "आज": 0, "aaj": 0, "बीता कल": 1, "बीते कल": 1, "beeta kal": 1,
                 "ಇಂದು": 0, "ಇವತ್ತು": 0, "indu": 0, "ivattu": 0, "ivaththu": 0,
                 "ನಿನ್ನೆ": 1, "ninne": 1, "ಮೊನ್ನೆ": 2, "monne": 2,
                 "ఈ రోజు": 0, "ఈరోజు": 0, "నేడు": 0, "eeroju": 0, "నిన్న": 1, "ninna": 1, "మొన్న": 2}


def submit_activities(ledger: "LedgerService", utterance_id: UUID, batch: ActivityBatch | dict, *,
                      timezone_name: str, reauthorize: Callable[[], None] | None = None) -> AdapterResult:
    """The utterance ID and captured timezone must come from the trusted caller."""
    if isinstance(batch, ActivityBatch):
        batch = batch.model_dump(exclude_unset=True)
    validated = ActivityBatch.model_validate(batch)
    drafts = ledger.submit_extraction(utterance_id, validated, timezone_name=timezone_name,
                                      reauthorize=reauthorize)
    return AdapterResult(utterance_id=utterance_id, drafts=drafts,
                         proposals=[a for a in validated.activities if isinstance(a, OperationProposal)])


def resolve_time(reference: str | None, captured_at: datetime, zone_name: str) -> date | None:
    zone = zone_for(zone_name)
    if captured_at.utcoffset() is None:
        raise ValueError("An aware utterance timestamp is required")
    if not reference:
        return None
    try:
        today = captured_at.astimezone(zone).date()
        key = reference.strip().casefold()
        when = (today - timedelta(days=RELATIVE_DAYS[key]) if key in RELATIVE_DAYS
                else calendar_input(reference))
        bound = upper_bound(when, zone_name)
        if isinstance(when, datetime):
            return when if bound <= captured_at else None
        return when if when <= today else None
    except (ValueError, OverflowError):
        return None


# Only explicitly equivalent count nouns. Never strip a qualifier such as Pattu.
_COUNT_NAMES = {
    normalize_product_name(word): "saree" for word in (
        "saree", "sarees", "sari", "saris", "చీర", "చీరలు", "చీరలను", "cheera", "cheeralu",
        "साड़ी", "साड़ियाँ", "साड़ियां", "साडी", "saadi", "saadiyan", "ಸೀರೆ", "ಸೀರೆಗಳು",
        "ಸೀರೆಗಳನ್ನು", "seere", "seeregalu",
    )
}


def count_key(label):
    prefix, _, noun = normalize_product_name(label).rpartition(" ")
    return (prefix, _COUNT_NAMES.get(noun, noun))


def compatible_count(product, unit):
    """Preserve a number while the founder chooses among piece-counted products."""
    if unit and normalize_unit(unit) == normalize_unit(product.unit):
        return True
    if normalize_unit(product.unit) != "piece":
        return False
    if not unit:
        return True
    prefix, noun = count_key(unit)
    return count_key(product.name) == (prefix, noun) or (
        not prefix and noun == "saree" and count_key(product.name)[1] == noun)


def compatible_unit(product, name, unit):
    registered = normalize_unit(product.unit)
    if unit and normalize_unit(unit) == registered:
        return True
    return bool(registered == "piece" and name and count_key(name) == count_key(product.name)
                and compatible_count(product, unit))


UNIT_CLARIFICATION = "Confirm the product and quantity in its registered unit"


def resolve_product(activity, products, issues):
    name = normalize_product_name(activity.product_name or "")
    unit = normalize_unit(activity.unit or "")
    if not name and unit in _COUNT_NAMES:
        name = unit
    matches = [p for p in products if p.is_active and (
        normalize_product_name(p.name) == name or (
            normalize_unit(p.unit) == "piece" and count_key(p.name) == count_key(name)))]
    if not name or len(matches) != 1:
        issues.append("Select the matching active product and check its unit")
        return None
    product = matches[0]
    if not compatible_unit(product, name, unit):
        issues.append(UNIT_CLARIFICATION)
        return None
    return product.id


def original_sale(activity: SaleActivity):
    facts = activity.model_dump(include=set(SaleInput.model_fields), exclude_unset=True)
    return calculate_sale(facts)


def prepare_batch(batch: ActivityBatch, utterance: "Utterance", products: list["Product"],
                  zone_name: str) -> tuple[ExtractionResult, list[dict]]:
    drafts, origins = [], []
    for index, activity in enumerate(batch.activities):
        if isinstance(activity, OperationProposal):
            continue
        issues = list(activity.unresolved)
        when = resolve_time(activity.date_reference, utterance.created_at, zone_name)
        if when is None:
            issues.append("Clarify the activity date or supply an exact time with offset")
        kind = activity.intent
        amount = product_id = quantity = mention = received = None
        required = []
        conflicts = []
        origin = {"index": index, "language": batch.language,
                  "reference_time": utterance.created_at.isoformat(),
                  "activity": activity.model_dump(mode="json", exclude_unset=True)}
        evidence = activity.evidence
        amount_evidence = evidence
        if isinstance(activity, ProductMention):
            mention = activity.product_name
            product_id = resolve_product(activity, products, issues)
            quantity = activity.quantity
            if product_id is not None:
                mention = next(p.name for p in products if p.id == product_id)
            elif UNIT_CLARIFICATION in issues or not any(
                    p.is_active and compatible_count(p, activity.unit) for p in products):
                # A count awaiting a product is useful. Never convert incompatible units.
                quantity = None
        if isinstance(activity, SaleActivity):
            result = original_sale(activity)
            origin["calculation"] = result.model_dump(mode="json")
            kind = SALES.get(activity.payment)
            amount = result.proposed_total
            if result.status == "missing_information":
                amount = activity.stated_total if activity.stated_total is not None else result.derived_total
            conflicts = result.contradictions
            explicit_full = (result.settlement in ("cash", "credit") and result.settlement == activity.payment)
            if (activity.payment == "partial" or (activity.paid is not None and not explicit_full)
                    or "received" in result.missing_fields):
                received = activity.paid
                kind = "cash_sale" if result.settlement == "cash" else "credit_sale"
                if received is None:
                    required.append("received")
                if amount is None:
                    amount = activity.stated_total if activity.stated_total is not None else result.derived_total
                if amount is None and result.total_source == "paid_plus_outstanding":
                    amount = received + activity.outstanding
            if "payment" in result.missing_fields:
                issues.append("Clarify whether the customer paid in full, paid part or bought on credit")
            if result.invalid_fields:
                issues.append("Correct the out-of-range financial values")
            if result.derived_total is not None:
                stated = activity.stated_total if activity.stated_total is not None else "not supplied"
                amount_evidence = (f"Quantity {activity.quantity} × unit price {activity.unit_price}, "
                                   f"calculated {result.derived_total}, stated {stated}, "
                                   f"rounded to paise: {result.rounded}")
        elif isinstance(activity, MoneyActivity):
            amount = activity.stated_total
        elif kind == "opening_inventory":
            kind = "opening_stock"

        fields = DraftFields(event_type=kind, occurred_at=when, product_id=product_id,
                             quantity=quantity, amount=amount, received=received)
        sources = {
            field: {"state": "estimated" if value is not None else "unknown",
                    "evidence": amount_evidence if field == "amount" else evidence}
            for field, value in fields.model_dump(exclude_unset=True).items()
        }
        drafts.append(ExtractedDraft(fields=fields, provenance=sources, product_name=mention, missing_fields=required,
                                     ambiguities=issues, contradictions=conflicts))
        origins.append(origin)
    return ExtractionResult(utterance_id=utterance.id, drafts=drafts), origins


def reviewed_sale(origin, fields):
    """Recheck edited values against immutable price and settlement evidence."""
    activity = SaleActivity.model_validate(origin["activity"])
    payment = next((p for p, kind in SALES.items() if kind == fields.event_type), None)
    if fields.received is not None:
        payment = "partial" if fields.amount and 0 < fields.received < fields.amount else payment
        if not origin.get("receipt_corrected") and activity.payment in ("cash", "credit"):
            payment = activity.payment
    return calculate_sale(dict(quantity=fields.quantity, unit_price=activity.unit_price,
                               stated_total=fields.amount, payment=payment,
                               paid=fields.received if fields.received is not None else activity.paid,
                               outstanding=None if origin.get("receipt_corrected") else activity.outstanding))


def check_posting(draft, fields):
    if "received" in draft.payload.get("missing_fields", []) or draft.payload.get("contradictions"):
        raise LedgerError(409, "financial_review", "Confirm the amount received")
    if fields.received is not None:
        expected = "cash_sale" if fields.received == fields.amount else "credit_sale"
        if (fields.event_type != expected or fields.amount is None or fields.received > fields.amount
                or fields.related_event_id or fields.order_id or fields.reverses_id):
            raise LedgerError(409, "financial_review", "Review the sale and amount received")
    origin = draft.provenance.get("adapter")
    if not origin:
        return
    if origin["activity"].get("unresolved"):
        raise LedgerError(409, "unresolved_activity", "Clarify the extraction before posting")
    if "calculation" in origin:
        if origin["calculation"]["unsupported_partial"] and fields.received is None:
            raise LedgerError(409, "financial_review", "Review the original receipt before recording")
        if fields.event_type not in SALES.values():
            raise LedgerError(409, "financial_review", "Review the sale type")
        result = reviewed_sale(origin, fields)
        if result.status != "ready_for_review" or result.proposed_total != fields.amount:
            raise LedgerError(409, "financial_review", "Correct the sale and review the total")
