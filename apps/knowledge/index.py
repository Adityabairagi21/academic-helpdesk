"""The configured embedding model and vector store. Tests replace these two functions."""

from functools import lru_cache

from django.conf import settings

from services.document_processing.chunk import TARGET_TOKENS
from services.embeddings.model import Embedder
from services.vector_store.chroma import ChromaStore


@lru_cache
def embedder():
    model = settings.EMBEDDING_MODEL
    return Embedder(
        f"{settings.MODEL_DIR}/{model['name']}",
        model["name"],
        model["revision"],
        # Room for the section title that is embedded together with the text.
        chunk_tokens=TARGET_TOKENS * 2,
    )


@lru_cache
def store():
    # One collection per model, because vectors from two models cannot be compared.
    name = f"{settings.CHROMA_PREFIX}-{embedder().key}"
    return ChromaStore(settings.CHROMA_HOST, settings.CHROMA_PORT, name)


def reset():
    """Forget the connection after an error, because Chroma may have been recreated."""
    store.cache_clear()
