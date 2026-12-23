"""Structured, non-executing extraction of Sakhi business messages."""

from app.genai.llm_client import LLMClient
from app.genai.output_schemas import ExtractionResult
from app.genai.prompts import SAKHI_EXTRACTION_SYSTEM_INSTRUCTION, extraction_prompt


class EntityExtractor:
    def __init__(self, llm_client: LLMClient):
        self.llm_client = llm_client

    def extract(self, message: str) -> ExtractionResult:
        if not isinstance(message, str) or not message.strip():
            raise ValueError("message must be a non-empty string")
        return self.llm_client.generate_structured_response(
            prompt=extraction_prompt(message),
            response_schema=ExtractionResult,
            system_instruction=SAKHI_EXTRACTION_SYSTEM_INSTRUCTION,
        )
