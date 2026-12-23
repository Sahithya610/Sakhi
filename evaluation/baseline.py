"""Plain LLM baseline with no Sakhi validation or confirmation gate."""

import json

from sakhi_genai.genai.output_schemas import ExtractionResult


BASELINE_INSTRUCTION = "Extract intent and explicitly stated business facts as JSON. Do not invent absent facts."


class PlainLLMBaseline:
    def __init__(self, llm_client):
        self.llm_client = llm_client

    def extract(self, text: str) -> ExtractionResult:
        return self.llm_client.generate_structured_response(
            prompt=text, response_schema=ExtractionResult,
            system_instruction=BASELINE_INSTRUCTION)

    @staticmethod
    def project(result: ExtractionResult) -> dict:
        # This arm reports only the LLM's structured extraction. It deliberately
        # does not apply Sakhi's deterministic required-field validator.
        missing = list(result.missing_information)
        missing.extend(item for item in result.ambiguities if item not in missing)
        return {"intent": result.intent.value, "language": result.language.value,
                **{key: getattr(result, key) for key in ExtractionResult.model_fields if getattr(result, key) is not None},
                "missing": missing, "clarification_correct": bool(missing),
                "write_executed": False, "tool_execution_observed": False}

    def evaluate(self, text: str) -> dict:
        return self.project(self.extract(text))
