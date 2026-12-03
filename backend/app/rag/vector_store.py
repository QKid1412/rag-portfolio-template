from __future__ import annotations

from typing import TYPE_CHECKING

import chromadb
from chromadb.api.models.Collection import Collection
from chromadb.config import Settings as ChromaSettings
from openai import OpenAI

from app.config import settings
from app.services.document_parser import Chunk
from app.services.ai_config import resolve_ai_config

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.rag.evidence import TermWeights

_local_embedder = None


class LocalEmbedderUnavailable(RuntimeError):
    """Raised when local embeddings are needed but not installed."""


def _get_local_embedder():
    global _local_embedder
    if _local_embedder is None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            # This is the default path for a fresh clone with no API key, so
            # the message has to say exactly what to do rather than surfacing
            # a bare ImportError from three frames down.
            raise LocalEmbedderUnavailable(
                "Local embeddings are not installed, and no OpenAI API key is "
                "configured — so there is no way to index or search documents.\n"
                "Fix either one:\n"
                "  • pip install -r backend/requirements-local.txt   "
                "(large download, works offline)\n"
                "  • or set an API key in .env or the admin console "
                "(Console → Provider & key)"
            ) from exc

        # device is pinned rather than inferred. Left to itself, recent torch
        # builds the model on the meta device and then moves it, which fails
        # with "Cannot copy out of meta tensor" inside a uvicorn --reload
        # worker on Windows -- i.e. exactly the default dev setup for someone
        # running with no API key. Naming the device skips that path.
        _local_embedder = SentenceTransformer("all-MiniLM-L6-v2", device="cpu")
    return _local_embedder


class EmbeddingService:
    """Embeds text with OpenAI, or locally when no usable key is configured."""

    def __init__(self) -> None:
        config = resolve_ai_config()
        self.use_local = config.embeddings_are_local
        self.signature = config.embedding_signature
        self.model = config.embedding_model
        self._openai: OpenAI | None = None
        if not self.use_local and config.openai_usable:
            self._openai = OpenAI(api_key=config.api_key)

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if self.use_local:
            model = _get_local_embedder()
            vectors = model.encode(texts, show_progress_bar=False)
            return [v.tolist() for v in vectors]
        if not self._openai:
            raise RuntimeError(
                "OpenAI API key required for embeddings. "
                "Set OPENAI_API_KEY or USE_LOCAL_EMBEDDINGS=true."
            )
        response = self._openai.embeddings.create(model=self.model, input=texts)
        return [item.embedding for item in response.data]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_texts([text])[0]


_embedding_service: EmbeddingService | None = None
_embedding_signature: str | None = None


def get_embedding_service() -> EmbeddingService:
    """Shared embedder, rebuilt when the configured embedding model changes."""
    global _embedding_service, _embedding_signature
    wanted = resolve_ai_config().embedding_signature
    if _embedding_service is None or _embedding_signature != wanted:
        _embedding_service = EmbeddingService()
        _embedding_signature = wanted
    return _embedding_service


def reset_embedding_service() -> None:
    global _embedding_service, _embedding_signature
    _embedding_service, _embedding_signature = None, None


class VectorStore:
    def __init__(self) -> None:
        settings.chroma_dir.mkdir(parents=True, exist_ok=True)
        self.client = chromadb.PersistentClient(
            path=str(settings.chroma_dir),
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        self.collection: Collection = self.client.get_or_create_collection(
            name=settings.collection_name,
            metadata={"hnsw:space": "cosine"},
        )
        self._weights = None
        self._weights_key: int | None = None

    @property
    def embedder(self) -> EmbeddingService:
        return get_embedding_service()

    def add_chunks(
        self,
        document_id: str,
        filename: str,
        chunks: list[Chunk] | list[str],
    ) -> int:
        """Embed and store one document's chunks.

        Each chunk keeps its identity (`document_id:index`), its document,
        and the heading it sat under. The level is deliberately *not* stored
        here: it lives in the registry, so moving a document between levels
        never needs re-embedding, and access is enforced by document id.
        """
        if not chunks:
            return 0
        items = [c if isinstance(c, Chunk) else Chunk(text=c) for c in chunks]

        ids = [f"{document_id}:{i}" for i in range(len(items))]
        metadatas = [
            {
                "document_id": document_id,
                "filename": filename,
                "chunk_index": i,
                "section": item.section,
                "title": item.title,
            }
            for i, item in enumerate(items)
        ]
        embeddings = self.embedder.embed_texts([item.embedding_text() for item in items])
        self.collection.add(
            ids=ids,
            documents=[item.text for item in items],
            metadatas=metadatas,
            embeddings=embeddings,
        )
        return len(items)

    def delete_document(self, document_id: str) -> None:
        existing = self.collection.get(where={"document_id": document_id})
        if existing["ids"]:
            self.collection.delete(ids=existing["ids"])

    def query(
        self,
        question: str,
        top_k: int | None = None,
        allowed_document_ids: list[str] | None = None,
    ) -> list[dict]:
        """Search the collection, optionally restricted to specific documents.

        `allowed_document_ids` is pushed into the vector search as a metadata
        filter, so locked documents are excluded before ranking rather than
        removed afterwards. An empty list means "nothing is searchable" and
        short-circuits to no results — it must never fall through to an
        unfiltered search.
        """
        if allowed_document_ids is not None and not allowed_document_ids:
            return []

        k = top_k or settings.retrieval_top_k
        where = (
            {"document_id": {"$in": allowed_document_ids}}
            if allowed_document_ids is not None
            else None
        )

        query_embedding = self.embedder.embed_query(question)
        results = self.collection.query(
            query_embeddings=[query_embedding],
            n_results=k,
            where=where,
            include=["documents", "metadatas", "distances"],
        )

        hits: list[dict] = []
        if not results["ids"] or not results["ids"][0]:
            return hits

        for i, chunk_id in enumerate(results["ids"][0]):
            metadata = results["metadatas"][0][i] or {}
            distance = results["distances"][0][i]
            hits.append(
                {
                    "id": chunk_id,
                    "text": results["documents"][0][i],
                    "document_id": metadata.get("document_id", ""),
                    "filename": metadata.get("filename", "unknown"),
                    "chunk_index": metadata.get("chunk_index", 0),
                    "section": metadata.get("section", ""),
                    "title": metadata.get("title", ""),
                    "score": round(1 - distance, 4),
                }
            )
        return hits

    def term_weights(self) -> "TermWeights":
        """IDF over every chunk in the index, rebuilt when the index changes.

        Keyed on the set of chunk ids, which changes whenever a document is
        added, removed, or re-indexed. Portfolio indexes are small — hundreds
        of chunks — so rebuilding is milliseconds and happens rarely.
        """
        from app.rag.evidence import TermWeights, chunk_label

        data = self.collection.get(include=["documents", "metadatas"])
        key = hash(tuple(sorted(data["ids"])))
        if self._weights is None or self._weights_key != key:
            texts = [
                chunk_label({**(meta or {}), "text": doc or ""})
                for doc, meta in zip(data["documents"], data["metadatas"])
            ]
            self._weights = TermWeights.from_texts(texts)
            self._weights_key = key
        return self._weights

    def count_chunks(self) -> int:
        return self.collection.count()
