from django.apps import AppConfig


class TriageConfig(AppConfig):
    name = "apps.triage"

    def ready(self):
        from . import receivers  # noqa: F401
