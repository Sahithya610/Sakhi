from types import SimpleNamespace

import pytest
from google.genai import errors
from pydantic import BaseModel

from app.genai.config import Settings
from app.genai.llm_client import LLMClient, LLMClientError


class Result(BaseModel):
    answer: str


class FakeModels:
    def __init__(self, outcomes):
        self.outcomes = iter(outcomes)
        self.calls = 0

    def generate_content(self, **kwargs):
        self.calls += 1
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
    monkeypatch.setattr("app.genai.llm_client.time.sleep", lambda _: None)
    transient = errors.APIError(503, {"message": "temporary"})
    fake = FakeClient([transient, "ok"])
    assert LLMClient(settings(), fake).generate_response("q") == "ok"
    assert fake.models.calls == 2


def test_retry_exhaustion(monkeypatch):
    monkeypatch.setattr("app.genai.llm_client.time.sleep", lambda _: None)
    fake = FakeClient([errors.APIError(429, {"message": "busy"})] * 3)
    with pytest.raises(LLMClientError, match="after the configured retries"):
        LLMClient(settings(), fake).generate_response("q")
    assert fake.models.calls == 3


def test_permanent_failure_does_not_retry():
    fake = FakeClient([errors.APIError(401, {"message": "denied"})] * 2)
    with pytest.raises(LLMClientError, match="rejected"):
        LLMClient(settings(), fake).generate_response("q")
    assert fake.models.calls == 1
