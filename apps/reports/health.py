"""Whether each part of the system works, and whether work is piling up."""

import httpx
import redis
from django.conf import settings
from django.utils import timezone

from apps.ai.services import configuration
from apps.assistant.models import ChatMessage
from apps.core.views import mysql_ok, redis_ok
from apps.knowledge.models import DocumentProcessingJob
from apps.notifications.models import Notification
from apps.triage.models import QueryAnalysis

QUEUES = ("notifications", "documents", "chat", "analysis")
TIMEOUT = httpx.Timeout(3, connect=2)


def _chroma():
    url = f"http://{settings.CHROMA_HOST}:{settings.CHROMA_PORT}/api/v2/heartbeat"
    try:
        return httpx.get(url, timeout=TIMEOUT).is_success
    except httpx.HTTPError:
        return False


def installed_models():
    """The names Ollama can serve, or None when it cannot be reached."""
    try:
        found = httpx.get(f"{settings.OLLAMA_URL}/api/tags", timeout=TIMEOUT)
        found.raise_for_status()
        return [model["name"] for model in found.json()["models"]]
    except (httpx.HTTPError, ValueError, KeyError):
        return None


def _queues():
    client = redis.Redis.from_url(
        f"{settings.REDIS_URL}/0", socket_connect_timeout=1, socket_timeout=1
    )
    try:
        return {name: client.llen(name) for name in QUEUES}
    except redis.RedisError:
        return {}
    finally:
        client.close()


def _age(moment):
    return None if moment is None else int((timezone.now() - moment).total_seconds())


def check():
    models = installed_models()
    redis_up = redis_ok()
    wanted = configuration("answer").model_name
    parts = {
        "mysql": mysql_ok(),
        "redis": redis_up,
        "chroma": _chroma(),
        "ollama": models is not None,
        "language_model": wanted in (models or []),
    }

    def oldest(queryset):
        return _age(queryset.order_by("created_at").values_list("created_at", flat=True).first())

    # Seconds the oldest item has waited. These come from MySQL, so they survive a Redis outage.
    waiting = {
        "questions": oldest(ChatMessage.objects.exclude(status="done")),
        "query_analysis": oldest(QueryAnalysis.objects.filter(status="queued")),
        "documents": oldest(DocumentProcessingJob.objects.filter(status="queued")),
        "emails": oldest(Notification.objects.filter(email_status="pending")),
    }
    return {
        "status": "ok" if all(parts.values()) else "degraded",
        "parts": parts,
        "model": wanted,
        "queues": _queues() if redis_up else {},
        "oldest_waiting_seconds": waiting,
    }
