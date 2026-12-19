from datetime import datetime, time, timedelta

from django.utils import timezone


def midnight(day):
    return timezone.make_aware(datetime.combine(day, time.min))


def between(field, date_from=None, date_to=None):
    """Filter arguments for whole local days. Comparing timestamps keeps the index usable."""
    found = {}
    if date_from:
        found[f"{field}__gte"] = midnight(date_from)
    if date_to:
        found[f"{field}__lt"] = midnight(date_to + timedelta(days=1))
    return found
