"""No-network smoke test against the real backend context and output schema."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

from app.schemas.extraction import ActivityBatch
from app.services.conversation import ExtractionContext, ProductInfo
from sakhi_genai.genai.activity_provider import (
    ActivityExtractionProvider,
    FlatActivityExtractionProvider,
)
from sakhi_genai.genai.config import Settings
from sakhi_genai.genai.llm_client import LLMClient


class MockModels:
    async def generate_content(self, **kwargs):
        source = "I sold 12 Pickle jars at 130 rupees each in cash today."
        activity = {
            "intent": "sale",
            "product_name": "Pickle",
            "unit": "jar",
            "quantity": "12",
            "unit_price": "130.00",
            "payment": "cash",
            "stated_total": None,
            "paid": None,
            "outstanding": None,
            "date_reference": "today",
            "apparently_current": None,
            "reference": None,
            "unresolved": None,
            "evidence": source,
        }
        schema = kwargs["config"].response_json_schema
        if "FlatProviderActivity" in schema.get("$defs", {}):
            payload = {
                "disposition": "activity_batch",
                "language": "en-IN",
                "activities": [activity],
            }
        else:
            payload = {
                "disposition": "activity_batch",
                "batch": {
                    "language": "en-IN",
                    "activities": [{
                        key: value for key, value in activity.items()
                        if key not in {"apparently_current", "reference", "unresolved"}
                    }],
                },
            }
        return SimpleNamespace(text=json.dumps(payload, ensure_ascii=False))


async def main() -> None:
    sdk = SimpleNamespace(models=MockModels())
    # This is the real constructor signature with the official SDK client
    # dependency injected; no credential or live request is used.
    llm_client = LLMClient(Settings("smoke-only"), client=SimpleNamespace(aio=sdk))
    context = ExtractionContext(
        original_text="I sold 12 Pickle jars at 130 rupees each in cash today.",
        preferred_language="en-IN",
        reference_time=datetime.now(UTC),
        timezone="Asia/Kolkata",
        products=(ProductInfo(name="Pickle", unit="jar"),),
        pending=None,
    )
    for provider_type in (ActivityExtractionProvider, FlatActivityExtractionProvider):
        provider = provider_type(llm_client, async_client=sdk)
        result = await provider.extract(context)
        assert isinstance(result, ActivityBatch)
        assert result.activities[0].intent == "sale"
        assert result.activities[0].quantity == Decimal("12")
        print(f"{provider_type.__name__} smoke passed against real backend context/schema; Gemini was mocked.")


if __name__ == "__main__":
    asyncio.run(main())
