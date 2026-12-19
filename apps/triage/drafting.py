"""Writes a suggested reply for staff. Nothing here reaches the student."""

import logging
import time

from django.conf import settings
from django.db import transaction

from apps.ai.services import generate
from apps.assistant import retrieval
from apps.assistant.answering import passage
from apps.helpdesk.models import QueryMessage
from apps.knowledge import index
from apps.knowledge.selectors import usable_chunks
from services.answering.language import is_romanised_hindi
from services.answering.prompts import Answer, Rewrite, rewrite_messages
from services.answering.validation import check
from services.llm.client import LLMInvalid
from services.triage.prompts import draft_messages

from .models import QueryDraftSource, QueryResponseDraft

logger = logging.getLogger(__name__)
Status = QueryResponseDraft.Status
THREAD = 4


def run(draft_id):
    mine = QueryResponseDraft.objects.filter(pk=draft_id, status=Status.QUEUED)
    if not mine.update(status=Status.RUNNING):
        return
    draft = QueryResponseDraft.objects.select_related("query__student", "requested_by").get(
        pk=draft_id
    )
    started, text, sources = time.monotonic(), "", []
    try:
        text, sources = _write(draft)
        status = Status.READY if text else Status.EMPTY
    except Exception as exc:
        logger.error("Draft %s failed: %s", draft_id, type(exc).__name__)
        index.reset()
        status = Status.FAILED
    finish(draft, status, text, sources, int((time.monotonic() - started) * 1000))


def finish(draft, status, text="", sources=(), latency_ms=None):
    """Close a draft once. Later attempts change nothing."""
    with transaction.atomic():
        waiting = QueryResponseDraft.objects.filter(
            pk=draft.pk, status__in=QueryResponseDraft.WAITING
        )
        if waiting.update(status=status, generated_text=text, latency_ms=latency_ms):
            QueryDraftSource.objects.bulk_create(sources)


def _evidence(draft, search):
    """Passages that the student and the staff member may both read.

    The reply goes to the student, so it must not rest on a document meant only for staff.
    """
    found = retrieval.search(draft.query.student, search)
    found = [item for item in found if item.score >= settings.EVIDENCE_THRESHOLD]
    readable = set(
        usable_chunks(draft.requested_by)
        .filter(pk__in=[item.chunk.pk for item in found])
        .values_list("pk", flat=True)
    )
    return [item for item in found if item.chunk.pk in readable][: settings.EVIDENCE_PASSAGES]


def _write(draft):
    query = draft.query
    search = f"{query.subject}\n{query.description}"[:1000]
    if is_romanised_hindi(search):
        try:
            search = generate("rewrite", rewrite_messages(search, []), Rewrite, draft).search_text()
        except LLMInvalid:
            pass
    evidence = _evidence(draft, search)
    if not evidence:
        return "", []
    passages = [passage(item.chunk) for item in evidence]
    recent = QueryMessage.objects.filter(query=query).order_by("-id")[:THREAD]
    thread = [
        ("Student" if message.sender_role == "student" else "Staff", message.body)
        for message in reversed(recent)
    ]
    asked = "\n".join([query.subject, query.description, *(text for _, text in thread)])
    problem = ""
    for _ in range(2):
        prompt = draft_messages(query.subject, query.description, thread, passages, problem)
        try:
            answer = generate("draft", prompt, Answer, draft)
        except LLMInvalid:
            problem = "It did not have the required form."
            continue
        if not answer.answerable:
            break
        text, citations, problem = check(answer, asked, passages)
        if text:
            cited = [evidence[number - 1].chunk for number in citations]
            return text, [_source(draft, n, chunk) for n, chunk in enumerate(cited, start=1)]
        logger.info("Draft %s was rejected", draft.pk)
    return "", []


def _source(draft, number, chunk):
    document = chunk.version.document
    return QueryDraftSource(
        draft=draft,
        document=document,
        citation_no=number,
        title_snapshot=document.title,
        version_snapshot=chunk.version.version_no,
        section_snapshot=chunk.section,
        page_snapshot=retrieval.pages(chunk),
        excerpt_snapshot=chunk.content,
    )
