from django.db.models import OuterRef, Subquery

from apps.assistant.selectors import mark_current
from apps.core.permissions import has_role
from apps.helpdesk.models import QueryMessage
from apps.helpdesk.selectors import visible_queries

from .models import DocumentSearch, QueryResponseDraft, QuerySimilarityMatch

SHOWN = 5
Status = QueryResponseDraft.Status


def similar_queries(actor, query):
    """Earlier queries like this one. Staff see those of their own department.

    These were sent by other students, so the answer is shown but never who asked.
    """
    if not has_role(actor, "staff", "admin"):
        return []
    found = QuerySimilarityMatch.objects.filter(query=query).select_related("similar__department")
    if actor.role == "staff":
        found = found.filter(similar__department=actor.staff_profile.department_id)
    answer = QueryMessage.objects.filter(
        query=OuterRef("similar"), kind=QueryMessage.Kind.RESOLUTION
    ).order_by("-id")
    matches = list(found.annotate(resolution=Subquery(answer.values("body")[:1]))[:SHOWN])
    mine = set(
        visible_queries(actor)
        .filter(pk__in=[match.similar_id for match in matches])
        .values_list("pk", flat=True)
    )
    for match in matches:
        match.can_open = match.similar_id in mine
    return matches


def drafts(actor, query):
    """Drafts of a query that this staff member is handling. Admins may read them."""
    if not has_role(actor, "staff", "admin"):
        return QueryResponseDraft.objects.none()
    return query.drafts.select_related("requested_by", "reviewed_by").prefetch_related("sources")


def current_draft(actor, query):
    draft = drafts(actor, query).first()
    if draft is None or draft.status in (Status.POSTED, Status.DISCARDED):
        return None
    mark_current([draft], actor)
    return draft


def my_searches(user):
    return DocumentSearch.objects.filter(user=user)


def for_query(actor, query, *, can_draft):
    """What the query page shows to staff and Admins. Never called for students."""
    return {
        "analysis": getattr(query, "analysis", None),
        "similar": similar_queries(actor, query),
        "can_draft": can_draft,
        "draft": current_draft(actor, query) if can_draft else None,
    }
