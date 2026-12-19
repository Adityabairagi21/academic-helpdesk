from django.db.models import Q

from apps.core.dates import between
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
    found = found.filter(**between("created_at", filters.get("date_from"), filters.get("date_to")))
    if search := filters.get("search"):
        found = found.filter(Q(query_number__iexact=search) | Q(subject__icontains=search))
    if filters.get("ordering") == "oldest":
        return found.order_by("created_at", "id")
    return found.order_by("-created_at", "-id")
