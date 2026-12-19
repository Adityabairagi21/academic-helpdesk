import logging
import time
from functools import lru_cache

from django.conf import settings

from services.llm.client import LLMError, OllamaClient

from .models import AiProcessingLog, LlmModelConfiguration

logger = logging.getLogger(__name__)


@lru_cache
def client():
    return OllamaClient(settings.OLLAMA_URL)


def configuration(purpose):
    found = LlmModelConfiguration.objects.filter(
        purpose__in=[purpose, "default"], is_active=True
    ).order_by("-id")
    return next((c for c in found if c.purpose == purpose), None) or found[0]


def generate(purpose, messages, schema, related):
    """Ask the configured model and log the call. `related` is the row the call is for."""
    config, started = configuration(purpose), time.monotonic()
    log = AiProcessingLog(
        configuration=config,
        purpose=purpose,
        related_type=related._meta.model_name,
        related_id=related.pk,
        status="ok",
    )
    try:
        result = client().generate(
            messages,
            schema,
            model=config.model_name,
            temperature=config.temperature,
            context_tokens=config.context_tokens,
            timeout=config.timeout_s,
        )
        log.prompt_tokens, log.output_tokens = result.prompt_tokens, result.output_tokens
        return result.value
    except LLMError as exc:
        log.status, log.error_code = "failed", exc.code
        logger.warning("Model call for %s failed: %s", purpose, exc)
        raise
    finally:
        log.latency_ms = int((time.monotonic() - started) * 1000)
        log.save()
