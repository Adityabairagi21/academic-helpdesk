"""Finds earlier queries about the same matter."""

from functools import lru_cache

from django.conf import settings

from apps.helpdesk.models import HelpdeskQuery
from apps.knowledge import index
from services.vector_store.chroma import ChromaStore

# The store groups vectors by an owner. Queries all share one; MySQL decides who sees which.
GROUP = 1
LIMIT = 10
# Below this, two queries only share a general topic.
MINIMUM = 0.6


@lru_cache
def store():
    name = f"{settings.CHROMA_PREFIX}-queries-{index.embedder().key}"
    return ChromaStore(settings.CHROMA_HOST, settings.CHROMA_PORT, name)


def reset():
    store.cache_clear()


def find(query):
    """[(query id, score)]. Also stores this query, so later ones can find it."""
    vector = index.embedder().embed([f"{query.subject}\n{query.description}"[:3000]])[0]
    store().upsert(GROUP, [str(query.pk)], [vector])
    near = [
        (int(key), score)
        for key, score in store().query(vector, LIMIT + 1, [GROUP])
        if int(key) < query.pk and score >= MINIMUM
    ][:LIMIT]
    known = set(
        HelpdeskQuery.objects.filter(pk__in=[pk for pk, _ in near]).values_list("pk", flat=True)
    )
    return [(pk, score) for pk, score in near if pk in known]
