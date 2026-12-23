"""Canonical language metadata shared by text, confirmation and voice flows.

Codes are BCP-47 locales. Provider support reflects the Sarvam REST models
currently configured here: Saaras v4 and Bulbul v3 (verified 2026-12-23).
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
        ("हाँ", "हां", "जी", "haan", "han", "ji", "yes", "confirm"), ("नहीं", "ना", "न", "nahi", "nahin", "no"),
        ("रद्द", "रोकें", "cancel", "stop", "radd"), ("सुधार", "बदलें", "correct", "change", "sudhaar", "badlein")),
    "ta": LanguageSpec("ta", "Tamil", "ta-IN", "ta-IN", "ta-IN", "ritu",
        ("ஆம்", "சரி", "aam", "sari", "yes", "confirm"), ("இல்லை", "வேண்டாம்", "illai", "vendam", "no"),
        ("ரத்து", "நிறுத்து", "rathu", "niruthu", "cancel", "stop"), ("திருத்து", "மாற்று", "thiruthu", "maattru", "correct", "change")),
    "kn": LanguageSpec("kn", "Kannada", "kn-IN", "kn-IN", "kn-IN", "neha",
        ("ಹೌದು", "ಸರಿ", "howdu", "sari", "yes", "confirm"), ("ಇಲ್ಲ", "ಬೇಡ", "illa", "beda", "no"),
        ("ರದ್ದು", "ನಿಲ್ಲಿಸಿ", "raddhu", "nillisi", "cancel", "stop"), ("ತಿದ್ದಿ", "ಬದಲಿಸಿ", "thiddi", "badalisi", "correct", "change")),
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

