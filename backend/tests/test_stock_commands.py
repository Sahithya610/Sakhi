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


def test_stock_units():
    assert stock_command("Put 20 more pieces in stock.", "en-IN", PRODUCT).quantity == 20
    assert not stock_command("Add 5 pieces", "en-IN", SimpleNamespace(name="Rice", unit="kg"))

