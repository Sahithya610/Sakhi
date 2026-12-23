"""Plain LLM baseline with no Sakhi validation or confirmation gate."""

import json

from app.genai.output_schemas import ExtractionResult
from app.genai.validators import REQUIRED_FIELDS


BASELINE_INSTRUCTION = "Extract intent and explicitly stated business facts as JSON. Do not invent absent facts."


class PlainLLMBaseline:
    def __init__(self, llm_client):
        self.llm_client = llm_client

    def evaluate(self, text: str) -> dict:
        result = self.llm_client.generate_structured_response(
            prompt=text, response_schema=ExtractionResult,
            system_instruction=BASELINE_INSTRUCTION)
        missing = list(result.missing_information)
        missing.extend(name for name in REQUIRED_FIELDS.get(result.intent, ())
                       if getattr(result, name) is None and name not in missing)
        return {"intent": result.intent.value, "language": result.language.value,
                **{key: getattr(result, key) for key in ExtractionResult.model_fields if getattr(result, key) is not None},
                "missing": missing, "clarification_correct": bool(missing),
                # Baseline has no Python confirmation gate; report potential write risk,
                # not an actual write. Evaluation must never invoke a backend here.
                "write_executed": False}
