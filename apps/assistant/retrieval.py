"""Finds the passages a person may read that best answer a question."""

from dataclasses import dataclass
from functools import lru_cache

from django.conf import settings
from django.db.models import FloatField
from django.db.models.expressions import Func, Value

from apps.knowledge import index
from apps.knowledge.models import DocumentChunk
from apps.knowledge.selectors import usable_chunks, usable_versions
from services.reranking.model import Reranker
from services.retrieval.fusion import fuse

PER_SEARCH = 30


@lru_cache
def reranker():
    return Reranker(f"{settings.MODEL_DIR}/{settings.RERANKER_MODEL['name']}")


@dataclass(frozen=True)
class Found:
    chunk: DocumentChunk
    score: float


class Match(Func):
    """MySQL full-text relevance of `content` for a question."""

    output_field = FloatField()

    def __init__(self, question):
        super().__init__("content", Value(question))

    def as_sql(self, compiler, connection, **extra):
        column, text = self.source_expressions
        column_sql, column_params = compiler.compile(column)
        text_sql, text_params = compiler.compile(text)
        sql = f"MATCH ({column_sql}) AGAINST ({text_sql} IN NATURAL LANGUAGE MODE)"
        return sql, (*column_params, *text_params)


def search(user, question):
    """Passages with their scores, best first.

    The two searches only suggest candidates. Each one is read again from MySQL through
    usable_chunks(), which is what decides whether this person may see it.
    """
    versions = list(usable_versions(user).values_list("pk", flat=True))
    if not versions:
        return []
    vector = index.embedder().embed([question])[0]
    similar = [key for key, _ in index.store().query(vector, PER_SEARCH, versions)]
    keyword = (
        usable_chunks(user)
        .annotate(relevance=Match(question))
        .filter(relevance__gt=0)
        .order_by("-relevance")
        .values_list("vector_id", flat=True)[:PER_SEARCH]
    )
    candidates = fuse(similar, list(keyword))
    allowed = {
        chunk.vector_id: chunk
        for chunk in usable_chunks(user)
        .filter(vector_id__in=candidates)
        .select_related("version__document")
    }
    chunks = [allowed[key] for key in candidates if key in allowed]
    chunks = chunks[: settings.RERANK_CANDIDATES]
    scores = reranker().score(question, [passage_text(chunk) for chunk in chunks])
    found = [Found(chunk, score) for chunk, score in zip(chunks, scores, strict=True)]
    return sorted(found, key=lambda item: item.score, reverse=True)


def passage_text(chunk):
    if not chunk.section or chunk.section in chunk.content:
        return chunk.content
    return f"{chunk.section}\n{chunk.content}"


def pages(chunk):
    if chunk.page_start is None:
        return ""
    if chunk.page_start == chunk.page_end:
        return f"page {chunk.page_start}"
    return f"pages {chunk.page_start}-{chunk.page_end}"
