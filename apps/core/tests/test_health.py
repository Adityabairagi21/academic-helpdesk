import json
import logging
import threading
import time

import pytest
from django.db import connection

from apps.core import views
from apps.core.celery_signals import HEADER, add_request_id
from apps.core.logging import RequestIdFilter, request_id_var


@pytest.mark.django_db
def test_tests_run_on_mysql_8():
    assert connection.vendor == "mysql"
    assert not connection.mysql_is_mariadb
    assert connection.mysql_version >= (8, 4)


def test_live_needs_no_database(client):
    assert client.get("/health/live").json() == {"status": "ok"}


@pytest.mark.django_db
def test_ready_when_everything_is_up(client, monkeypatch):
    monkeypatch.setattr(views, "redis_ok", lambda: True)
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "mysql": "ok", "redis": "ok"}


@pytest.mark.django_db
def test_redis_outage_is_reported_but_does_not_fail_readiness(client, settings):
    settings.REDIS_URL = "redis://127.0.0.1:1"
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json()["redis"] == "down"


def test_mysql_outage_fails_readiness_without_leaking_details(client, monkeypatch):
    class Broken:
        def cursor(self):
            raise RuntimeError("secret host name")

    monkeypatch.setattr(views, "connection", Broken())
    monkeypatch.setattr(views, "redis_ok", lambda: True)
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert "secret" not in json.dumps(response.json())


def test_request_id_is_kept_when_safe_and_replaced_when_not(client):
    assert (
        client.get("/health/live", headers={"X-Request-ID": "abc12345"})["X-Request-ID"]
        == "abc12345"
    )
    replaced = client.get("/health/live", headers={"X-Request-ID": "bad id {}"})["X-Request-ID"]
    assert len(replaced) == 32
    assert request_id_var.get() == "-"


def test_request_id_reaches_logs_and_tasks():
    token = request_id_var.set("req-12345")
    try:
        record = logging.makeLogRecord({})
        RequestIdFilter().filter(record)
        headers = {}
        add_request_id(headers=headers)
    finally:
        request_id_var.reset(token)
    assert record.request_id == "req-12345"
    assert headers[HEADER] == "req-12345"


def test_home_has_strict_content_security_policy(client):
    response = client.get("/")
    assert response.status_code == 200
    policy = response["Content-Security-Policy"]
    assert "default-src 'self'" in policy
    assert "unsafe-inline" not in policy


def test_redis_probe_gives_up_at_its_deadline(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(views, "ping_redis", lambda: release.wait(5))
    monkeypatch.setattr(views, "REDIS_DEADLINE_SECONDS", 0.1)
    started = time.monotonic()
    try:
        assert views.redis_ok() is False
        assert time.monotonic() - started < 1
    finally:
        release.set()


def test_tests_use_the_test_settings(settings):
    assert settings.CELERY_TASK_ALWAYS_EAGER
    assert "locmem" in settings.CACHES["default"]["BACKEND"]
