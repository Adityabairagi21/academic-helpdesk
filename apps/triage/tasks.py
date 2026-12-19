from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from apps.core.queueing import enqueue

from . import analysis, drafting, searching
from .models import DocumentSearch, QueryResponseDraft


@shared_task
def analyse_due():
    """One query at a time, then back of the queue, so staff are not kept waiting."""
    if analysis.process_one() and analysis.due().exists():
        enqueue(analyse_due)


# Work nobody is waiting for any more is not worth doing.
@shared_task(expires=settings.CHAT_DEADLINE_SECONDS)
def draft(draft_id):
    drafting.run(draft_id)


@shared_task(expires=settings.CHAT_DEADLINE_SECONDS)
def search(search_id):
    searching.run(search_id)


@shared_task
def sweep():
    """Restart missed analyses, and stop pages waiting for a worker that has stopped."""
    if analysis.due().exists():
        enqueue(analyse_due)
    limit = timezone.now() - timedelta(seconds=settings.CHAT_DEADLINE_SECONDS)
    for item in QueryResponseDraft.objects.filter(
        status__in=QueryResponseDraft.WAITING, updated_at__lt=limit
    ):
        drafting.finish(item, QueryResponseDraft.Status.FAILED)
    DocumentSearch.objects.filter(status=DocumentSearch.Status.QUEUED, created_at__lt=limit).update(
        status=DocumentSearch.Status.FAILED
    )
