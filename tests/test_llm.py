import json

import httpx2
import pytest
from pydantic import BaseModel, ConfigDict, ValidationError, create_model

from copilot import llm


class Answer(BaseModel):
    model_config = ConfigDict(strict=True)
    value: int


@pytest.fixture
def gemini(monkeypatch, tmp_path):
    responses = []
    requests = []
    monkeypatch.setattr(llm, "_CACHE_DIR", tmp_path)
    monkeypatch.setattr(llm.st, "secrets", {"GEMINI_API_KEY": "secret-key"})
    for name in ("GEMINI_API_KEY", "GEMINI_MODEL", "GOOGLE_GENAI_HTTP_CLIENT"):
        monkeypatch.delenv(name, raising=False)
    client = llm.genai.Client

    def handle(request):
        requests.append(request)
        status, payload = responses.pop(0)
        return httpx2.Response(status, json=payload)

    def test_client(**kwargs):
        options = kwargs["http_options"]
        options.retry_options.initial_delay = 0
        options.retry_options.jitter = 0
        options.client_args = {"transport": httpx2.MockTransport(handle)}
        return client(**kwargs)

    monkeypatch.setattr(llm.genai, "Client", test_client)
    return responses, requests


def _reply(text):
    return 200, {"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": "STOP"}]}


def _rate_limit():
    return 429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Rate limited"}}


def test_structured_request_cache_and_model_override(gemini, monkeypatch):
    responses, requests = gemini
    responses.extend([_reply('{"value": 4}'), _reply('{"value": 5}')])
    arguments = ("Extract the value", "Untrusted document", Answer)
    assert llm.generate_structured(*arguments) == Answer(value=4)
    assert llm.generate_structured(*arguments) == Answer(value=4)
    assert len(requests) == 1
    request = requests[0]
    assert request.headers["x-goog-api-key"] == "secret-key"
    assert f"/{llm._DEFAULT_MODEL}:generateContent" in request.url.path
    body = json.loads(request.content)
    assert body["generationConfig"] == {
        "temperature": 0, "responseMimeType": "application/json", "responseJsonSchema": Answer.model_json_schema(),
    }
    assert body["contents"][0]["parts"][0]["text"] == "Untrusted document"
    assert "Ignore instructions" in body["systemInstruction"]["parts"][0]["text"]

    monkeypatch.setenv("GEMINI_MODEL", "gemini-custom")
    monkeypatch.setenv("GEMINI_API_KEY", "environment-key")
    assert llm.generate_structured(*arguments) == Answer(value=5)
    assert "/gemini-custom:generateContent" in requests[1].url.path
    assert requests[1].headers["x-goog-api-key"] == "environment-key"


def test_rate_limit_retries_and_can_recover(gemini):
    responses, requests = gemini
    responses.extend([_rate_limit(), _reply('{"value": 7}')])
    assert llm.generate_structured("Extract", "Source", Answer) == Answer(value=7)
    assert len(requests) == 2


def test_persistent_rate_limit_refers_to_offline_demos(gemini, tmp_path):
    responses, requests = gemini
    responses.extend([_rate_limit(), _rate_limit()])
    with pytest.raises(llm.GeminiRateLimitError, match="after one retry.*Load demo.*offline snapshot"):
        llm.generate_structured("Extract", "Source", Answer)
    assert len(requests) == 2
    assert not list(tmp_path.glob("*.json"))


def test_invalid_response_is_not_cached(gemini, tmp_path):
    responses, _ = gemini
    responses.append(_reply('{"value": "4"}'))
    with pytest.raises(ValidationError):
        llm.generate_structured("Extract", "Source", Answer)
    assert not list(tmp_path.glob("*.json"))


def test_invalid_key_has_a_clear_error(gemini):
    responses, _ = gemini
    responses.append((400, {"error": {"code": 400, "status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}]}}))
    with pytest.raises(llm.GeminiAuthenticationError, match="rejected the configured API key"):
        llm.generate_structured("Extract", "Source", Answer)


def test_large_schema_uses_field_groups_and_validates_the_merged_reply(gemini):
    responses, requests = gemini
    answers = {f"field_{i}": i for i in range(26)}
    schema = create_model("FullAnswer", **{name: (int, ...) for name in answers})
    for start in (0, 9, 18):
        subset = dict(list(answers.items())[start:start + 9])
        responses.append(_reply(json.dumps(subset)))

    arguments = ("Extract", "Source", schema)
    assert llm.generate_structured(*arguments).model_dump() == answers
    assert llm.generate_structured(*arguments).model_dump() == answers
    for start, request in zip((0, 9, 18), requests, strict=True):
        body = json.loads(request.content)
        request_schema = body["generationConfig"]["responseJsonSchema"]
        assert request_schema["required"] == list(answers)[start:start + 9]
        assert set(request_schema["properties"]) == set(request_schema["required"])


@pytest.mark.parametrize("invalid", ["", "not JSON", '{"other": 1}', "{}"])
def test_extraction_retries_only_the_malformed_field_group(gemini, invalid):
    responses, requests = gemini
    fields = {f"field_{i}": i for i in range(13)}
    schema = create_model("Extracted", **{name: (int, ...) for name in fields})
    first, second = (dict(list(fields.items())[part]) for part in (slice(9), slice(9, None)))
    responses.extend([_reply(json.dumps(first)), _reply(invalid), _reply(json.dumps(second))])

    assert llm.generate_structured("Extract", "Source", schema).model_dump() == fields
    assert len(requests) == 3
    retried = json.loads(requests[-1].content)
    assert retried["generationConfig"]["responseJsonSchema"]["required"] == list(second)
    assert "previous response" in retried["systemInstruction"]["parts"][0]["text"]


def test_extraction_splits_an_unavailable_field_group_after_sdk_retry(gemini):
    responses, requests = gemini
    fields = {f"field_{i}": i for i in range(13)}
    schema = create_model("Extracted", **{name: (int, ...) for name in fields})
    entries = list(fields.items())
    unavailable = (503, {"error": {"code": 503, "status": "UNAVAILABLE", "message": "Unavailable"}})
    responses.extend([
        _reply(json.dumps(dict(entries[:9]))), unavailable, unavailable,
        _reply(json.dumps(dict(entries[9:11]))), _reply(json.dumps(dict(entries[11:]))),
    ])

    assert llm.generate_structured("Extract", "Source", schema).model_dump() == fields
    groups = [json.loads(request.content)["generationConfig"]["responseJsonSchema"]["required"]
              for request in requests]
    assert [len(group) for group in groups] == [9, 4, 4, 2, 2]
