"""Structured, non-executing extraction of Sakhi business messages."""

from sakhi_genai.genai.llm_client import LLMClient
from sakhi_genai.genai.ledger_extraction import LedgerExtractionEnvelope
from sakhi_genai.genai.output_schemas import ExtractionResult
from sakhi_genai.genai.prompts import (
    LEDGER_EXTRACTION_SYSTEM_INSTRUCTION,
    SAKHI_EXTRACTION_SYSTEM_INSTRUCTION,
    extraction_prompt,
    ledger_extraction_prompt,
)


class EntityExtractor:
    def __init__(self, llm_client: LLMClient):
        self.llm_client = llm_client

    def extract(self, message: str, *, preferred_language: str | None = None) -> ExtractionResult:
        if not isinstance(message, str) or not message.strip():
            raise ValueError("message must be a non-empty string")
        result = self.llm_client.generate_structured_response(
            prompt=extraction_prompt(message, preferred_language),
            response_schema=ExtractionResult,
            system_instruction=SAKHI_EXTRACTION_SYSTEM_INSTRUCTION,
        )
        # The exact source is authoritative for provenance. Structured output
        # may quote fields, but it must not rewrite this transcript.
        return result.model_copy(update={"original_utterance": message})

    def extract_events(
        self, message: str, *, preferred_language: str | None = None
    ) -> LedgerExtractionEnvelope:
        """Extract all independent events in one native structured request."""
        if not isinstance(message, str) or not message.strip():
            raise ValueError("message must be a non-empty string")
        return self.llm_client.generate_structured_response(
            prompt=ledger_extraction_prompt(message, preferred_language),
            response_schema=LedgerExtractionEnvelope,
            system_instruction=LEDGER_EXTRACTION_SYSTEM_INSTRUCTION,
        )
