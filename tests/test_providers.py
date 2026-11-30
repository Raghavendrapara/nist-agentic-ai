"""Contract tests for the provider adapters: request shape and response parsing, without network."""

import httpx
import pytest

from engine.agents.llm_agents import ModelVerdict
from engine.gateway.providers import AnthropicProvider, OpenAICompatibleProvider, TransientError, inline_refs

SCHEMA = inline_refs(ModelVerdict.model_json_schema())
RESULT = {"verdict": "SATISFIED", "rationale": "r", "confidence": 0.9, "citations": [{"artifact": "a", "locator": "l"}]}


def _capture(monkeypatch, response: httpx.Response):
    seen = {}

    def fake_post(url, **kw):
        seen.update(url=url, **kw)
        return response
    monkeypatch.setattr(httpx, "post", fake_post)
    return seen


def test_schema_has_no_refs():
    assert "$ref" not in str(SCHEMA) and "$defs" not in str(SCHEMA)


def test_anthropic_forces_tool_use_and_parses_tool_input(monkeypatch):
    body = {"content": [{"type": "text", "text": "thinking"},
                        {"type": "tool_use", "name": "submit", "input": RESULT}],
            "usage": {"input_tokens": 120, "output_tokens": 40}}
    seen = _capture(monkeypatch, httpx.Response(200, json=body, request=httpx.Request("POST", "http://x")))
    out, tin, tout = AnthropicProvider("k").complete("claude-sonnet-5-5", "sys", "user", SCHEMA, 500)
    assert out == RESULT and (tin, tout) == (120, 40)
    assert seen["url"].endswith("/v1/messages") and seen["headers"]["x-api-key"] == "k"
    assert seen["json"]["tool_choice"] == {"type": "tool", "name": "submit"}
    assert seen["json"]["tools"][0]["input_schema"] == SCHEMA


def test_openai_compatible_uses_json_schema_response_format(monkeypatch):
    import json
    body = {"choices": [{"message": {"content": json.dumps(RESULT)}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 30}}
    seen = _capture(monkeypatch, httpx.Response(200, json=body, request=httpx.Request("POST", "http://x")))
    out, tin, tout = OpenAICompatibleProvider("k", "http://local:8000/v1").complete("m", "s", "u", SCHEMA, 500)
    assert out == RESULT and (tin, tout) == (100, 30)
    assert seen["url"] == "http://local:8000/v1/chat/completions"
    assert seen["json"]["response_format"]["type"] == "json_schema"


@pytest.mark.parametrize("status", [429, 500, 529])
def test_rate_limits_and_server_errors_are_retryable(monkeypatch, status):
    _capture(monkeypatch, httpx.Response(status, text="busy", request=httpx.Request("POST", "http://x")))
    with pytest.raises(TransientError):
        AnthropicProvider("k").complete("m", "s", "u", SCHEMA, 10)
