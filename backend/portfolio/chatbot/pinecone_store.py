"""
LangChain VectorStore wrapper backed directly by the official `pinecone` SDK.

Inherits from `langchain_core.vectorstores.VectorStore` so it plugs straight
into LangChain retrievers and LCEL chains (`retriever | format_docs`) while
working across Python 3.12, 3.13, and 3.14 (without needing `langchain-pinecone`,
which pins Requires-Python <3.14).

Index spec:
  name:        settings.PINECONE_INDEX_NAME
  vector size: 384  (sentence-transformers/all-MiniLM-L6-v2)
  metric:      cosine

Namespace strategy:
  Each resume version (SHA-256 hex) lives in its own Pinecone namespace
  (`{PINECONE_NAMESPACE_PREFIX}{resume_version}`). This works reliably on
  Pinecone Serverless free-tier indexes (which don't support metadata-filtered
  deletes), guarantees zero mixing between resume versions, and allows atomic
  cleanup via `delete(delete_all=True, namespace=old_ns)`.
"""

from __future__ import annotations

import logging
from typing import Any, Iterable, Optional

from django.conf import settings
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.vectorstores import VectorStore

from .chunker import document_id
from .embedder import VECTOR_SIZE, get_embeddings

logger = logging.getLogger(__name__)

TEXT_KEY = "text"
UPSERT_BATCH_SIZE = 100


def _similarity_threshold() -> float:
    return float(getattr(settings, "CHAT_SIMILARITY_THRESHOLD", 0.30))


def _top_k() -> int:
    return int(getattr(settings, "CHAT_TOP_K", 5))


def _index_name() -> str:
    name = getattr(settings, "PINECONE_INDEX_NAME", "")
    if not name:
        raise ValueError("PINECONE_INDEX_NAME is not configured.")
    return name


def _namespace(resume_version: str) -> str:
    prefix = getattr(settings, "PINECONE_NAMESPACE_PREFIX", "")
    return f"{prefix}{resume_version}"


def _get_pinecone_client():
    from pinecone import Pinecone

    api_key = getattr(settings, "PINECONE_API_KEY", "")
    if not api_key:
        raise ValueError("PINECONE_API_KEY is not configured.")
    return Pinecone(api_key=api_key)


def _get_index():
    pc = _get_pinecone_client()
    return pc.Index(_index_name())


