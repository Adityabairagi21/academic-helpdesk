"""Scores how well each passage answers a question. Only the chat worker may load it."""

from functools import cached_property

BATCH_SIZE = 4
MAX_TOKENS = 1024


class Reranker:
    def __init__(self, path):
        self.path = path

    @cached_property
    def _model(self):
        from sentence_transformers import CrossEncoder

        return CrossEncoder(self.path, device="cpu", local_files_only=True, max_length=MAX_TOKENS)

    def score(self, question, passages):
        """One number from 0 to 1 for each passage."""
        if not passages:
            return []
        pairs = [(question, passage) for passage in passages]
        scores = self._model.predict(pairs, batch_size=BATCH_SIZE, show_progress_bar=False)
        return [float(score) for score in scores]
