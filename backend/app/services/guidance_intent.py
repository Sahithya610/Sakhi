"""Conservative shortcuts for clear guidance turns. Mixed or detailed turns go to extraction."""
import re

from app.schemas.extraction import ActivityBatch, OperationProposal
from app.services.business_queries import ALL, LAST_MONTH, LAST_WEEK, THIS_MONTH, THIS_WEEK
from app.services.extraction import RELATIVE_DAYS


TOPICS = {
    "profit": r"profit|margin|లాభ|मुनाफ|लाभ|ಲಾಭ",
    "credit": r"udhaa?r|debt|receivable|బాకీ|అరువు|उधार|ಬಾಕಿ|ಸಾಲ",
    "costs": r"expense|spending|costs?|ఖర్చ|खर्च|ಖರ್ಚ",
    "waste": r"waste|spoil|wastage|వృథా|बर्बादी|ವ್ಯರ್ಥ",
    "plan": r"batch|production|planning|orders?|\bplan\b|బ్యాచ్|उत्पादन|ಬ್ಯಾಚ್",
    "stock": r"stock|inventory|స్టాక్|నిల్వ|स्टॉक|ಸ್ಟಾಕ್",
    "sales": r"\bsales?\b|\bsell\b|అమ్మక|बिक्री|ಮಾರಾಟ",
    "cash": r"cash|money|నగదు|డబ్బు|पैसे|नकद|ಹಣ",
}
GOAL = re.compile(
    r"improv|grow|boost|increase|manage|reduce|cut down|focus|advice|tips|better|sell more|"
    r"running out|cash .*low|afford|help me plan|how (?:is|am) .+ doing|did i sell more|compare|"
    r"penchali|tagginchali|మెరుగ|పెంచ|తగ్గించ|बढ़ा|सुधार|घटा|कम कर|ಸುಧಾರ|ಹೆಚ್ಚಿ|ಕಡಿಮೆ|badha|sudhar|hecchi"
)
CHOICES = {
    "performance": {"నా వ్యాపారం ఎలా సాగుతోంది", "मेरा कारोबार कैसा चल रहा है", "ನನ್ನ ವ್ಯಾಪಾರ ಹೇಗೆ ನಡೆಯುತ್ತಿದೆ"},
    "plan": {"తదుపరి బ్యాచ్ కోసం ప్రణాళిక కావాలి", "अगला बैच बनाने में मदद करें", "ಮುಂದಿನ ಬ್ಯಾಚ್ ಯೋಜಿಸಲು ಸಹಾಯ ಮಾಡಿ"},
    "cash": {"पैसे का बेहतर हिसाब रखें", "ನನ್ನ ಹಣವನ್ನು ಉತ್ತಮವಾಗಿ ನಿರ್ವಹಿಸಿ"},
    "stock": {"स्टॉक बेहतर संभालें", "ಸ್ಟಾಕ್ ಉತ್ತಮವಾಗಿ ನಿರ್ವಹಿಸಿ"},
    "credit": {"बकाया उधार बेहतर संभालें", "ಬಾಕಿಯನ್ನು ಉತ್ತಮವಾಗಿ ನಿರ್ವಹಿಸಿ"},
}
_periods = ALL | LAST_MONTH | LAST_WEEK | THIS_MONTH | THIS_WEEK | set(RELATIVE_DAYS)
PERIOD = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(_periods, key=len, reverse=True))) + r")(?!\w)")
MORE = {"how do i improve that", "how can i improve that", "tell me more", "what should i do next",
        "then what", "ఇంకా చెప్పండి", "और बताइए", "ಇನ್ನಷ್ಟು ಹೇಳಿ"}


def guidance_turn(context, previous):
    source = context.original_text
    text = " ".join(source.casefold().strip(" .!?।").split())
    if context.pending or len(text) > 180 or re.search(
        r"\d|[₹;!?।.]|अभी बेचा|बेचा|खर्च किया|అమ్మాను|ಮಾರಿದೆ|\b(?:sold|paid|spent|received|made|gave|bought|record|add|cancel|confirm|"
        r"damaged|produced|yesterday morning|customer named|except|excluding|for my|and i)\b", text
    ):
        return None
    prior = len(previous) == 1 and previous[0].intent.startswith("guide_")
    choice = next((key for key, labels in CHOICES.items() if text in labels), None)
    if not choice and ("," in text or re.search(r"\b(?:orders? for|customer|except|excluding|sales of|sales for|"
                                                r"increase stock|reduce stock|increase inventory)\b", text)):
        return None
    times = PERIOD.findall(text)
    ref = times[0] if len(times) == 1 else None
    remaining = PERIOD.sub("", text)
    if len(times) > 1 or re.search(
        r"\b(?:ago|since|from|before|after|recently|year|tomorrow|during|between|last|previous|kal|"
        r"january|february|march|april|may|june|july|august|september|october|november|december)\b|कल", remaining
    ):
        return None
    topic = next((key for key, pattern in TOPICS.items() if re.search(pattern, text)), None)
    if choice:
        topic = choice
    elif text in MORE:
        topic = "more"
    elif prior and ref and text in {ref, "what about " + ref, "how about " + ref}:
        return ActivityBatch(language=context.preferred_language, activities=[
            OperationProposal(intent="period_query", date_reference=ref, evidence=source)])
    elif text in {"all of them", "overall", "overall performance", "అన్నీ", "सभी", "ಎಲ್ಲವೂ"} and prior:
        topic = "performance"
    elif prior and text in {"sales", "stock", "expenses", "waste", "cash", "money", "udhaar", "profit",
                            "అమ్మకాలు", "బాకీ", "నిల్వ", "ఖర్చులు", "बिक्री", "उधार", "स्टॉक", "खर्च",
                            "ಮಾರಾಟ", "ಬಾಕಿ", "ಸ್ಟಾಕ್", "ಖರ್ಚು"}:
        pass
    elif text in {"improve my business", "నా వ్యాపారాన్ని మెరుగుపరచాలి", "मेरा कारोबार सुधारें", "ನನ್ನ ವ್ಯಾಪಾರ ಸುಧಾರಿಸಿ"}:
        topic = "goal"
    elif not GOAL.search(text):
        return None
    elif "compare" in text or "doing better" in text or "did i sell more" in text:
        topic = "performance"
    elif topic is None:
        if not re.search(r"business|performance|focus|doing|performing|వ్యాపార|व्यापार|कारोबार|ವ್ಯಾಪಾರ|vyapar", text):
            return None
        topic = "performance" if re.search(r"focus|doing|performing", text) else "goal"
    if not topic:
        return None
    return ActivityBatch(language=context.preferred_language, activities=[
        OperationProposal(intent=f"guide_{topic}_query", date_reference=ref, evidence=source)])
