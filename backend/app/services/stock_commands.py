"""Whole-turn stock recognition. A match is evidence for review, never approval."""
from dataclasses import dataclass
from decimal import Decimal
import re

from app.services.extraction import count_key, normalize_product_name, normalize_unit
from sakhi_genai.genai.activity_provider import number_words


@dataclass(frozen=True)
class StockCommand:
    kind: str
    quantity: Decimal | None
    today: bool = False


# Match the whole turn. No deletion of negations, currency, alternatives or dates.
# Longer, conditional and multi-activity instructions keep the normal review path.
_STARTERS = {
    "opening_stock": ("i already had unrecorded stock", "నా దగ్గర ముందే ఉన్న స్టాక్ నమోదు చేయలేదు",
                      "मेरे पास पहले से माल था जो दर्ज नहीं हुआ", "ನನ್ನ ಬಳಿ ಮೊದಲೇ ಇದ್ದ ಸರಕು ದಾಖಲಾಗಿಲ್ಲ"),
    "production": ("i made more stock", "i produced", "నేను మరింత సరుకు తయారు చేశాను",
                   "मैंने और माल बनाया", "ನಾನು ಇನ್ನಷ್ಟು ಸರಕು ತಯಾರಿಸಿದೆ"),
    "stock_received": ("i received stock", "నాకు సరుకు అందింది", "मुझे माल मिला", "ನನಗೆ ಸರಕು ಬಂತು"),
}

_FORMS = (
    ("historical", r"(?:(?:yesterday|last week) i had|i had) (.+?)(?: yesterday| last week| before)?"),
    ("historical", r"(?:నిన్న నా దగ్గర|कल मेरे पास|ನಿನ್ನೆ ನನ್ನ ಬಳಿ) (.+?) (?:ఉన్నాయి|ఉండేవి|थे|था|थी|ಇತ್ತು|ಇದ್ದವು)"),
    ("more", r"(?:i have |i got |i already have )?(.+?) (?:more|extra|అదనంగా|और|ಹೆಚ್ಚು)"),
    ("more", r"(?:i have |i got )?([\d.]+) more (.+)"),
    ("stock_received", r"(?:today )?i (?:received|got delivery of) (.+?)(?: today)?"),
    ("stock_received", r"(?:(?:నాకు|मुझे|ನನಗೆ) )?(.+?) (?:వచ్చాయి|వచ్చింది|అందింది|అందాయి|मिले|मिला|मिली|ಬಂದವು|ಬಂತು|ಸಿಕ್ಕಿತು|vachayi|mile|bandide)"),
    ("stock_received", r"(?:please )?(?:add|put) (.+?)(?: (?:in|to|into) stock)?"),
    ("stock_received", r"(?:stock లో |స్టాక్‌లో |स्टॉक में |ಸ್ಟಾಕ್‌ಗೆ )?(.+?) (?:add చేయండి|యాడ్ చేయండి|జోడించండి|కలపండి|add cheyyandi|add karo|जोड़ें|जोड़ दो|जोड़ो|add ಮಾಡಿ|ಸೇರಿಸಿ|add maadi)"),
    ("production", r"(?:today )?i (?:made|produced) (.+?)(?: today)?"),
    ("production", r"(?:(?:నేను|मैंने|ನಾನು) )?(?:(?:ఈరోజు|ఈ రోజు|आज|ಇಂದು|ಇವತ್ತು|today) )?(.+?) (?:తయారు చేశాను|తయారు చేసాను|చేశాను|tayaru chesanu|बनाया|बनाई|बनाईं|बनाए|बनाये|banaya|banaye|ತಯಾರಿಸಿದೆ|ಮಾಡಿದೆ|madide)"),
    ("count", r"(?:i have|i only have|i already have|i counted|my total stock is) (.+?) (?:in total|total|left|remaining|right now|now)"),
    ("count", r"(.+?) (?:in total|total|మొత్తం|कुल|ಒಟ್ಟು)"),
    ("count", r"(?:i counted|my total stock is|i have a total of|total|మొత్తం|कुल|ಒಟ್ಟು) (.+)"),
    ("count", r"(?:నా దగ్గర మొత్తం|मेरे पास कुल|ನನ್ನ ಬಳಿ ಒಟ್ಟು) (.+?) (?:ఉన్నాయి|ఉంది|हैं|है|ಇವೆ|ಇದೆ)"),
    ("opening_stock", r"(?:i already have|naa daggara already|mere paas pehle se|nanna bali already) (.+?)(?: unnayi| hai| ide)?"),
    ("opening_stock", r"(?:నా దగ్గర ఇప్పటికే|నా దగ్గర ముందే|मेरे पास पहले से|ನನ್ನ ಬಳಿ ಈಗಾಗಲೇ) (.+?) (?:ఉన్నాయి|ఉంది|हैं|है|ಇವೆ|ಇದೆ)"),
    ("count", r"(?:i have|నా దగ్గర|मेरे पास|ನನ್ನ ಬಳಿ) (.+?)(?: ఉన్నాయి| ఉంది| हैं| है| ಇವೆ| ಇದೆ)?"),
)


def past_count_language(text):
    """Do not turn a past or uncertain snapshot into a count taken now."""
    return bool(re.search(
        r"(?:^|\s)(?:i had|there were|yesterday|last (?:week|month|night)|earlier|ago|"
        r"నిన్న|మొన్న|ఉండేవి|कल|परसों|पहले था|नहीं था|ನಿನ್ನೆ|ಇದ್ದವು|ninna|kal|ninne)(?:\s|[,.!।]|$)",
        normalize_product_name(text)))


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
    text = re.sub(r"(?<=\d)(?=kg\b|g\b|ml\b)", " ", text)
    for kind, phrases in _STARTERS.items():
        if text in phrases:
            return StockCommand(kind, None)
    query = re.fullmatch(r"how many (.+?) (?:are left|do i have)\??", text)
    if query and matches_product(query[1], product):
        return StockCommand("query", None)
    for kind, pattern in _FORMS:
        match = re.fullmatch(pattern, text)
        if not match:
            continue
        words = " ".join(match.groups()).split()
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
            if kind in ("stock_received", "production"):
                label = label.removeprefix("more ").removesuffix(" more")
                if label == "more":
                    label = ""
            if not matches_product(label, product):
                continue
            if quantity == 0 and kind not in ("count", "historical"):
                return None
            today = any(word in text.split() for word in ("today", "ఈరోజు", "आज", "ಇಂದು", "ಇವತ್ತು")) or "ఈ రోజు" in text
            return StockCommand(kind, quantity, today)
    return None

