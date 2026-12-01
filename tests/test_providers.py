import json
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


def test_deepseek_json_object_mode_puts_schema_in_prompt(monkeypatch):
    import json
    body = {"choices": [{"message": {"content": json.dumps(RESULT)}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 90, "completion_tokens": 20}}
    seen = _capture(monkeypatch, httpx.Response(200, json=body, request=httpx.Request("POST", "http://x")))
    p = OpenAICompatibleProvider("k", "https://api.deepseek.com", json_mode="json_object", name="deepseek")
    out, _, _ = p.complete("deepseek-flash", "sys", "user", SCHEMA, 8000)
    assert out == RESULT and seen["url"] == "https://api.deepseek.com/chat/completions"
    assert seen["json"]["response_format"] == {"type": "json_object"}
    system = seen["json"]["messages"][0]["content"]
    assert "json" in system.lower() and '"verdict"' in system  # docs require the word json; schema is in the prompt


@pytest.mark.parametrize("content", ["", "   ", "Sure! Here is the answer."])
def test_blank_or_non_json_content_is_retryable(monkeypatch, content):
    body = {"choices": [{"message": {"content": content}, "finish_reason": "stop"}], "usage": {}}
    _capture(monkeypatch, httpx.Response(200, json=body, request=httpx.Request("POST", "http://x")))
    with pytest.raises(TransientError):
        OpenAICompatibleProvider("k", json_mode="json_object").complete("m", "s", "u", SCHEMA, 10)


def test_deepseek_preset_from_env(monkeypatch):
    from engine.gateway import GatewayConfig
    monkeypatch.setenv("LLM_PROVIDER", "deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k")
    cfg = GatewayConfig.from_env()
    assert (cfg.model, cfg.verifier_model, cfg.max_output_tokens) == ("deepseek-flash", "deepseek-v4-pro", 8000)
    assert cfg.build_provider().name == "deepseek"


def test_truncated_output_retries_with_a_doubled_token_limit(monkeypatch, tmp_path):
    """DeepSeek thinking mode spends output tokens on reasoning; a cut-off JSON answer
    (finish_reason=length) must be retried with a bigger limit, not the same one."""
    from engine.gateway import Gateway, GatewayConfig
    from engine.store import Store
    limits = []

    def fake_post(url, **kw):
        limits.append(kw["json"]["max_tokens"])
        if kw["json"]["max_tokens"] < 4000:
            body = {"choices": [{"message": {"content": '{"verdict":"SATIS'}, "finish_reason": "length"}],
                    "usage": {"completion_tokens": kw["json"]["max_tokens"]}}
        else:
            body = {"choices": [{"message": {"content": json.dumps(RESULT)}, "finish_reason": "stop"}], "usage": {}}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))
    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr("time.sleep", lambda s: None)
    store = Store(f"sqlite:///{tmp_path / 'g.db'}")
    gw = Gateway(store, GatewayConfig(provider="deepseek", model="m", verifier_model="v", max_output_tokens=1000),
                 OpenAICompatibleProvider("k", json_mode="json_object", name="deepseek"))
    out = gw.complete("assessor", "assessor", {k: "x" for k in
                      ["objective", "guidance", "scope", "checks", "policies", "operating", "answers"]}, ModelVerdict, engagement_id="e", item_id=None)
    assert out.verdict.value == "SATISFIED" and limits == [1000, 2000, 4000]
