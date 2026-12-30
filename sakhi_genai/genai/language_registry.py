"""Canonical language metadata shared by text, confirmation and voice flows.

Speaker names here belong to the legacy Bulbul v3 adapter. The integrated
backend configures its Bulbul v4-flash persona separately.
"""

from dataclasses import dataclass
import unicodedata


@dataclass(frozen=True)
class LanguageSpec:
    key: str
    name: str
    locale: str
    stt_code: str
    tts_code: str
    tts_speaker: str
    affirmative: tuple[str, ...]
    negative: tuple[str, ...]
    cancel: tuple[str, ...]
    correction: tuple[str, ...]


LANGUAGES = {
    "te": LanguageSpec("te", "Telugu", "te-IN", "te-IN", "te-IN", "shubh",
        ("అవును", "సరే", "avunu", "sare", "yes", "confirm"), ("వద్దు", "కాదు", "vaddu", "kaadu", "no"),
        ("రద్దు", "ఆపు", "cancel", "stop", "raddhu", "aapu"), ("సరిచేయి", "మార్చు", "correct", "change", "saricheyi", "marchu")),
    "en": LanguageSpec("en", "English", "en-IN", "en-IN", "en-IN", "ishita",
        ("yes", "yeah", "y", "confirm", "record it"), ("no", "n", "don't record"),
        ("cancel", "stop"), ("correct", "change", "actually")),
    "hi": LanguageSpec("hi", "Hindi", "hi-IN", "hi-IN", "hi-IN", "priya",
        ("हाँ", "हां", "haan", "han", "हाँ दर्ज करें", "yes", "confirm"), ("नहीं", "ना", "न", "nahi", "nahin", "no"),
        ("रद्द", "रद्द करें", "रोकें", "cancel", "stop", "radd", "radd karo"), ("सुधार", "सुधारें", "बदलें", "correct", "change", "sudhaar", "badlein", "badlo")),
    "ta": LanguageSpec("ta", "Tamil", "ta-IN", "ta-IN", "ta-IN", "ritu",
        ("ஆம்", "சரி", "aam", "sari", "yes", "confirm"), ("இல்லை", "வேண்டாம்", "illai", "vendam", "no"),
        ("ரத்து", "நிறுத்து", "rathu", "niruthu", "cancel", "stop"), ("திருத்து", "மாற்று", "thiruthu", "maattru", "correct", "change")),
    "kn": LanguageSpec("kn", "Kannada", "kn-IN", "kn-IN", "kn-IN", "neha",
        ("ಹೌದು", "ಹೌದು ದಾಖಲಿಸಿ", "howdu", "houdu", "yes", "confirm"), ("ಇಲ್ಲ", "ಬೇಡ", "illa", "beda", "no"),
        ("ರದ್ದು", "ರದ್ದು ಮಾಡಿ", "ನಿಲ್ಲಿಸಿ", "raddu", "raddu madi", "raddhu", "nillisi", "cancel", "stop"), ("ತಿದ್ದಿ", "ಬದಲಿಸಿ", "thiddi", "tiddi", "badalisi", "correct", "change")),
    "ml": LanguageSpec("ml", "Malayalam", "ml-IN", "ml-IN", "ml-IN", "pooja",
        ("അതെ", "ശരി", "athe", "sheri", "yes", "confirm"), ("ഇല്ല", "വേണ്ട", "illa", "venda", "no"),
        ("റദ്ദാക്കുക", "നിർത്തുക", "raddakkuka", "cancel", "stop"), ("തിരുത്തുക", "മാറ്റുക", "thiruthuka", "maattuka", "correct", "change")),
    "mr": LanguageSpec("mr", "Marathi", "mr-IN", "mr-IN", "mr-IN", "ritu",
        ("हो", "होय", "होय", "ho", "hoy", "yes", "confirm"), ("नाही", "नको", "nahi", "nako", "no"),
        ("रद्द", "थांबा", "radda", "cancel", "stop"), ("दुरुस्त", "बदला", "durust", "badla", "correct", "change")),
    "bn": LanguageSpec("bn", "Bengali", "bn-IN", "bn-IN", "bn-IN", "roopa",
        ("হ্যাঁ", "ঠিক আছে", "hya", "thik ache", "yes", "confirm"), ("না", "চাই না", "na", "chai na", "no"),
        ("বাতিল", "থামুন", "batil", "cancel", "stop"), ("সংশোধন", "বদলান", "shongshodhon", "bodlan", "correct", "change")),
    "gu": LanguageSpec("gu", "Gujarati", "gu-IN", "gu-IN", "gu-IN", "priya",
        ("હા", "બરાબર", "haa", "barabar", "yes", "confirm"), ("ના", "નહીં", "naa", "nahi", "no"),
        ("રદ", "બંધ", "rad", "bandh", "cancel", "stop"), ("સુધારો", "બદલો", "sudhharo", "badlo", "correct", "change")),
    "or": LanguageSpec("or", "Odia", "od-IN", "od-IN", "od-IN", "ritu",
        ("ହଁ", "ଠିକ ଅଛି", "han", "thik achhi", "yes", "confirm"), ("ନାହିଁ", "ନା", "nahin", "na", "no"),
        ("ବାତିଲ", "ରୁହ", "batil", "cancel", "stop"), ("ସଂଶୋଧନ", "ବଦଳାନ୍ତୁ", "sanshodhan", "correct", "change")),
    "pa": LanguageSpec("pa", "Punjabi", "pa-IN", "pa-IN", "pa-IN", "roopa",
        ("ਹਾਂ", "ਠੀਕ ਹੈ", "haan", "theek hai", "yes", "confirm"), ("ਨਹੀਂ", "ਨਾ", "nahi", "na", "no"),
        ("ਰੱਦ", "ਰੋਕੋ", "radd", "cancel", "stop"), ("ਸੁਧਾਰੋ", "ਬਦਲੋ", "sudhharo", "badlo", "correct", "change")),
}


