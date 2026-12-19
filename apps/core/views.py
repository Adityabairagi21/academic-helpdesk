import logging
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as DeadlineExceeded

import redis
from django.conf import settings
from django.db import connection
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

logger = logging.getLogger(__name__)
REDIS_DEADLINE_SECONDS = 2
_redis_probe = ThreadPoolExecutor(max_workers=1, thread_name_prefix="redis-probe")


@require_GET
def home(request):
    return render(request, "core/home.html")


@never_cache
@require_GET
def health_live(request):
    return JsonResponse({"status": "ok"})


def mysql_ok():
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            return cursor.fetchone() == (1,)
    except Exception:
        logger.exception("MySQL health check failed")
        return False


def redis_ok():
    """Bound the whole probe: a slow DNS lookup is not covered by socket timeouts."""
    try:
        return _redis_probe.submit(ping_redis).result(timeout=REDIS_DEADLINE_SECONDS)
    except DeadlineExceeded:
        logger.warning("Redis health check timed out")
        return False


def ping_redis():
    client = redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=1, socket_timeout=1)
    try:
        return bool(client.ping())
    except redis.RedisError:
        logger.warning("Redis health check failed")
        return False
    finally:
        client.close()


@never_cache
@require_GET
def health_ready(request):
    """Only MySQL decides readiness; Redis is reported because the portal works without it."""
    mysql = mysql_ok()
    body = {
        "status": "ok" if mysql else "unavailable",
        "mysql": "ok" if mysql else "down",
        "redis": "ok" if redis_ok() else "down",
    }
    return JsonResponse(body, status=200 if mysql else 503)
