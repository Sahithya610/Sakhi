from types import SimpleNamespace

import pytest

from app.services.stock_commands import stock_command


PRODUCT = SimpleNamespace(name="Saree", unit="pieces")


@pytest.mark.parametrize("language,text", [
    ("en-IN", "Add five sarees."), ("te-IN", "ఐదు చీరలు జోడించండి"),
    ("te-en", "ఐదు sarees add చేయండి"), ("hi-IN", "पाँच साड़ियाँ जोड़ें"),
    ("hi-en", "पाँच sarees add karo"), ("kn-IN", "ಐದು ಸೀರೆಗಳನ್ನು ಸೇರಿಸಿ"),
    ("kn-en", "ಐದು sarees add ಮಾಡಿ"), ("en-IN", "Add 5"),
])
def test_quick_stock(language, text):
    result = stock_command(text, language, PRODUCT)
    assert result and result.quantity == 5 and result.kind == "stock_received"


@pytest.mark.parametrize("text", ["Add 0 sarees", "add -1", "Add 5 or 6 sarees", "Add 5?", "Do not add 5",
                                  "Add 5 pattu sarees", "Add 5 sarees for cash", "Add 5 kg", "Add 5 and sell 2",
                                  "Add 5 yesterday", "I made 5 rupees today", "Add 5.0001 sarees", "add 2 3"])
def test_review_required(text):
    assert stock_command(text, "en-IN", PRODUCT) is None


@pytest.mark.parametrize("text,kind", [
    ("I made more stock", "production"), ("నాకు సరుకు అందింది", "stock_received"),
    ("मेरे पास पहले से माल था जो दर्ज नहीं हुआ", "opening_stock"),
    ("ನಾನು ಇನ್ನಷ್ಟು ಸರಕು ತಯಾರಿಸಿದೆ", "production"),
])
def test_stock_starters_do_not_invent_a_quantity(text, kind):
    command = stock_command(text, "en-IN", PRODUCT)
    assert command.kind == kind and command.quantity is None


def test_stock_units():
    assert stock_command("Put 20 more pieces in stock.", "en-IN", PRODUCT).quantity == 20
    assert not stock_command("Add 5 pieces", "en-IN", SimpleNamespace(name="Rice", unit="kg"))


@pytest.mark.parametrize("language,text,kind", [
    ("en-IN", "I already have 8 kg", "opening_stock"),
    ("en-IN", "8kg in total", "count"),
    ("te-IN", "నా దగ్గర ఇప్పటికే 8 కిలోలు ఉన్నాయి", "opening_stock"),
    ("hi-IN", "मेरे पास पहले से 8 किलो है", "opening_stock"),
    ("kn-IN", "ನನ್ನ ಬಳಿ ಈಗಾಗಲೇ 8 ಕಿಲೋ ಇದೆ", "opening_stock"),
    ("hi-en", "मेरे पास कुल 8 kg है", "count"),
    ("te-en", "నా దగ్గర మొత్తం 8 kg ఉన్నాయి", "count"),
    ("kn-en", "ನನ್ನ ಬಳಿ ಒಟ್ಟು 8 kg ಇದೆ", "count"),
    ("en-IN", "I have 8 kg more", "more"),
    ("en-IN", "I made 8 kg today", "production"),
    ("en-IN", "I received 8 kg", "stock_received"),
    ("en-IN", "Yesterday I had 8 kg", "historical"),
    ("hi-IN", "कल मेरे पास 8 किलो था", "historical"),
])
def test_stock_meaning(language, text, kind):
    command = stock_command(text, language, SimpleNamespace(name="Rice", unit="kg"))
    assert command and command.kind == kind and command.quantity == 8

