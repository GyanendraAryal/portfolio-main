"""
Helpers for enqueueing and immediately triggering resume indexing after upload.

Uses the durable ResumeIndexJob outbox table + a daemon thread scheduled via
`transaction.on_commit(...)` so:
  - Uploads return fast without blocking HTTP requests on HF/Pinecone latency.
  - Embeddings are pushed to Pinecone right after uploading from Admin.
  - If the thread fails or the server restarts, the pending job stays in
    Postgres for automatic retry by cron (`POST /api/cron/resume-index/`) or
    `python manage.py index_resume --all`.
  - `SELECT FOR UPDATE SKIP LOCKED` inside `index_resume` guarantees concurrent
    triggers never double-process the same job.
"""

from __future__ import annotations

import logging
import threading

from django.conf import settings
from django.core.management import call_command
from django.db import close_old_connections, transaction

logger = logging.getLogger(__name__)


def enqueue_index_job(content_hash: str) -> None:
    """Insert a pending ResumeIndexJob unless one is already pending/running."""
    from portfolio.models import ResumeIndexJob

    if not content_hash:
        return

    exists = ResumeIndexJob.objects.filter(
        content_hash=content_hash,
        status__in=("pending", "running"),
    ).exists()
    if not exists:
        ResumeIndexJob.objects.create(content_hash=content_hash, status="pending")


def _run_index_command() -> None:
    close_old_connections()
    try:
        call_command("index_resume", all=True)
    except Exception as exc:
        logger.error("Background resume indexing failed: %s", exc, exc_info=True)
    finally:
        close_old_connections()


def schedule_resume_indexing() -> bool:
    """
    Schedule `index_resume --all` in a daemon thread after the current DB
    transaction commits.

    Returns True if a background run was scheduled, False if skipped.
    """
    if not getattr(settings, "AUTO_INDEX_ON_UPLOAD", True):
        return False

    if not (
        getattr(settings, "PINECONE_API_KEY", "")
        and getattr(settings, "PINECONE_INDEX_NAME", "")
    ):
        logger.warning(
            "Auto-indexing skipped: PINECONE_API_KEY or PINECONE_INDEX_NAME is not configured."
        )
        return False

    def _start_thread() -> None:
        thread = threading.Thread(
            target=_run_index_command,
            name="resume-indexer",
            daemon=True,
        )
        thread.start()

    transaction.on_commit(_start_thread)
    return True

