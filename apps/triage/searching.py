"""Document search for staff: the passages only, no written answer."""

import logging

from django.conf import settings

from apps.assistant import retrieval
from apps.knowledge import index
from apps.knowledge.selectors import usable_chunks

from .models import DocumentSearch

logger = logging.getLogger(__name__)
Status = DocumentSearch.Status


def run(search_id):
    search = DocumentSearch.objects.select_related("user").get(pk=search_id)
    if search.status != Status.QUEUED:
        return
    found, status = [], Status.DONE
    try:
        found = [
            [item.chunk.pk, round(item.score, 4)]
            for item in retrieval.search(search.user, search.text)
            if item.score >= settings.EVIDENCE_THRESHOLD
        ]
    except Exception as exc:
        logger.error("Search %s failed: %s", search_id, type(exc).__name__)
        index.reset()
        status = Status.FAILED
    DocumentSearch.objects.filter(pk=search_id, status=Status.QUEUED).update(
        status=status, found=found
    )


def results(search, reader):
    """The passages this person may read now, best first."""
    chunks = (
        usable_chunks(reader)
        .select_related("version__document")
        .in_bulk([pk for pk, _ in search.found])
    )
    return [
        {"chunk": chunks[pk], "pages": retrieval.pages(chunks[pk]), "score": score}
        for pk, score in search.found
        if pk in chunks
    ]
