"""
Management command: index_resume

Claims the oldest pending ResumeIndexJob, chunks the active resume PDF into
LangChain Documents, embeds & upserts them into Pinecone via PineconeVectorStore,
switches ResumeIndexState.active_version atomically, and cleans up stale namespaces.

Uses SELECT FOR UPDATE SKIP LOCKED so concurrent cron runs never process the
same job.

Usage:
  python manage.py index_resume                 # process one pending job (cron)
  python manage.py index_resume --all           # process all pending jobs
  python manage.py index_resume --recover-stale # reset old 'running' jobs first
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 5


class Command(BaseCommand):
    help = "Process pending resume index jobs using the LangChain RAG pipeline."

    def add_arguments(self, parser):
        parser.add_argument(
            "--all",
            action="store_true",
            help="Process all pending jobs, not just the oldest one.",
        )
        parser.add_argument(
            "--recover-stale",
            action="store_true",
            help="Reset stuck 'running' jobs older than RESUME_INDEX_STALE_MINUTES back to 'pending'.",
        )

    def handle(self, *args, **options):
        from portfolio.chatbot.cache import invalidate_version
        from portfolio.chatbot.chunker import chunk_resume
        from portfolio.chatbot.pinecone_store import delete_old_version_points, index_documents
        from portfolio.models import Resume, ResumeIndexJob, ResumeIndexState

        if options.get("recover_stale", False):
            stale_minutes = int(getattr(settings, "RESUME_INDEX_STALE_MINUTES", 10))
            cutoff = timezone.now() - timedelta(minutes=stale_minutes)
            recovered = ResumeIndexJob.objects.filter(
                status="running",
                created_at__lt=cutoff,
            ).update(status="pending", last_error="Recovered stale running job.")
            if recovered:
                self.stdout.write(f"Recovered {recovered} stale running job(s).")

        process_all = options.get("all", False)
        processed = 0
        attempted_ids: set[int] = set()

        while True:
            # ── Claim one pending job ────────────────────────────────────────
            with transaction.atomic():
                job = (
                    ResumeIndexJob.objects.select_for_update(skip_locked=True)
                    .filter(status="pending")
                    .exclude(pk__in=attempted_ids)
                    .order_by("created_at")
                    .first()
                )

                if job is None:
                    if processed == 0:
                        self.stdout.write("No pending jobs.")
                    break

                attempted_ids.add(job.pk)
                job.status = "running"
                job.save(update_fields=["status"])

            self.stdout.write(f"Processing job {job.pk} (hash={job.content_hash[:12]}…)")

            try:
                # ── Check active resume first (never let stale job win) ──────
                resume = Resume.objects.filter(
                    content_hash=job.content_hash,
                    is_active=True,
                ).first()
                if resume is None:
                    self.stdout.write("  Superseded or deleted — marking done (skipped).")
                    job.status = "done"
                    job.last_error = "Skipped: resume is no longer active."
                    job.save(update_fields=["status", "last_error"])
                    processed += 1
                    if not process_all:
                        break
                    continue

                # ── Idempotency check ────────────────────────────────────────
                state = ResumeIndexState.objects.filter(pk=1).first()
                if state and state.active_version == job.content_hash:
                    self.stdout.write("  Already active — marking done.")
                    if state.status != "idle":
                        state.status = "idle"
                        state.last_error = ""
                        state.save(update_fields=["status", "last_error"])
                    job.status = "done"
                    job.save(update_fields=["status"])
                    processed += 1
                    if not process_all:
                        break
                    continue

                # Mark indexing state for admin observability
                ResumeIndexState.objects.update_or_create(
                    pk=1,
                    defaults={"status": "indexing"},
                ) if state is None else ResumeIndexState.objects.filter(pk=1).update(
                    status="indexing"
                )

                pdf_bytes = bytes(resume.content)

                # ── Chunk (LangChain Documents + RecursiveCharacterTextSplitter) ─
                self.stdout.write("  Chunking…")
                documents = chunk_resume(pdf_bytes, job.content_hash)
                if not documents:
                    raise ValueError("Chunker produced zero chunks — check PDF content.")
                self.stdout.write(f"  {len(documents)} chunk(s)")

                # ── Embed + upsert (LangChain PineconeVectorStore) ───────────
                self.stdout.write("  Embedding & upserting into Pinecone…")
                index_documents(documents)

                # ── Re-check that this resume is still active before switching
                still_active = Resume.objects.filter(
                    content_hash=job.content_hash,
                    is_active=True,
                ).exists()
                if not still_active:
                    self.stdout.write("  Superseded during indexing — cleaning up new namespace.")
                    try:
                        from portfolio.chatbot.pinecone_store import delete_version_points

                        delete_version_points(job.content_hash)
                    except Exception as cleanup_exc:
                        logger.warning("Cleanup of superseded namespace failed: %s", cleanup_exc)
                    ResumeIndexState.objects.filter(pk=1, status="indexing").update(status="idle")
                    job.status = "done"
                    job.last_error = "Skipped switch: resume became inactive during indexing."
                    job.save(update_fields=["status", "last_error"])
                    processed += 1
                    if not process_all:
                        break
                    continue

                # ── Atomically update state + mark job done ──────────────────
                old_version = state.active_version if state else ""

                with transaction.atomic():
                    state_obj, _ = ResumeIndexState.objects.select_for_update().get_or_create(
                        pk=1,
                        defaults={"active_version": "", "status": "idle"},
                    )
                    state_obj.active_version = job.content_hash
                    state_obj.status = "idle"
                    state_obj.last_indexed_at = timezone.now()
                    state_obj.last_error = ""
                    state_obj.save()

                    job.status = "done"
                    job.last_error = ""
                    job.save(update_fields=["status", "last_error"])

                # ── Clean up old/orphan Pinecone namespaces + invalidate cache
                self.stdout.write("  Deleting old Pinecone namespaces…")
                try:
                    delete_old_version_points(job.content_hash)
                except Exception as exc:
                    logger.warning("Could not delete old Pinecone namespaces: %s", exc)

                if old_version and old_version != job.content_hash:
                    invalidate_version(old_version)

                self.stdout.write(
                    self.style.SUCCESS(f"  Job {job.pk} done — active={job.content_hash[:12]}")
                )
                processed += 1

            except Exception as exc:
                logger.error("index_resume job %d failed: %s", job.pk, exc, exc_info=True)
                self.stderr.write(f"  Error: {exc}")

                job.attempts += 1
                job.last_error = str(exc)

                if job.attempts >= MAX_ATTEMPTS:
                    job.status = "failed"
                    try:
                        with transaction.atomic():
                            state_obj, _ = ResumeIndexState.objects.select_for_update().get_or_create(
                                pk=1,
                                defaults={"active_version": "", "status": "failed"},
                            )
                            state_obj.status = "failed"
                            state_obj.last_error = str(exc)
                            state_obj.save()
                    except Exception:
                        pass
                else:
                    job.status = "pending"  # retry next cron run
                    # Restore idle status if we still have a valid active_version
                    ResumeIndexState.objects.filter(pk=1, status="indexing").update(
                        status="idle",
                        last_error=str(exc),
                    )

                job.save(update_fields=["status", "attempts", "last_error"])

            if not process_all:
                break

        if processed:
            self.stdout.write(f"Processed {processed} job(s).")
