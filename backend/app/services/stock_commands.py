"""Small allowlist for direct owner instructions. Never execute a model prediction."""
from dataclasses import dataclass
from decimal import Decimal
import re

from app.services.extraction import count_key, normalize_product_name, normalize_unit
from sakhi_genai.genai.activity_provider import number_words


@dataclass(frozen=True)
class StockCommand:
    kind: str
    quantity: Decimal | None


# Match the whole turn. No deletion of negations, currency, alternatives or dates.
# Longer, conditional and multi-activity instructions keep the normal review path.
_FORMS = (
    ("stock_received", r"(?:please )?(?:add|put) (.+?)(?: (?:in|to|into) stock)?"),
    ("stock_received", r"(?:stock లో |స్టాక్‌లో |स्टॉक में |ಸ್ಟಾಕ್‌ಗೆ )?(.+?) (?:add చేయండి|యాడ్ చేయండి|జోడించండి|కలపండి|add cheyyandi|add karo|जोड़ें|जोड़ दो|जोड़ो|add ಮಾಡಿ|ಸೇರಿಸಿ|add maadi)"),
    ("production", r"(?:today )?i (?:made|produced) (.+?)(?: today)?"),
    ("production", r"(?:(?:నేను|मैंने|ನಾನು) )?(?:(?:ఈరోజు|ఈ రోజు|आज|ಇಂದು|ಇವತ್ತು|today) )?(.+?) (?:తయారు చేశాను|తయారు చేసాను|చేశాను|tayaru chesanu|बनाई|बनाईं|बनाए|बनाये|banaye|ತಯಾರಿಸಿದೆ|ಮಾಡಿದೆ|madide)"),
    ("opening_stock", r"i already have (.+)"),
    ("opening_stock", r"(?:నా దగ్గర ఇప్పటికే|నా దగ్గర ముందే|मेरे पास पहले से|ನನ್ನ ಬಳಿ ಈಗಾಗಲೇ) (.+?) (?:ఉన్నాయి|हैं|है|ಇವೆ)"),
    ("count", r"(?:i have|i only have|i already have) (.+?) (?:in total|left|remaining)"),
    ("count", r"(?:i have|నా దగ్గర|मेरे पास|ನನ್ನ ಬಳಿ) (.+?)(?: ఉన్నాయి| हैं| है| ಇವೆ)?"),
)


def matches_product(label, product):
    """An omitted product or unit-only count is safe only with one active product."""
    if not label:
        return True
    unit = normalize_unit(product.unit)
    if normalize_unit(label) == unit:
        return True
    if unit == "piece" and count_key(label) == count_key(product.name):
        return True
    name = normalize_product_name(product.name)
    return label.endswith(" " + name) and normalize_unit(label[:-len(name)].strip()) == unit


def stock_command(text, language, product):
    text = normalize_product_name(text)
    if len(text) > 240:
        return None
    text = re.sub(r"[.!।]$", "", text)
    query = re.fullmatch(r"how many (.+?) (?:are left|do i have)\??", text)
    if query and matches_product(query[1], product):
        return StockCommand("query", None)
    for kind, pattern in _FORMS:
        match = re.fullmatch(pattern, text)
        if not match:
            continue
        words = match[1].split()
        for end in range(min(len(words), 7), 0, -1):
            phrase = " ".join(words[:end])
            if re.fullmatch(r"\d{1,15}(?:\.\d{1,3})?", phrase):
                quantity = Decimal(phrase)
            else:
                number = number_words(phrase, language)
                if number is None:
                    continue
                quantity = Decimal(number)
            label = " ".join(words[end:])
            if kind == "stock_received":
                label = label.removeprefix("more ")
                if label == "more":
                    label = ""
            if not matches_product(label, product):
                continue
            if quantity == 0 and kind != "count":
                return None
            return StockCommand(kind, quantity)
    return None

