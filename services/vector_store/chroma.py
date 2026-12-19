"""Chroma holds vectors and ids only. MySQL decides which of them may be used."""


class ChromaStore:
    def __init__(self, host, port, collection):
        self.host, self.port, self.name = host, port, collection
        self._collection = None

    @property
    def collection(self):
        if self._collection is None:
            import chromadb
            from chromadb.config import Settings

            client = chromadb.HttpClient(
                host=self.host, port=self.port, settings=Settings(anonymized_telemetry=False)
            )
            self._collection = client.get_or_create_collection(
                self.name, embedding_function=None, configuration={"hnsw": {"space": "cosine"}}
            )
        return self._collection

    def version_ids(self, version_id):
        return set(self.collection.get(where={"version_id": version_id}, include=[])["ids"])

    def upsert(self, version_id, ids, vectors):
        self.collection.upsert(
            ids=ids, embeddings=vectors, metadatas=[{"version_id": version_id}] * len(ids)
        )

    def query(self, vector, limit, version_ids):
        """[(id, similarity)], best first, from these versions only."""
        if not version_ids:
            return []
        found = self.collection.query(
            query_embeddings=[vector],
            n_results=limit,
            where={"version_id": {"$in": list(version_ids)}},
            include=["distances"],
        )
        return [
            (key, 1 - distance)
            for key, distance in zip(found["ids"][0], found["distances"][0], strict=True)
        ]

    def delete(self, ids):
        if ids:
            self.collection.delete(ids=list(ids))

    def delete_version(self, version_id):
        self.collection.delete(where={"version_id": version_id})
