import os

from django.core.exceptions import ImproperlyConfigured


def required(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise ImproperlyConfigured(f"Environment variable {name} is required.")
    return value


def csv(name, default=""):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]
