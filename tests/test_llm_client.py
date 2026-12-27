from types import SimpleNamespace

import pytest
from google.genai import errors
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from sakhi_genai.genai.config import Settings
from sakhi_genai.genai.llm_client import (
    LLMClient,
    LLMClientError,
    _gemini_developer_json_schema,
)
from sakhi_genai.genai.output_schemas import ExtractionResult, Intent, Language


class Result(BaseModel):
    answer: str


class StrictNested(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str
    values: list[int]


class StrictEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nested: StrictNested
    provenance: dict[str, str] = Field(default_factory=dict)


class FakeModels:
    def __init__(self, outcomes):
        self.outcomes = iter(outcomes)
        self.calls = 0
        self.configs = []

    def generate_content(self, **kwargs):
        self.calls += 1
        self.configs.append(kwargs.get("config"))
        item = next(self.outcomes)
        if isinstance(item, Exception):
            raise item
        return SimpleNamespace(text=item)


class FakeClient:
    def __init__(self, outcomes):
        self.models = FakeModels(outcomes)


def settings(retries=2):
    return Settings("key", llm_max_retries=retries)


def test_text_success():
    assert LLMClient(settings(), FakeClient(["hello"])).generate_response("hi") == "hello"


def test_structured_success_and_invalid():
    client = LLMClient(settings(), FakeClient(['{"answer":"yes"}']))
    assert client.generate_structured_response("q", Result) == Result(answer="yes")
    with pytest.raises(LLMClientError, match="malformed"):
        LLMClient(settings(), FakeClient(['{"bad":1}'])).generate_structured_response("q", Result)


def test_retries_then_succeeds(monkeypatch):
    monkeypatch.setattr("sakhi_genai.genai.llm_client.time.sleep", lambda _: None)
    monkeypatch.setattr("sakhi_genai.genai.llm_client.random.uniform", lambda low, high: 0)
    transient = errors.APIError(503, {"message": "temporary"})
    fake = FakeClient([transient, "ok"])
    assert LLMClient(settings(), fake).generate_response("q") == "ok"
    assert fake.models.calls == 2


def test_retry_exhaustion(monkeypatch):
    monkeypatch.setattr("sakhi_genai.genai.llm_client.time.sleep", lambda _: None)
    monkeypatch.setattr("sakhi_genai.genai.llm_client.random.uniform", lambda low, high: 0)
    fake = FakeClient([errors.APIError(429, {"message": "busy"})] * 3)
    with pytest.raises(LLMClientError, match="after the configured retries"):
        LLMClient(settings(), fake).generate_response("q")
    assert fake.models.calls == 3


def test_permanent_failure_does_not_retry():
    fake = FakeClient([errors.APIError(401, {"message": "denied"})] * 2)
    with pytest.raises(LLMClientError, match="rejected"):
        LLMClient(settings(), fake).generate_response("q")
    assert fake.models.calls == 1


def test_timeout_is_retried_once_and_reports_each_request_latency(monkeypatch):
    sleeps, events = [], []
    monkeypatch.setattr("sakhi_genai.genai.llm_client.time.sleep", sleeps.append)
    monkeypatch.setattr("sakhi_genai.genai.llm_client.random.uniform", lambda low, high: 0)
    fake = FakeClient([TimeoutError("late"), "ok"])
    client = LLMClient(settings(retries=1), fake)
    with client.request_telemetry(events.append, request_context={"case_id":"x", "stage":"sakhi"}):
        assert client.generate_response("q") == "ok"
    assert fake.models.calls == 2
    assert sleeps == [1]
    started = [event for event in events if event["event"] == "request_started"]
    finished = [event for event in events if event["event"] == "request_succeeded"]
    retried = [event for event in events if event["event"] == "request_retry"]
    assert len(started) == 2 and len(finished) == 1 and len(retried) == 1
    assert all(event["case_id"] == "x" and event["stage"] == "sakhi" for event in events)
    assert finished[0]["elapsed_ms"] >= 0


def test_retry_exhaustion_does_not_sleep_after_last_attempt(monkeypatch):
    sleeps = []
    monkeypatch.setattr("sakhi_genai.genai.llm_client.time.sleep", sleeps.append)
    monkeypatch.setattr("sakhi_genai.genai.llm_client.random.uniform", lambda low, high: 0)
    fake = FakeClient([TimeoutError("late"), TimeoutError("late")])
    with pytest.raises(LLMClientError, match="after the configured retries"):
        LLMClient(settings(retries=1), fake).generate_response("q")
    assert fake.models.calls == 2
    assert sleeps == [1]


def test_sdk_retry_policy_is_explicitly_single_attempt(monkeypatch):
    captured = {}
    class ConstructedClient:
        pass
    def make_client(**kwargs):
        captured.update(kwargs)
        return ConstructedClient()
    monkeypatch.setattr("sakhi_genai.genai.llm_client.genai.Client", make_client)
    LLMClient(Settings("key", llm_timeout_seconds=12.5, llm_max_retries=4))
    options = captured["http_options"].model_dump(exclude_none=True)
    assert options["timeout"] == 12_500  # SDK timeout is milliseconds
    assert options["retry_options"]["attempts"] == 1


def _walk_schema(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk_schema(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_schema(child)


def test_nested_schema_conversion_removes_developer_api_unsupported_keywords():
    wire_schema = _gemini_developer_json_schema(StrictEnvelope)
    assert all("additionalProperties" not in node for node in _walk_schema(wire_schema))
    assert all("default" not in node for node in _walk_schema(wire_schema))
    assert wire_schema["required"] == ["nested"]
    assert wire_schema["properties"]["nested"]["$ref"].startswith("#/$defs/")
    nested_schema = wire_schema["$defs"]["StrictNested"]
    assert nested_schema["properties"]["values"]["items"] == {"type": "integer"}
    assert nested_schema["required"] == ["label", "values"]
    # The field remains an object on the wire, while strict local validation is
    # retained by the original Pydantic model after generation.
    assert wire_schema["properties"]["provenance"]["type"] == "object"
    with pytest.raises(ValidationError):
        StrictEnvelope.model_validate({"nested": {"label": "x", "values": []}, "other": 1})


def test_extraction_schema_keeps_enums_nullable_fields_and_local_strictness():
    wire_schema = _gemini_developer_json_schema(ExtractionResult)
    assert all("additionalProperties" not in node for node in _walk_schema(wire_schema))
    assert wire_schema["$defs"]["Intent"]["enum"] == [item.value for item in Intent]
    assert wire_schema["$defs"]["Language"]["enum"] == [item.value for item in Language]
    assert wire_schema["properties"]["item"]["anyOf"] == [
        {"type": "string"}, {"type": "null"}
    ]
    with pytest.raises(ValidationError):
        ExtractionResult.model_validate({"intent": "sale", "unexpected": "value"})


def test_generate_content_uses_sdk_response_json_schema_field():
    fake = FakeClient(['{"nested":{"label":"ok","values":[1]},"provenance":{}}'])
    result = LLMClient(settings(), fake).generate_structured_response("q", StrictEnvelope)
    config = fake.models.configs[0]
    assert result == StrictEnvelope(nested=StrictNested(label="ok", values=[1]))
    assert config.response_mime_type == "application/json"
    assert config.response_json_schema["type"] == "object"
    assert config.response_schema is None
    assert all("additionalProperties" not in node
               for node in _walk_schema(config.response_json_schema))


def test_permanent_schema_rejection_fails_without_retry():
    fake = FakeClient([errors.APIError(400, {"message": "invalid schema"})] * 3)
    with pytest.raises(LLMClientError, match="rejected"):
        LLMClient(settings(retries=2), fake).generate_structured_response("q", Result)
    assert fake.models.calls == 1


def test_retry_after_header_is_respected_with_bounded_jitter(monkeypatch):
    waits = []
    monkeypatch.setattr("sakhi_genai.genai.llm_client.time.sleep", waits.append)
    monkeypatch.setattr("sakhi_genai.genai.llm_client.random.uniform", lambda low, high: 0.2)
    first = errors.APIError(503, {"message": "temporarily unavailable"},
                            response=SimpleNamespace(headers={"Retry-After": "4"}))
    fake = FakeClient([first, "ok"])
    assert LLMClient(settings(retries=1), fake).generate_response("q") == "ok"
    assert waits == [4.2]


def test_retry_after_is_capped_and_invalid_header_uses_backoff(monkeypatch):
    waits = []
    monkeypatch.setattr("sakhi_genai.genai.llm_client.time.sleep", waits.append)
    monkeypatch.setattr("sakhi_genai.genai.llm_client.random.uniform", lambda low, high: 0)
    too_long = errors.APIError(503, {}, response=SimpleNamespace(headers={"Retry-After": "900"}))
    invalid = errors.APIError(503, {}, response=SimpleNamespace(headers={"Retry-After": "bad"}))
    fake = FakeClient([too_long, invalid, "ok"])
    assert LLMClient(settings(retries=2), fake).generate_response("q") == "ok"
    assert waits == [60.0, 2]


def test_daily_quota_exhaustion_fails_immediately_with_sanitized_metadata():
    fake = FakeClient([errors.APIError(429, {
        "message": "Quota exceeded for requests per day", "quotaId": "GenerateRequestsPerDay"
    })] * 3)
    with pytest.raises(LLMClientError) as caught:
        LLMClient(settings(retries=2), fake).generate_response("q")
    assert caught.value.category == "quota_exhausted"
    assert caught.value.status_code == 429
    assert fake.models.calls == 1
