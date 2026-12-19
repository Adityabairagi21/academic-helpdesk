"""Suggests a category, priority and mood for a new query, and finds earlier ones like it.

A failure leaves the query exactly as the student sent it. An Admin then assigns it by hand.
"""

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.ai.services import generate
from apps.helpdesk import workflow
from apps.helpdesk.models import HelpdeskQuery
from apps.institution.models import QueryCategory
from apps.knowledge import index
from services.triage.prompts import analysis_messages, analysis_schema
from services.triage.safety import in_danger

from . import similar
from .models import QueryAnalysis, QuerySimilarityMatch

logger = logging.getLogger(__name__)
Status = QueryAnalysis.Status

MAX_ATTEMPTS = 5
# Longer than one attempt can take, so a second worker does not start on the same query.
LEASE = timedelta(minutes=5)


def due():
    return QueryAnalysis.objects.filter(
        status=Status.QUEUED, next_attempt_at__lte=timezone.now()
    ).order_by("next_attempt_at", "pk")


def claim():
    """The next analysis to do, reserved for this worker, or None."""
    with transaction.atomic():
        item = due().select_for_update(skip_locked=True).first()
        if item is None:
            return None
        if item.attempts >= MAX_ATTEMPTS:
            # The last attempt ended without a result, for example because the worker was stopped.
            item.status, item.finished_at = Status.FAILED, timezone.now()
        item.attempts += 1
        item.next_attempt_at = timezone.now() + LEASE
        item.save()
    return item


def process_one():
    item = claim()
    if item is None:
        return False
    if item.status == Status.QUEUED:
        try:
            _analyse(item)
        except Exception as exc:
            # The class only: the error text could contain the student's words.
            logger.warning("Analysis %s failed: %s", item.pk, type(exc).__name__)
            index.reset()
            similar.reset()
            _try_later(item)
    return True


def _try_later(item):
    last = item.attempts >= MAX_ATTEMPTS
    QueryAnalysis.objects.filter(pk=item.pk, status=Status.QUEUED).update(
        status=Status.FAILED if last else Status.QUEUED,
        finished_at=timezone.now() if last else None,
        next_attempt_at=timezone.now() + timedelta(minutes=2**item.attempts),
    )


def _analyse(item):
    query = HelpdeskQuery.objects.get(pk=item.query_id)
    categories = {
        category.name: category
        for category in QueryCategory.objects.filter(
            is_active=True, department__is_active=True
        ).select_related("department")
    }
    names = {name: category.department.name for name, category in categories.items()}
    result = generate(
        "analysis",
        analysis_messages(query.subject, query.description, names),
        analysis_schema(list(names)),
        query,
    )
    matches = similar.find(query)
    with transaction.atomic():
        # The same order as the workflow: the query row first.
        HelpdeskQuery.objects.select_for_update().get(pk=query.pk)
        item = QueryAnalysis.objects.select_for_update().get(pk=item.pk)
        if item.status != Status.QUEUED:
            return
        item.suggested_category = categories.get(result.category)
        danger = in_danger(f"{query.subject}\n{query.description}")
        item.suggested_priority = "urgent" if danger else result.priority
        item.sentiment = result.sentiment
        item.raw_output = result.model_dump()
        item.status, item.finished_at = Status.DONE, timezone.now()
        item.save()
        QuerySimilarityMatch.objects.filter(query=query).delete()
        QuerySimilarityMatch.objects.bulk_create(
            QuerySimilarityMatch(query=query, similar_id=pk, score=score) for pk, score in matches
        )
        if item.reviewed_by_id is None:
            workflow.apply_suggestion(
                query.pk, category=item.suggested_category, priority=item.suggested_priority
            )
