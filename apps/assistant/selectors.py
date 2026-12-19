from django.db.models import prefetch_related_objects

from apps.core.dates import between
from apps.core.permissions import require_admin
from apps.knowledge.selectors import usable_versions

from .models import ChatMessage, ChatSession


def my_sessions(user):
    return ChatSession.objects.filter(user=user)


def my_answers(user):
    return ChatMessage.objects.filter(
        session__user=user, role=ChatMessage.Role.ASSISTANT
    ).select_related("question", "session", "feedback", "helpdesk_query")


def thread(session, reader):
    """The messages with their sources. Each source knows if its text is still current."""
    messages = list(
        session.messages.select_related("feedback", "helpdesk_query").prefetch_related(
            "sources__chunk"
        )
    )
    mark_current(messages, reader)
    return messages


def mark_current(messages, reader):
    """Note on each source whether its text is still in force for this reader."""
    # The notes live on these objects, so every later read must return the same ones.
    prefetch_related_objects(messages, "sources")
    sources = [source for message in messages for source in message.sources.all()]
    documents = {source.document_id for source in sources}
    live = dict(
        usable_versions(reader)
        .filter(document__in=documents)
        .values_list("document_id", "version_no")
    )
    for source in sources:
        source.is_current = live.get(source.document_id) == source.version_snapshot
        source.can_open = source.document_id in live


def answers_for_review(admin, *, outcome="", rating="", date_from=None, date_to=None):
    require_admin(admin)
    found = (
        ChatMessage.objects.filter(role=ChatMessage.Role.ASSISTANT, status=ChatMessage.Status.DONE)
        .select_related("question", "session", "feedback")
        .order_by("-id")
    )
    if outcome:
        found = found.filter(outcome=outcome)
    if rating:
        found = found.filter(feedback__helpful=rating == "helpful")
    return found.filter(**between("created_at", date_from, date_to))