def canonical_language(value: str | None, *, default: str | None = None) -> str | None:
    """Accept a registry key or a provider BCP-47 locale; unknown stays unknown."""
    if value is None:
        return default
    normalized = value.strip().lower().replace("_", "-")
    for region in ("hi", "kn", "te"):
        if normalized in {f"{region}-en", f"{LANGUAGES[region].name.lower()}-english"}:
            return region
    if normalized in {"mixed", "code-mixed", "code_mixed"}:
        return "code_mixed"
    if normalized in LANGUAGES:
        return normalized
    for key, spec in LANGUAGES.items():
        if normalized in {spec.locale.lower(), spec.stt_code.lower(), spec.tts_code.lower()}:
            return key
    return None


def normalize_response(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).strip().casefold()
    return " ".join(value.rstrip(".!?।,;:॥").split())


NUMBER_WORDS = {
    "hi": {
        "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5, "छह": 6,
        "सात": 7, "आठ": 8, "नौ": 9, "दस": 10, "बीस": 20, "पचास": 50, "सौ": 100,
        "ek": 1, "do": 2, "teen": 3, "chaar": 4, "char": 4, "paanch": 5, "panch": 5,
        "chhe": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10, "bees": 20, "sau": 100,
    },
    "kn": {
        "ಒಂದು": 1, "ಎರಡು": 2, "ಮೂರು": 3, "ನಾಲ್ಕು": 4, "ಐದು": 5, "ಆರು": 6,
        "ಏಳು": 7, "ಎಂಟು": 8, "ಒಂಬತ್ತು": 9, "ಹತ್ತು": 10, "ಇಪ್ಪತ್ತು": 20,
        "ಐವತ್ತು": 50, "ನೂರು": 100, "ಐನೂರು": 500, "ಇನ್ನೂರು": 200,
        "ondu": 1, "eradu": 2, "mooru": 3, "naalku": 4, "aidu": 5, "aydu": 5,
        "aaru": 6, "elu": 7, "entu": 8, "ombattu": 9, "hattu": 10, "nooru": 100,
        "aivattu": 50, "aivaththu": 50, "ainooru": 500, "innooru": 200,
    },
}


def regional_number(phrase: str, language: str | None) -> int | None:
    key = canonical_language(language)
    words = NUMBER_WORDS.get(key, {})
    if phrase in words:
        return words[phrase]
    count, _, scale = phrase.partition(" ")
    if scale in {"hi": ("सौ", "sau"), "kn": ("ನೂರು", "nooru")}.get(key, ()):
        if 1 <= words.get(count, 0) <= 9:
            return words[count] * 100
    return None


def explicit_affirmative(message: str, language: str | None) -> bool:
    text = normalize_response(message)
    raw = unicodedata.normalize("NFKC", message).strip()
    if "?" in raw or raw.endswith(("..", ",", ";", ":")) or text in {
        "ಸರಿ", "sari", "சரி", "సరే", "sare", "जी", "ji", "ठीक है", "theek hai",
        "ঠিক আছে", "બરાબર", "ठीक आहे", "ਠੀਕ ਹੈ", "y",
    }:
        return False
    key = canonical_language(language)
    keys = ("te", "hi", "kn", "en") if key == "code_mixed" else (key or "en",)
    return any(text == normalize_response(word) for region in keys for word in LANGUAGES[region].affirmative)

