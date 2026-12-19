"""From an uploaded file to a searchable version. Runs only in the document worker.

The order is the safety property: vectors are written and checked first, then MySQL switches
the live version in the same transaction that saves the chunks, and only then are the old
vectors deleted.
"""

import hashlib
import logging
from contextlib import contextmanager
from datetime import timedelta

from django.core.files.storage import default_storage
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import StudentProfile
from apps.audit.services import record as audit
from apps.core.files import suffix_of
from apps.notifications.services import notify
from services.document_processing.chunk import chunk_blocks
from services.document_processing.extract import extract
from services.document_processing.screening import record_ids, screen
from services.document_processing.types import DocumentError

from . import index, lifecycle
from .models import DocumentChunk, DocumentProcessingJob, DocumentVersion

logger = logging.getLogger(__name__)
Job = DocumentProcessingJob
Status = DocumentVersion.Status

# Waits between attempts. One more attempt than waits, then the job has failed.
RETRY_MINUTES = (1, 5, 15, 60)
# Renewed after every batch. A worker that stops gives the job up after this long.
LEASE = timedelta(minutes=10)
EMBED_BATCH = 16
STUDENTS_TO_WARN = 3
# Roughly 500 pages. More would keep every other document waiting too long.
MAX_CHUNKS = 3000
GAVE_UP = "Processing stopped several times without a clear reason. Try again or ask support."
UNAVAILABLE = "A service this needs is not available."


class Stopped(Exception):
    """The version was removed, or another worker has taken the job over."""


def claim():
    """The next job that is due, or None."""
    while True:
        with transaction.atomic():
            now = timezone.now()
            job = (
                Job.objects.select_for_update(skip_locked=True, of=("self",))
                .select_related("version__document")
                .filter(status__in=[Job.Status.QUEUED, Job.Status.RUNNING], next_at__lte=now)
                .order_by("next_at", "id")
                .first()
            )
            if job is None:
                return None
            lost = job.attempt > len(RETRY_MINUTES)
            if not lost:
                wanted = DocumentVersion.objects.filter(
                    pk=job.version_id, status__in=[Status.QUEUED, Status.PROCESSING]
                ).update(status=Status.PROCESSING)
                job.status = Job.Status.RUNNING if wanted else Job.Status.CANCELLED
                job.attempt += 1
                job.next_at = now + LEASE
                job.save()
                if wanted:
                    job.version.status = Status.PROCESSING
                    return job
        if lost:
            # The worker stopped every time, for example because it ran out of memory.
            fail(job, GAVE_UP, final=True)


def run(job):
    version = job.version
    try:
        _beat(job, "reading")
        extracted = _extract(version)
        version.page_count = extracted.page_count
        version.notes = _notes(extracted)
        version.warnings = screen(extracted.text) + _student_records(extracted.text)
        version.save(update_fields=["page_count", "notes", "warnings"])
        if version.warnings and not version.confirmed_at:
            with _locked(job) as held:
                held.status = Status.NEEDS_REVIEW
                held.save(update_fields=["status"])
                _finish(job, Job.Status.DONE)
                _tell_uploader(held, "document_review", job, "needs your review")
            return
        rows = build_index(version, extracted, lambda: _beat(job, "indexing"))
        with _locked(job) as held:
            save_chunks(held, rows)
            lifecycle.publish(held)
            _finish(job, Job.Status.DONE)
    except Stopped:
        logger.info("Document job %s was stopped", job.pk)
        _mine(job).update(status=Job.Status.CANCELLED)
    except DocumentError as exc:
        fail(job, str(exc), final=True)
    except Exception as exc:
        logger.warning("Document job %s failed: %s", job.pk, type(exc).__name__, exc_info=True)
        index.reset()
        fail(job, UNAVAILABLE, final=job.attempt > len(RETRY_MINUTES))


def fail(job, message, *, final):
    try:
        with _locked(job) as version:
            job.error = message
            if not final:
                job.next_at = timezone.now() + timedelta(minutes=RETRY_MINUTES[job.attempt - 1])
                _finish(job, Job.Status.QUEUED)
                return
            _finish(job, Job.Status.FAILED)
            version.status = Status.FAILED
            version.save(update_fields=["status"])
            changes = {"version": [None, version.version_no], "reason": [None, message]}
            audit("document.version_failed", version.document, changes=changes)
            _tell_uploader(version, "document_failed", job, "could not be processed")
    except Stopped:
        _mine(job).update(status=Job.Status.CANCELLED)


def _mine(job):
    return Job.objects.filter(pk=job.pk, attempt=job.attempt, status=Job.Status.RUNNING)


@contextmanager
def _locked(job):
    """A transaction that holds the version, entered only if the job is still wanted."""
    with transaction.atomic():
        version = lifecycle.lock(job.version_id)
        if version.status != Status.PROCESSING or not _mine(job).exists():
            raise Stopped
        yield version


def _beat(job, stage):
    """Keep the job, and stop early if it is no longer wanted."""
    with _locked(job):
        _mine(job).update(stage=stage, next_at=timezone.now() + LEASE)


