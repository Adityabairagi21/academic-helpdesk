"""Answers one question. Runs only in the chat worker.

Nothing the model writes is shown before it has been checked against the passages it cites.
"""

import logging
import time
import unicodedata

from django.conf import settings
from django.db import transaction

from apps.ai.services import generate
from apps.knowledge import index
from apps.knowledge.selectors import usable_chunks
from services.answering.language import is_romanised_hindi
from services.answering.personal import asks_for_personal_record
from services.answering.prompts import (
    Answer,
    Passage,
    Rewrite,
    answer_messages,
    rewrite_messages,
)
from services.answering.untrusted import without_orders
from services.answering.validation import check
from services.llm.client import LLMInvalid

from . import retrieval
from .models import ChatMessage, ChatMessageSource

logger = logging.getLogger(__name__)
Outcome, Status = ChatMessage.Outcome, ChatMessage.Status

HISTORY = 3
TEXT = {
    Outcome.INSUFFICIENT: (
        "I could not find an answer to this in the official documents you can read. "
        "You can send it to the helpdesk and the department will reply."
    ),
    Outcome.PERSONAL: (
        "I cannot see personal records such as marks, attendance or dues. "
        "Please send a query to the helpdesk and the department will check for you."
    ),
    Outcome.FAILED: (
        "The assistant is not available right now. Try again in a few minutes, "
        "or send your question to the helpdesk."
    ),
}


class Finished(Exception):
    """Another process has already closed this message, for example because it took too long."""


def run(message_id):
    mine = ChatMessage.objects.filter(pk=message_id, status=Status.QUEUED)
    if not mine.update(status=Status.RUNNING, stage="searching"):
        return
    message = ChatMessage.objects.select_related("question", "session__user").get(pk=message_id)
    started = time.monotonic()
    try:
        outcome, text, sources = _answer(message)
    except Finished:
        return
    except Exception as exc:
        # The class only: the error text could contain the student's question.
        logger.error("Answer %s failed: %s", message_id, type(exc).__name__)
        index.reset()
        outcome, text, sources = Outcome.FAILED, TEXT[Outcome.FAILED], []
    message.latency_ms = int((time.monotonic() - started) * 1000)
    finish(message, outcome, text, sources)


def finish(message, outcome, text=None, sources=()):
    """Close a message once. Later attempts change nothing."""
    with transaction.atomic():
        still_open = ChatMessage.objects.filter(pk=message.pk).exclude(status=Status.DONE)
        changed = still_open.update(
            status=Status.DONE,
            stage="",
            outcome=outcome,
            content=text or TEXT[outcome],
            rewritten_question=message.rewritten_question[:500],
            top_score=message.top_score,
            latency_ms=message.latency_ms,
        )
        if changed:
            ChatMessageSource.objects.bulk_create(sources)


def _stage(message, name):
    running = ChatMessage.objects.filter(pk=message.pk, status=Status.RUNNING)
    if not running.update(stage=name):
        raise Finished


def _simple(outcome):
    return outcome, TEXT[outcome], []


def _answer(message):
    user = message.session.user
    question = " ".join(unicodedata.normalize("NFC", message.question.content).split())
    if asks_for_personal_record(question):
        return _simple(Outcome.PERSONAL)
    searched = _prepare(message, question)
    if asks_for_personal_record(searched):
        return _simple(Outcome.PERSONAL)
    found = retrieval.search(user, searched)
    message.top_score = found[0].score if found else None
    _stage(message, "checking")
    evidence = [item for item in found if item.score >= settings.EVIDENCE_THRESHOLD]
    evidence = evidence[: settings.EVIDENCE_PASSAGES]
    if not evidence:
        return _simple(Outcome.INSUFFICIENT)
    _stage(message, "writing")
    passages = [passage(item.chunk) for item in evidence]
    text, citations = _write(message, question, searched, passages)
    if not text:
        return _simple(Outcome.INSUFFICIENT)
    _stage(message, "verifying")
    cited = [evidence[number - 1] for number in citations]
    # A document can be replaced or hidden while the answer is being written.
    keys = {item.chunk.pk for item in cited}
    if usable_chunks(user).filter(pk__in=keys).count() != len(keys):
        return _simple(Outcome.FAILED)
    sources = [_source(message, n, item) for n, item in enumerate(cited, start=1)]
    return Outcome.ANSWERED, text, sources


def _prepare(message, question):
    """The question to search with: complete on its own, and in English if it was Hinglish."""
    earlier = (
        ChatMessage.objects.filter(
            session=message.session,
            outcome__in=[Outcome.ANSWERED, Outcome.INSUFFICIENT],
            pk__lt=message.pk,
        )
        .select_related("question")
        .order_by("-pk")[:HISTORY]
    )
    history = [(item.question.content, item.content) for item in reversed(earlier)]
    if not history and not is_romanised_hindi(question):
        return question
    try:
        rewrite = generate("rewrite", rewrite_messages(question, history), Rewrite, message)
    except LLMInvalid:
        return question
    message.rewritten_question = rewrite.search_text()
    return message.rewritten_question


def _write(message, question, searched, passages):
    """A checked answer with its citations, or nothing after two attempts."""
    problem = ""
    for _ in range(2):
        prompt = answer_messages(question, passages, problem, english=searched)
        try:
            answer = generate("answer", prompt, Answer, message)
        except LLMInvalid:
            problem = "It did not have the required form."
            continue
        if not answer.answerable:
            return "", []
        text, citations, problem = check(answer, f"{question} {searched}", passages)
        if text:
            return text, citations
        logger.info("Answer %s was rejected", message.pk)
    return "", []


def passage(chunk):
    version = chunk.version
    return Passage(
        title=version.document.title,
        version=version.version_no,
        valid_from=f"{version.effective_from:%d %B %Y}",
        section=chunk.section,
        pages=retrieval.pages(chunk),
        text=without_orders(chunk.content),
    )


def _source(message, number, item):
    chunk = item.chunk
    return ChatMessageSource(
        message=message,
        chunk=chunk,
        document=chunk.version.document,
        citation_no=number,
        title_snapshot=chunk.version.document.title,
        version_snapshot=chunk.version.version_no,
        section_snapshot=chunk.section,
        page_snapshot=retrieval.pages(chunk),
        excerpt_snapshot=chunk.content,
        rerank_score=item.score,
    )
