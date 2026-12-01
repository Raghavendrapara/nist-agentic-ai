"""The model gateway: the only way any agent reaches a model (architecture §10).

Responsibilities, in order: budget check -> pseudonymise -> cache lookup -> call with
retries -> schema validation (one repair attempt) -> unmask -> trace.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from ..store import Store
from .providers import (AnthropicProvider, LLMUnavailable, NoProvider, OpenAICompatibleProvider, Provider,
                        OutputTruncated, TransientError, inline_refs)
from .pseudonymize import Pseudonymizer

T = TypeVar("T", bound=BaseModel)
log = logging.getLogger("engine.progress")
PROMPTS = Path(__file__).resolve().parents[1] / "prompts"


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class GatewayConfig:
    provider: str = "none"
    model: str = ""
    verifier_model: str = ""
    max_tokens_per_engagement: int = 600_000
    max_calls_per_item: int = 8
    max_output_tokens: int = 2_000
    max_output_tokens_ceiling: int = 32_000  # truncated answers are retried with a doubled limit up to this

    @classmethod
    def from_env(cls) -> "GatewayConfig":
        provider = os.environ.get("LLM_PROVIDER", "none").lower()
        defaults = {"anthropic": ("claude-sonnet-5-5", "claude-opus-5-5", 2_000),
                    # maker and checker on different models; generous output budget because thinking mode
                    # is DeepSeek's default and a truncated answer comes back blank
                    "deepseek": ("deepseek-flash", "deepseek-v4-pro", 8_000)}.get(provider, ("", "", 2_000))
        model = os.environ.get("LLM_MODEL", defaults[0])
        return cls(provider=provider, model=model,
                   verifier_model=os.environ.get("LLM_VERIFIER_MODEL", defaults[1] or model),
                   max_tokens_per_engagement=int(os.environ.get("LLM_MAX_TOKENS_PER_ENGAGEMENT", 600_000)),
                   max_calls_per_item=int(os.environ.get("LLM_MAX_CALLS_PER_ITEM", 8)),
                   max_output_tokens=int(os.environ.get("LLM_MAX_OUTPUT_TOKENS", defaults[2])),
                   max_output_tokens_ceiling=int(os.environ.get("LLM_MAX_OUTPUT_TOKENS_CEILING", 32_000)))

    def build_provider(self) -> Provider:
        if self.provider == "anthropic":
            return AnthropicProvider(os.environ["ANTHROPIC_API_KEY"],
                                     os.environ.get("ANTHROPIC_API_URL", "https://api.anthropic.com"))
        if self.provider == "openai":
            return OpenAICompatibleProvider(os.environ.get("OPENAI_API_KEY", ""),
                                            os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
                                            json_mode=os.environ.get("OPENAI_JSON_MODE", "json_schema"))
        if self.provider == "deepseek":
            return OpenAICompatibleProvider(os.environ["DEEPSEEK_API_KEY"],
                                            os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
                                            json_mode="json_object", name="deepseek")
        return NoProvider()


class Prompt:
    """Versioned prompt file: '<!-- version: N -->', system text, '---USER---', user template with {{vars}}."""

    def __init__(self, name: str):
        raw = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
        m = re.match(r"<!--\s*version:\s*(\S+)\s*-->\s*", raw)
        if not m:
            raise ValueError(f"prompt {name} has no version header")
        self.name, self.version = name, m.group(1)
        self.system, self.user = raw[m.end():].split("---USER---", 1)

    def render(self, variables: dict[str, str]) -> tuple[str, str]:
        user = self.user
        for k, v in variables.items():
            user = user.replace("{{" + k + "}}", v)
        missing = re.findall(r"\{\{(\w+)\}\}", user)
        if missing:
            raise KeyError(f"prompt {self.name} missing variables {missing}")
        return self.system.strip(), user.strip()


# tasks that should use the (ideally different) verifier model, to decorrelate errors
_VERIFIER_TASKS = {"verifier", "check_reviewer"}


class Gateway:
    def __init__(self, store: Store, config: GatewayConfig, provider: Provider | None = None,
                 cache: Store | None = None):
        """`cache` holds validated model responses keyed by provider, model, prompt version and the exact
        (pseudonymised) input. Defaults to the engagement store; pass a long-lived store so an interrupted
        run can be restarted without paying again for the calls that already succeeded."""
        self.store, self.config = store, config
        self.cache = cache or store
        self.provider = provider or config.build_provider()
        self._pseudo: dict[str, Pseudonymizer] = {}
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        return not isinstance(self.provider, NoProvider)

    def pseudonymizer(self, engagement_id: str) -> Pseudonymizer:
        with self._lock:
            return self._pseudo.setdefault(engagement_id, Pseudonymizer())

    def model_for(self, task: str) -> str:
        return self.config.verifier_model if task in _VERIFIER_TASKS else self.config.model

    def complete(self, task: str, prompt_name: str, variables: dict[str, str], output: type[T], *,
                 engagement_id: str, item_id: str | None = None) -> T:
        if not self.available:
            raise LLMUnavailable("no LLM provider configured")
        usage = self.store.llm_usage(engagement_id)
        if usage["input_tokens"] + usage["output_tokens"] >= self.config.max_tokens_per_engagement:
            raise BudgetExceeded("engagement token budget exhausted")
        if item_id and self.store.item_llm_calls(item_id) >= self.config.max_calls_per_item:
            raise BudgetExceeded("per-item call budget exhausted")

        prompt = Prompt(prompt_name)
        pseudo = self.pseudonymizer(engagement_id)
        system, user = prompt.render({k: pseudo.mask(v) for k, v in variables.items()})
        model = self.model_for(task)
        schema = inline_refs(output.model_json_schema())
        key = hashlib.sha256(json.dumps([self.provider.name, model, prompt.name, prompt.version, system, user,
                                         schema], sort_keys=True).encode()).hexdigest()
        trace = dict(engagement_id=engagement_id, item_id=item_id, task=task, provider=self.provider.name,
                     model=model, prompt_version=f"{prompt.name}@{prompt.version}", input_hash=key[:16])

        cached = self.cache.cache_get(key)
        if cached is not None:
            self.store.log_llm_call(**trace, input_tokens=cached["input_tokens"], output_tokens=cached["output_tokens"],
                                    cached=True, latency_ms=0, status="ok", error=None)
            return output.model_validate(pseudo.unmask(cached["response"]))

        attempt_user, last_error = user, None
        for attempt in range(2):  # second attempt = repair with the validation error
            raw, tin, tout, ms = self._call(model, system, attempt_user, schema, trace)
            try:
                result = output.model_validate(raw)
            except ValidationError as exc:
                last_error = exc
                self.store.log_llm_call(**trace, input_tokens=tin, output_tokens=tout, cached=False,
                                        latency_ms=ms, status="invalid_output", error=str(exc)[:500])
                attempt_user = (f"{user}\n\nYour previous output failed validation:\n{str(exc)[:1500]}\n"
                                "Return a corrected result.")
                continue
            self.store.log_llm_call(**trace, input_tokens=tin, output_tokens=tout, cached=False, latency_ms=ms,
                                    status="ok", error=None)
            self.cache.cache_put(key, raw, tin, tout)
            return output.model_validate(pseudo.unmask(result.model_dump(mode="json")))
        raise ValueError(f"model output failed validation twice: {last_error}")

    def _call(self, model, system, user, schema, trace) -> tuple[dict, int, int, int]:
        delay, max_out = 1.0, self.config.max_output_tokens
        for attempt in range(4):
            t0 = time.monotonic()
            log.info("model call  %-14s %-16s %s ...", trace["task"], model, (trace["item_id"] or "").split(":")[-1])
            try:
                raw, tin, tout = self.provider.complete(model, system, user, schema, max_out)
                ms = int((time.monotonic() - t0) * 1000)
                log.info("model done  %-14s %-16s %s (%.1fs, %d+%d tokens)", trace["task"], model,
                         (trace["item_id"] or "").split(":")[-1], ms / 1000, tin, tout)
                return raw, tin, tout, ms
            except OutputTruncated as exc:
                log.warning("model retry %s: %s", trace["task"], str(exc)[:120])
                self.store.log_llm_call(**trace, input_tokens=0, output_tokens=0, cached=False,
                                        latency_ms=int((time.monotonic() - t0) * 1000), status="truncated",
                                        error=str(exc)[:500])
                if attempt == 3 or max_out >= self.config.max_output_tokens_ceiling:
                    raise
                max_out = min(max_out * 2, self.config.max_output_tokens_ceiling)
            except TransientError as exc:
                log.warning("model retry %s: %s", trace["task"], str(exc)[:120])
                self.store.log_llm_call(**trace, input_tokens=0, output_tokens=0, cached=False,
                                        latency_ms=int((time.monotonic() - t0) * 1000), status="retry",
                                        error=str(exc)[:500])
                if attempt == 3:
                    raise
                time.sleep(delay)
                delay *= 2
        raise AssertionError("unreachable")
