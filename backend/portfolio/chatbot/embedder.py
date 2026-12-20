"""
LangChain Embeddings wrapper backed by a LOCAL sentence-transformers model
(sentence-transformers/all-MiniLM-L6-v2, 384 dimensions, Cosine).

No remote inference API calls. The model is downloaded from Hugging Face Hub
on first use and cached locally, so there is no per-request inference billing.
Includes a thread-safe LRU in-process cache keyed by SHA-256 of the
normalised text.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from collections import OrderedDict
from functools import lru_cache

from django.conf import settings
from langchain_core.embeddings import Embeddings

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
VECTOR_SIZE = 384
_CACHE_MAX = 512
_BATCH_SIZE = 32


def _cache_key(text: str) -> str:
    normalised = " ".join(text.lower().split())
    return hashlib.sha256(normalised.encode()).hexdigest()


class CachedHFEmbeddings(Embeddings):
    """LangChain Embeddings subclass backed by a local model, with LRU caching.

    The class name is kept so existing imports keep working.
    """

    def __init__(
        self,
        model: str | None = None,
        cache_max: int = _CACHE_MAX,
        batch_size: int = _BATCH_SIZE,
    ) -> None:
        # Reuses the existing HF_EMBEDDING_MODEL setting. It must name the
        # same model that produced the vectors already in Pinecone.
        self.model_name = model or getattr(settings, "HF_EMBEDDING_MODEL", DEFAULT_MODEL)
        self._cache_max = cache_max
        self._batch_size = batch_size
        self._cache: OrderedDict[str, list[float]] = OrderedDict()
        self._lock = threading.Lock()
        self._model = None
        self._model_lock = threading.Lock()

    def _get_model(self):
        # Load lazily, once per process, so imports stay cheap.
        if self._model is None:
            with self._model_lock:
                if self._model is None:
                    from sentence_transformers import SentenceTransformer

                    logger.info("Loading local embedding model %s", self.model_name)
                    self._model = SentenceTransformer(self.model_name)
        return self._model

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        results: list[list[float] | None] = [None] * len(texts)
        uncached_indices: list[int] = []
        uncached_texts: list[str] = []

        with self._lock:
            for idx, text in enumerate(texts):
                key = _cache_key(text)
                cached = self._cache.get(key)
                if cached is not None:
                    self._cache.move_to_end(key)
                    results[idx] = cached
                else:
                    uncached_indices.append(idx)
                    uncached_texts.append(text)

        if uncached_texts:
            try:
                vectors = self._get_model().encode(
                    uncached_texts,
                    batch_size=self._batch_size,
                    normalize_embeddings=True,
                    convert_to_numpy=True,
                ).tolist()
            except Exception as exc:
                logger.error("Local embedding error: %s", exc, exc_info=True)
                raise

            if len(vectors) != len(uncached_texts):
                raise ValueError(
                    f"Expected {len(uncached_texts)} embeddings, got {len(vectors)}."
                )
            if vectors and len(vectors[0]) != VECTOR_SIZE:
                raise ValueError(
                    f"Model returned {len(vectors[0])}-dim vectors; expected {VECTOR_SIZE}."
                )

            with self._lock:
                for idx, vec in zip(uncached_indices, vectors):
                    key = _cache_key(texts[idx])
                    self._cache[key] = vec
                    self._cache.move_to_end(key)
                    while len(self._cache) > self._cache_max:
                        self._cache.popitem(last=False)
                    results[idx] = vec

        return [vec for vec in results if vec is not None]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


@lru_cache(maxsize=1)
def get_embeddings() -> CachedHFEmbeddings:
    """Return a cached LangChain Embeddings instance."""
    return CachedHFEmbeddings()


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Convenience wrapper around get_embeddings().embed_documents()."""
    return get_embeddings().embed_documents(texts)


def embed_query(text: str) -> list[float]:
    """Convenience wrapper around get_embeddings().embed_query()."""
    return get_embeddings().embed_query(text)
