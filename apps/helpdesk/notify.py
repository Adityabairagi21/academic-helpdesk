"""Who hears about what. See docs/04 section 4.3. Called only from the workflow."""

from django.urls import reverse

from apps.notifications.services import notify, notify_admins

from .models import QueryMessage

Kind = QueryMessage.Kind


def _link(query):
    return reverse("query-detail", args=[query.pk])


def _officer(query):
    return query.assigned_staff.user if query.assigned_staff else None


def submitted(query):
    title = f"We received your query {query}: {query.subject}"
    notify(query.student, "query_submitted", query.pk, title, _link(query))


def waiting(query, *, actor=None):
    """The query has no officer, so an Admin has to assign it."""
    key = query.status_history.order_by("-id").values_list("pk", flat=True).first()
    notify_admins(
        "query_waiting",
        f"{query.pk}-{key}",
        f"Query {query} is waiting for assignment: {query.subject}",
        _link(query),
        exclude=actor.pk if actor else None,
    )


def assigned(query, row):
    officer = _officer(query)
    title = f"Query {query} is assigned to you: {query.subject}"
    notify(officer, "query_assigned", row.pk, title, _link(query), email=True)
    title = f"Your query {query} is now with {officer.full_name}"
    notify(query.student, "query_officer", row.pk, title, _link(query))


def forwarded(query, row):
    title = f"Your query {query} was forwarded to {row.to_department}"
    notify(query.student, "query_forwarded", row.pk, title, _link(query))


TO_STUDENT = {
    Kind.REPLY: ("query_reply", "New reply to your query {query}: {query.subject}"),
    Kind.INFORMATION_REQUEST: (
        "query_information",
        "Staff need more information for your query {query}: {query.subject}",
    ),
    Kind.RESOLUTION: ("query_resolved", "Your query {query} is resolved: {query.subject}"),
}


def message_added(query, message):
    if message.sender_role == "staff":
        event, title = TO_STUDENT[message.kind]
        title = title.format(query=query)
        notify(query.student, event, message.pk, title, _link(query), email=True)
    elif officer := _officer(query):
        if message.kind == Kind.REOPEN_REASON:
            title = f"The student reopened query {query}: {query.subject}"
            notify(officer, "query_reopened", message.pk, title, _link(query), email=True)
        else:
            title = f"The student replied to query {query}: {query.subject}"
            notify(officer, "query_student_reply", message.pk, title, _link(query))


def closed(query, actor, row):
    if officer := _officer(query):
        title = f"Query {query} is closed: {query.subject}"
        notify(officer, "query_closed", row.pk, title, _link(query))
    if actor != query.student:
        title = f"Your query {query} is closed: {query.subject}"
        notify(query.student, "query_closed", row.pk, title, _link(query), email=True)
