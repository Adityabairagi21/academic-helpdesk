from celery import shared_task
from django.db import transaction
from django.utils import timezone

from apps.core.queueing import enqueue

from . import lifecycle, pipeline
from .models import DocumentProcessingJob, DocumentVersion, KnowledgeDocument

Job = DocumentProcessingJob


# The message only says "look for work". A lost or expired one is replaced by the next sweep.
@shared_task(expires=55)
def process_due():
    while job := pipeline.claim():
        pipeline.run(job)
    pipeline.purge()


@shared_task
def sweep():
    """Start versions whose date has come, and wake the document worker if there is work."""
    live = KnowledgeDocument.objects.exclude(current_version=None).values("current_version")
    waiting = DocumentVersion.objects.filter(
        status=DocumentVersion.Status.INDEXED, effective_from__lte=timezone.localdate()
    ).exclude(pk__in=live)
    for pk in list(waiting.order_by("version_no").values_list("pk", flat=True)):
        with transaction.atomic():
            version = lifecycle.lock(pk)
            if version.status == DocumentVersion.Status.INDEXED:
                lifecycle.publish(version)
    jobs = Job.objects.filter(
        status__in=[Job.Status.QUEUED, Job.Status.RUNNING], next_at__lte=timezone.now()
    )
    if jobs.exists() or pipeline.closed_with_vectors().exists():
        enqueue(process_due)
