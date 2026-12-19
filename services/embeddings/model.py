"""The embedding model. Only the document and chat workers may load it."""

from functools import cached_property

BATCH_SIZE = 4


class Embedder:
    def __init__(self, path, name, revision, *, chunk_tokens):
        self.path, self.name, self.revision = path, name, revision
        self.chunk_tokens = chunk_tokens

    @property
    def key(self):
        """Names the exact model, so vectors from different models are never mixed."""
        return f"{self.name.split('/')[-1]}-{self.revision[:8]}"

    @cached_property
    def _model(self):
        from sentence_transformers import SentenceTransformer

        model = SentenceTransformer(self.path, device="cpu", local_files_only=True)
        if model.max_seq_length < self.chunk_tokens:
            # Otherwise the end of every chunk would be ignored without any error.
            raise RuntimeError(
                f"{self.name} reads {model.max_seq_length} tokens, but chunks can have "
                f"{self.chunk_tokens}."
            )
        return model

    def count_tokens(self, text):
        return len(self._model.tokenizer(text, add_special_tokens=False)["input_ids"])

    def embed(self, texts):
        vectors = self._model.encode(
            list(texts), batch_size=BATCH_SIZE, normalize_embeddings=True, show_progress_bar=False
        )
        return [vector.tolist() for vector in vectors]
