"""Structured answers from a local model served by Ollama."""

import time
from dataclasses import dataclass

import httpx
from pydantic import BaseModel, ValidationError

BREAK_SECONDS = 20


class LLMError(Exception):
    code = "error"


class LLMUnavailable(LLMError):
    """The model server cannot be reached, is too slow, or does not have the model."""

    code = "unavailable"


class LLMInvalid(LLMError):
    """The model answered, but not in the agreed form."""

    code = "invalid"


@dataclass(frozen=True)
class Result:
    value: BaseModel
    prompt_tokens: int
    output_tokens: int


class OllamaClient:
    def __init__(self, url, transport=None):
        self._http = httpx.Client(base_url=url, transport=transport)
        self._down_until = 0.0

    def generate(self, messages, schema, *, model, temperature, context_tokens, timeout):
        """One answer that matches `schema`, a Pydantic model, or an LLMError."""
        data = self._post(
            {
                "model": model,
                "messages": messages,
                "format": schema.model_json_schema(),
                "stream": False,
                # Without num_ctx, Ollama can drop the start of a long prompt silently.
                "options": {
                    "temperature": temperature,
                    "num_ctx": context_tokens,
                    "num_predict": 1024,
                    "seed": 7,
                },
            },
            timeout,
        )
        used = data.get("prompt_eval_count", 0)
        if data.get("done_reason") == "length" or used >= context_tokens - 8:
            raise LLMInvalid("The text did not fit")
        try:
            value = schema.model_validate_json(data["message"]["content"])
        except (ValidationError, KeyError, TypeError) as exc:
            raise LLMInvalid("The answer does not match the schema") from exc
        return Result(value, used, data.get("eval_count", 0))

    def _post(self, body, timeout):
        if time.monotonic() < self._down_until:
            raise LLMUnavailable("The model server was down a moment ago")
        limits = httpx.Timeout(timeout, connect=3)
        for attempt in (1, 2):
            try:
                response = self._http.post("/api/chat", json=body, timeout=limits)
                response.raise_for_status()
                return response.json()
            except httpx.ReadTimeout as exc:
                # Asking a slow server again would only double the wait.
                raise LLMUnavailable("The model took too long") from exc
            except (httpx.HTTPError, ValueError) as exc:
                wrong = getattr(getattr(exc, "response", None), "status_code", 500) < 500
                if attempt == 2 or wrong:
                    self._down_until = time.monotonic() + BREAK_SECONDS
                    raise LLMUnavailable(type(exc).__name__) from exc
                time.sleep(0.5)
