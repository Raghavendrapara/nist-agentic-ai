"""Model providers behind one interface. Structured output is requested natively:
tool-use with a forced tool for Anthropic, JSON-schema response format for
OpenAI-compatible endpoints (OpenAI, Azure OpenAI, vLLM, Ollama and similar).
"""

from __future__ import annotations

import json
from typing import Callable, Protocol

import httpx


class LLMUnavailable(RuntimeError):
    """No model is configured. The item escalates to a human instead of guessing."""


class TransientError(RuntimeError):
    """Retryable provider failure (rate limit, 5xx, network)."""


class OutputTruncated(TransientError):
    """The model hit its output-token limit (for thinking models, reasoning counts against it).
    Retrying with the same limit fails the same way, so the gateway raises the limit."""


class Provider(Protocol):
    name: str

    def complete(self, model: str, system: str, user: str, schema: dict, max_tokens: int) -> tuple[dict, int, int]: ...


def _raise_for(resp: httpx.Response) -> None:
    if resp.status_code == 429 or resp.status_code >= 500:
        raise TransientError(f"{resp.status_code}: {resp.text[:200]}")
    resp.raise_for_status()


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str, base_url: str = "https://api.anthropic.com", timeout: float = 120):
        self.api_key, self.base_url, self.timeout = api_key, base_url.rstrip("/"), timeout

    def complete(self, model, system, user, schema, max_tokens):
        try:
            resp = httpx.post(f"{self.base_url}/v1/messages", timeout=self.timeout,
                              headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01",
                                       "content-type": "application/json"},
                              json={"model": model, "max_tokens": max_tokens, "system": system,
                                    "messages": [{"role": "user", "content": user}],
                                    "tools": [{"name": "submit", "description": "Submit the structured result.",
                                               "input_schema": schema}],
                                    "tool_choice": {"type": "tool", "name": "submit"}})
        except httpx.TransportError as exc:
            raise TransientError(str(exc)) from exc
        _raise_for(resp)
        data = resp.json()
        block = next((b for b in data.get("content", []) if b.get("type") == "tool_use"), None)
        if block is None:
            raise ValueError("model did not return the structured result")
        usage = data.get("usage", {})
        return block["input"], usage.get("input_tokens", 0), usage.get("output_tokens", 0)


class OpenAICompatibleProvider:
    """OpenAI chat-completions format. json_mode:
    - "json_schema": the server enforces the schema (OpenAI, Azure OpenAI, vLLM, ...)
    - "json_object": the server only guarantees valid JSON (e.g. DeepSeek); the schema goes in the prompt
      and Pydantic validation + the gateway's repair attempt enforce it.
    """

    name = "openai"

    def __init__(self, api_key: str, base_url: str = "https://api.openai.com/v1", timeout: float = 300,
                 json_mode: str = "json_schema", name: str = "openai"):
        self.api_key, self.base_url, self.timeout = api_key, base_url.rstrip("/"), timeout
        self.json_mode, self.name = json_mode, name

    def complete(self, model, system, user, schema, max_tokens):
        if self.json_mode == "json_object":
            system = (f"{system}\n\nRespond with one JSON object only (json, no prose, no code fences) that "
                      f"conforms to this JSON Schema:\n{json.dumps(schema)}")
            fmt = {"type": "json_object"}
        else:
            fmt = {"type": "json_schema", "json_schema": {"name": "result", "schema": schema}}
        try:
            resp = httpx.post(f"{self.base_url}/chat/completions", timeout=self.timeout,
                              headers={"authorization": f"Bearer {self.api_key}"},
                              json={"model": model, "max_tokens": max_tokens,
                                    "messages": [{"role": "system", "content": system},
                                                 {"role": "user", "content": user}],
                                    "response_format": fmt})
        except httpx.TransportError as exc:
            raise TransientError(str(exc)) from exc
        _raise_for(resp)
        data = resp.json()
        usage = data.get("usage", {})
        choice = data["choices"][0]
        content = (choice["message"].get("content") or "").strip()
        if choice.get("finish_reason") == "length":
            raise OutputTruncated(f"output truncated at max_tokens={max_tokens} "
                                  f"({usage.get('completion_tokens', '?')} completion tokens)")
        if not content:  # DeepSeek blanks non-JSON output; a retry usually succeeds
            raise TransientError(f"empty content (finish_reason={data['choices'][0].get('finish_reason')})")
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:
            raise TransientError(f"non-JSON content: {content[:120]!r}") from exc
        return parsed, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)


class ScriptedProvider:
    """Deterministic stand-in for tests: a function decides each response."""

    name = "scripted"

    def __init__(self, fn: Callable[[str, str, str], dict]):
        self.fn = fn
        self.calls: list[tuple[str, str]] = []

    def complete(self, model, system, user, schema, max_tokens):
        self.calls.append((model, user))
        return self.fn(model, system, user), len(system + user) // 4, 200


class NoProvider:
    name = "none"

    def complete(self, model, system, user, schema, max_tokens):
        raise LLMUnavailable("no LLM provider configured (set LLM_PROVIDER)")


def inline_refs(schema: dict) -> dict:
    """Pydantic emits $defs/$ref; inline them so every provider accepts the schema."""
    defs = schema.get("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(defs[node["$ref"].split("/")[-1]])
            return {k: walk(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node
    return walk(schema)