def _finish(job, status):
    job.status = status
    if status == Job.Status.DONE:
        job.error = ""
    job.save(update_fields=["status", "error", "next_at", "updated_at"])


def build_index(version, extracted, beat=lambda: None):
    """Write and check the vectors, and return the chunk rows to save. Safe to repeat."""
    embedder, store = index.embedder(), index.store()
    chunks = chunk_blocks(extracted.blocks, embedder.count_tokens)
    if not chunks:
        raise DocumentError("No text could be taken from this file.")
    if len(chunks) > MAX_CHUNKS:
        raise DocumentError("This file is too long. Split it into smaller documents.")
    rows, inputs = [], []
    for number, chunk in enumerate(chunks):
        # A chunk from the middle of a section does not say what it is about.
        named = not chunk.section or chunk.section in chunk.text
        text = chunk.text if named else f"{chunk.section}\n{chunk.text}"
        # The hash keeps a changed chunk from being mistaken for one already stored.
        digest = hashlib.sha256(text.encode()).hexdigest()[:12]
        inputs.append(text)
        rows.append(
            DocumentChunk(
                version=version,
                chunk_index=number,
                vector_id=f"{version.pk}:{number}:{embedder.key}:{digest}",
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                section=chunk.section,
                content=chunk.text,
                token_count=chunk.token_count,
                embedding_model=embedder.key,
            )
        )
    DocumentVersion.objects.filter(pk=version.pk).update(has_vectors=True)
    stored = store.version_ids(version.pk)
    missing = [n for n, row in enumerate(rows) if row.vector_id not in stored]
    for start in range(0, len(missing), EMBED_BATCH):
        batch = missing[start : start + EMBED_BATCH]
        vectors = embedder.embed([inputs[n] for n in batch])
        store.upsert(version.pk, [rows[n].vector_id for n in batch], vectors)
        beat()
    _verify(store, embedder, version, rows, inputs)
    return rows


def _verify(store, embedder, version, rows, inputs):
    stored, wanted = store.version_ids(version.pk), {row.vector_id for row in rows}
    if not wanted <= stored:
        raise RuntimeError(f"{len(wanted - stored)} vectors are missing")
    found = store.query(embedder.embed([inputs[-1]])[0], 1, [version.pk])
    if not found or found[0][1] < 0.99:
        raise RuntimeError("A stored chunk could not be found again")


def save_chunks(version, rows):
    """Rows are updated in place, because answers point at them."""
    DocumentChunk.objects.bulk_create(
        rows,
        batch_size=200,
        update_conflicts=True,
        update_fields=[
            "vector_id",
            "page_start",
            "page_end",
            "section",
            "content",
            "token_count",
        ],
    )
    version.chunks.filter(
        embedding_model=rows[0].embedding_model, chunk_index__gte=len(rows)
    ).delete()


def rebuild(version):
    """Recreate the vectors of a usable version, after losing Chroma or changing the model."""
    rows = build_index(version, _extract(version))
    with transaction.atomic():
        version = lifecycle.lock(version.pk)
        if version.status != Status.INDEXED:
            return
        save_chunks(version, rows)
    store = index.store()
    store.delete(store.version_ids(version.pk) - {row.vector_id for row in rows})


def closed_with_vectors():
    return DocumentVersion.objects.filter(has_vectors=True).exclude(status__in=DocumentVersion.OPEN)


def purge():
    """Delete vectors of versions that can no longer be used."""
    for pk in list(closed_with_vectors().values_list("pk", flat=True)):
        try:
            with transaction.atomic():
                version = lifecycle.lock(pk)
                if version.status not in DocumentVersion.OPEN:
                    index.store().delete_version(pk)
                    version.has_vectors = False
                    version.save(update_fields=["has_vectors"])
        except Exception as exc:
            # These vectors are already unusable. The sweep tries again.
            logger.warning("Old vectors are not deleted yet: %s", type(exc).__name__)
            index.reset()
            return


def _extract(version):
    with default_storage.open(version.storage_key) as file:
        return extract(file, suffix_of(version.original_name))


def _notes(extracted):
    pages = extracted.pages_without_text
    if not pages:
        return []
    shown = ", ".join(map(str, pages[:20])) + (" and more" if len(pages) > 20 else "")
    return [f"No text was found on these pages, so they cannot be searched: {shown}."]


def _student_records(text):
    ids, known = list(record_ids(text)), 0
    for start in range(0, len(ids), 1000):
        batch = ids[start : start + 1000]
        known += StudentProfile.objects.filter(roll_number__in=batch).count()
    if known < STUDENTS_TO_WARN:
        return []
    return [f"It names {known} registered students by roll number."]


def _tell_uploader(version, event, job, what):
    link = reverse("manage-document", args=[version.document_id])
    title = f"Document {what}: {version.document.title}, version {version.version_no}"
    notify(version.uploaded_by, event, job.pk, title, link)
