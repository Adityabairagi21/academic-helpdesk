"""Checks on files that only production uses."""

import re
from pathlib import Path

import pytest
from django.apps import apps
from django.conf import settings
from django.core.management import CommandError, call_command

from apps.core.models import AppendOnlyModel

ROOT = Path(settings.BASE_DIR)
# Its link to a passage is cleared when the passage is removed, so it needs UPDATE.
CHANGEABLE = {"chat_message_sources"}


def test_the_portal_account_cannot_change_any_history_table():
    script = (ROOT / "docker/prod/grant_app_user.sh").read_text()
    listed = set(re.search(r'HISTORY="([^"]+)"', script).group(1).split())
    models = {m._meta.db_table for m in apps.get_models() if issubclass(m, AppendOnlyModel)}
    assert listed == models - CHANGEABLE


def test_every_production_setting_has_an_example():
    needed = re.findall(r"\$\{(\w+):\?", (ROOT / "compose.prod.yaml").read_text())
    example = (ROOT / ".env.prod.example").read_text()
    assert {name for name in needed if f"\n{name}=" not in example} == set()


def test_secrets_stay_out_of_images():
    ignored = (ROOT / ".dockerignore").read_text().splitlines()
    assert {".env*", "tls", "backups"} <= set(ignored)


def test_every_queue_has_a_worker_in_both_stacks():
    queues = {route["queue"] for route in settings.CELERY_TASK_ROUTES.values()}
    queues.add(settings.CELERY_TASK_DEFAULT_QUEUE)
    for name in ("compose.yaml", "compose.prod.yaml"):
        served = re.findall(r"--queues (\S+)", (ROOT / name).read_text())
        assert {q for part in served for q in part.split(",")} == queues


def test_load_data_is_refused_outside_a_test_database(monkeypatch):
    monkeypatch.setitem(settings.DATABASES["default"], "NAME", "helpdesk")
    with pytest.raises(CommandError):
        call_command("seed_load", password="x")  # noqa: S106