def _extract_attr(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


class ResumePineconeVectorStore(VectorStore):
    """Lightweight LangChain VectorStore backed directly by the Pinecone SDK."""

    def __init__(
        self,
        index: Any,
        embedding: Embeddings,
        namespace: str,
        text_key: str = TEXT_KEY,
    ) -> None:
        self._index = index
        self._embedding = embedding
        self._namespace = namespace
        self._text_key = text_key

    @property
    def embeddings(self) -> Embeddings:
        return self._embedding

    def add_texts(
        self,
        texts: Iterable[str],
        metadatas: Optional[list[dict]] = None,
        ids: Optional[list[str]] = None,
        **kwargs: Any,
    ) -> list[str]:
        text_list = list(texts)
        if not text_list:
            return []

        meta_list = metadatas if metadatas is not None else [{} for _ in text_list]
        vectors = self._embedding.embed_documents(text_list)

        records = []
        result_ids = []
        for idx, (text, vec, meta) in enumerate(zip(text_list, vectors, meta_list)):
            vec_id = ids[idx] if ids and idx < len(ids) else str(idx)
            payload_meta = {**meta, self._text_key: text}
            records.append({
                "id": vec_id,
                "values": vec,
                "metadata": payload_meta,
            })
            result_ids.append(vec_id)

        for start in range(0, len(records), UPSERT_BATCH_SIZE):
            batch = records[start : start + UPSERT_BATCH_SIZE]
            self._index.upsert(vectors=batch, namespace=self._namespace)

        return result_ids

    def similarity_search_with_score(
        self,
        query: str,
        k: int = 5,
        filter: Optional[dict] = None,
        **kwargs: Any,
    ) -> list[tuple[Document, float]]:
        query_vector = self._embedding.embed_query(query)
        response = self._index.query(
            vector=query_vector,
            top_k=k,
            include_metadata=True,
            namespace=self._namespace,
            filter=filter,
        )

        matches = _extract_attr(response, "matches", []) or []
        results: list[tuple[Document, float]] = []
        for match in matches:
            metadata = dict(_extract_attr(match, "metadata", {}) or {})
            text = str(metadata.pop(self._text_key, ""))
            score = float(_extract_attr(match, "score", 0.0))
            results.append((Document(page_content=text, metadata=metadata), score))
        return results

    def similarity_search(
        self,
        query: str,
        k: int = 5,
        filter: Optional[dict] = None,
        **kwargs: Any,
    ) -> list[Document]:
        return [
            doc
            for doc, _ in self.similarity_search_with_score(query=query, k=k, filter=filter)
        ]

    @classmethod
    def from_texts(
        cls,
        texts: list[str],
        embedding: Embeddings,
        metadatas: Optional[list[dict]] = None,
        **kwargs: Any,
    ) -> "ResumePineconeVectorStore":
        index = kwargs.get("index") or _get_index()
        namespace = kwargs.get("namespace", "")
        store = cls(index=index, embedding=embedding, namespace=namespace)
        store.add_texts(texts=texts, metadatas=metadatas, ids=kwargs.get("ids"))
        return store


def ensure_index() -> None:
    """
    Verify the configured Pinecone index exists and matches the embedding
    model's dimension (384 for all-MiniLM-L6-v2).
    """
    pc = _get_pinecone_client()
    name = _index_name()

    if not pc.has_index(name):
        raise ValueError(
            f"Pinecone index '{name}' does not exist. "
            f"Create a {VECTOR_SIZE}-dim cosine index named '{name}' in Pinecone Console."
        )

    desc = pc.describe_index(name)
    dim = _extract_attr(desc, "dimension")

    if dim is not None and int(dim) != VECTOR_SIZE:
        raise ValueError(
            f"Pinecone index '{name}' has dimension {dim}, expected {VECTOR_SIZE} "
            f"for all-MiniLM-L6-v2. Recreate the index with dimension={VECTOR_SIZE} "
            f"and metric=cosine."
        )


def get_vector_store(active_version: str) -> ResumePineconeVectorStore:
    """Build a LangChain VectorStore scoped to `active_version`'s namespace."""
    return ResumePineconeVectorStore(
        index=_get_index(),
        embedding=get_embeddings(),
        namespace=_namespace(active_version),
    )


def index_documents(documents: list[Document]) -> int:
    """
    Upsert LangChain Documents into Pinecone under their resume version's namespace
    using deterministic UUID v5 IDs. Idempotent on re-index.
    """
    if not documents:
        return 0

    ensure_index()
    resume_version = str(documents[0].metadata["resume_version"])
    vector_store = get_vector_store(resume_version)
    ids = [document_id(doc) for doc in documents]
    vector_store.add_documents(documents=documents, ids=ids)
    logger.info(
        "Upserted %d documents into Pinecone index '%s' (namespace=%s)",
        len(documents),
        _index_name(),
        _namespace(resume_version)[:16],
    )
    return len(documents)


def get_retriever(
    active_version: str,
    top_k: int | None = None,
    score_threshold: float | None = None,
):
    """Return a namespace-scoped LangChain VectorStoreRetriever."""
    k = top_k if top_k is not None else _top_k()
    threshold = score_threshold if score_threshold is not None else _similarity_threshold()

    return get_vector_store(active_version).as_retriever(
        search_type="similarity_score_threshold",
        search_kwargs={
            "k": k,
            "score_threshold": threshold,
        },
    )


def retrieve_documents(
    query: str,
    active_version: str,
    top_k: int | None = None,
    score_threshold: float | None = None,
) -> list[tuple[Document, float]]:
    """
    Run namespace-scoped similarity search and return (Document, score) pairs
    at or above the configured similarity threshold.
    """
    k = top_k if top_k is not None else _top_k()
    threshold = score_threshold if score_threshold is not None else _similarity_threshold()

    results = get_vector_store(active_version).similarity_search_with_score(
        query=query,
        k=k,
    )
    return [(doc, float(score)) for doc, score in results if float(score) >= threshold]


def delete_old_version_points(active_version: str) -> None:
    """
    Delete all Pinecone namespaces belonging to older resume versions,
    keeping only `active_version`'s namespace.
    """
    prefix = getattr(settings, "PINECONE_NAMESPACE_PREFIX", "")
    active_ns = _namespace(active_version)
    index = _get_index()

    stats = index.describe_index_stats()
    namespaces = _extract_attr(stats, "namespaces", {}) or {}

    for ns in list(namespaces.keys()):
        if ns == active_ns:
            continue
        if prefix and not ns.startswith(prefix):
            continue
        try:
            index.delete(delete_all=True, namespace=ns)
            logger.info("Deleted old Pinecone namespace '%s'", ns[:24])
        except Exception as exc:
            logger.warning("Failed deleting Pinecone namespace '%s': %s", ns[:24], exc)


def delete_version_points(resume_version: str) -> None:
    """
    Delete all vectors in the namespace for `resume_version`.
    Called when the active resume is deleted.
    """
    ns = _namespace(resume_version)
    index = _get_index()
    try:
        index.delete(delete_all=True, namespace=ns)
        logger.info("Deleted Pinecone namespace '%s'", ns[:24])
    except Exception as exc:
        if "not found" in str(exc).lower() or "404" in str(exc):
            logger.debug("Pinecone namespace '%s' not found on delete", ns[:24])
            return
        raise
