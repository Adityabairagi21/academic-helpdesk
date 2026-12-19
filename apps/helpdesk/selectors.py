from datetime import datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone

from apps.core.permissions import has_role

from .models import HelpdeskQuery, QueryAttachment

RELATED = ("student__student_profile", "category", "department", "assigned_staff__user")


def visible_queries(actor):
    """Students see their own queries, staff the ones assigned to them now, Admins all."""
    queries = HelpdeskQuery.objects.select_related(*RELATED)
    if has_role(actor, "admin"):
        return queries
    if has_role(actor, "staff"):
        return queries.filter(assigned_staff__user=actor)
    if has_role(actor, "student"):
        return queries.filter(student=actor)
    return queries.none()


def visible_attachments(actor):
    return QueryAttachment.objects.filter(query__in=visible_queries(actor))


def _midnight(day):
    return timezone.make_aware(datetime.combine(day, time.min))


def list_queries(actor, filters):
    """`filters` is the cleaned data of QueryFilterForm."""
    found = visible_queries(actor)
    if status := filters.get("status"):
        if status == "open":
            found = found.filter(resolved_at=None, closed_at=None)
        else:
            found = found.filter(status=status)
    for name in ("priority", "category", "department"):
        if filters.get(name):
            found = found.filter(**{name: filters[name]})
    if filters.get("staff"):
        found = found.filter(assigned_staff__user=filters["staff"])
    if filters.get("date_from"):
        found = found.filter(created_at__gte=_midnight(filters["date_from"]))
    if filters.get("date_to"):
        found = found.filter(created_at__lt=_midnight(filters["date_to"] + timedelta(days=1)))
    if search := filters.get("search"):
        found = found.filter(Q(query_number__iexact=search) | Q(subject__icontains=search))
    if filters.get("ordering") == "oldest":
        return found.order_by("created_at", "id")
    return found.order_by("-created_at", "-id")
