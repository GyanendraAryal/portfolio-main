"""
Thread-safe in-process LRU response cache.

Keyed by: SHA-256( normalise(query) + ":" + active_version )
TTL: settings.RESPONSE_CACHE_TTL (default 3600 s)

Because `active_version` is part of the cache key, updating the active resume
automatically prevents stale answers from being served even across separate
Gunicorn workers or CLI re-index runs.
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections import OrderedDict
from typing import Optional

from django.conf import settings

_store: OrderedDict[str, tuple[str, float, str]] = OrderedDict()  # key -> (answer, expires_at, version)
_lock = threading.Lock()
_MAX_ENTRIES = 256


def _cache_key(query: str, active_version: str) -> str:
    normalised = " ".join(query.lower().split())
    raw = f"{normalised}:{active_version}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _ttl() -> int:
    return int(getattr(settings, "RESPONSE_CACHE_TTL", 3600))


def get_cached_answer(query: str, active_version: str) -> Optional[str]:
    """Return a cached answer or None if not found / expired."""
    key = _cache_key(query, active_version)
    with _lock:
        entry = _store.get(key)
        if entry is None:
            return None
        answer, expires_at, _ = entry
        if time.monotonic() > expires_at:
            del _store[key]
            return None
        _store.move_to_end(key)
        return answer


def set_cached_answer(query: str, active_version: str, answer: str) -> None:
    """Store an answer in the cache with true LRU eviction."""
    key = _cache_key(query, active_version)
    expires_at = time.monotonic() + _ttl()
    with _lock:
        _store[key] = (answer, expires_at, active_version)
        _store.move_to_end(key)
        while len(_store) > _MAX_ENTRIES:
            _store.popitem(last=False)


def invalidate_version(active_version: str) -> int:
    """Remove all cache entries belonging to a specific resume version."""
    with _lock:
        stale_keys = [k for k, (_, _, ver) in _store.items() if ver == active_version]
        for key in stale_keys:
            del _store[key]
        return len(stale_keys)
