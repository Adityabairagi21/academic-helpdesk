from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.services import record as audit
from apps.core.exceptions import ConflictError, ThrottledError
from apps.core.permissions import has_role, require_admin
from apps.core.queueing import enqueue
from apps.helpdesk import workflow
from apps.helpdesk.selectors import visible_queries

from . import drafting, tasks
from .models import DocumentSearch, QueryAnalysis, QueryResponseDraft

Status = QueryResponseDraft.Status


def _limit(user):
    """One request at a time for each person, and no more than the hourly limit."""
    User.objects.select_for_update().get(pk=user.pk)
    since = timezone.now() - timedelta(hours=1)
    used = QueryResponseDraft.objects.filter(requested_by=user, created_at__gte=since).count()
    used += DocumentSearch.objects.filter(user=user, created_at__gte=since).count()
    if used >= settings.STAFF_AI_LIMIT_PER_HOUR:
        raise ThrottledError(60 * 60)


def request_draft(actor, query_id):
    """Queue a suggested reply. Asking again replaces a suggestion that was not used."""
    if not has_role(actor, "staff"):
        raise PermissionDenied
    with transaction.atomic():
        query = visible_queries(actor).select_for_update(of=("self",)).get(pk=query_id)
        if "reply" not in workflow.allowed_actions(actor, query):
            raise ConflictError("You cannot reply to this query now.")
        open_drafts = query.drafts.exclude(status__in=[Status.POSTED, Status.DISCARDED])
        waiting = open_drafts.filter(status__in=QueryResponseDraft.WAITING, requested_by=actor)
        if existing := waiting.first():
            return existing
        _limit(actor)
        open_drafts.update(status=Status.DISCARDED)
        draft = QueryResponseDraft.objects.create(query=query, requested_by=actor)
        transaction.on_commit(lambda: _start_draft(draft))
    draft.refresh_from_db()
    return draft


def _start_draft(draft):
    if not enqueue(tasks.draft, draft.pk):
        drafting.finish(draft, Status.FAILED)


def _ready(query, draft_id, **values):
    """Change a draft that is still waiting for a decision."""
    if not query.drafts.filter(pk=draft_id, status=Status.READY).update(**values):
        raise ConflictError("This suggestion was already used or replaced.")


def _my_draft(actor, query_id, draft_id):
    if not has_role(actor, "staff"):
        raise PermissionDenied
    return visible_queries(actor).get(pk=query_id).drafts.get(pk=draft_id)


def edit_draft(actor, query_id, draft_id, *, text):
    draft = _my_draft(actor, query_id, draft_id)
    _ready(draft.query, draft_id, edited_text=text, reviewed_by=actor)
    draft.refresh_from_db()
    return draft


def discard_draft(actor, query_id, draft_id):
    draft = _my_draft(actor, query_id, draft_id)
    _ready(draft.query, draft_id, status=Status.DISCARDED, reviewed_by=actor)


@transaction.atomic
def post_draft(actor, query_id, draft_id, *, text=None):
    """The only way a suggestion reaches a student: a staff member sends it as their own reply."""
    draft = _my_draft(actor, query_id, draft_id)
    text = text or draft.text
    if not text:
        raise ConflictError("This suggestion has no text to send.")
    # This locks the query, so the newest message is the one just written.
    query = workflow.reply(actor, query_id, body=text)
    _ready(
        query,
        draft_id,
        status=Status.POSTED,
        edited_text=text,
        reviewed_by=actor,
        message=query.messages.order_by("-id").first(),
    )
    audit("draft.posted", draft, actor=actor, changes={"edited": text != draft.generated_text})
    return query


def retry_analysis(admin, query_id):
    """Analyse a query again. A decision a person already made stays."""
    require_admin(admin)
    with transaction.atomic():
        query = visible_queries(admin).get(pk=query_id)
        item, _ = QueryAnalysis.objects.select_for_update().get_or_create(
            query=query, defaults={"next_attempt_at": timezone.now()}
        )
        item.status, item.attempts = QueryAnalysis.Status.QUEUED, 0
        item.next_attempt_at, item.finished_at = timezone.now(), None
        item.save()
        audit("query.analysis_retried", query, actor=admin)
        transaction.on_commit(lambda: enqueue(tasks.analyse_due))
    return item


def search_documents(user, text):
    if not has_role(user, "staff", "admin"):
        raise PermissionDenied
    with transaction.atomic():
        _limit(user)
        search = DocumentSearch.objects.create(user=user, text=text)
        transaction.on_commit(lambda: _start_search(search))
    search.refresh_from_db()
    return search


def _start_search(search):
    if not enqueue(tasks.search, search.pk):
        DocumentSearch.objects.filter(pk=search.pk).update(status=DocumentSearch.Status.FAILED)
