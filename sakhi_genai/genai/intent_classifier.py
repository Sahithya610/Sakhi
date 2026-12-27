"""Intent classification through the shared structured extraction request."""

from sakhi_genai.genai.entity_extractor import EntityExtractor
from sakhi_genai.genai.output_schemas import Intent


class IntentClassifier:
    def __init__(self, extractor: EntityExtractor):
        self.extractor = extractor

    def classify(self, message: str) -> Intent:
        """Classify once; callers needing fields should use extract() directly."""
        return self.extractor.extract(message).intent
