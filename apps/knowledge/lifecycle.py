"""Which version of a document is live. The only code that moves `current_version`.

Lock order is always the document first, then its version.
"""

from django.utils import timezone

from apps.audit.services import record as audit

from .models import DocumentVersion, KnowledgeDocument

Status = DocumentVersion.Status


def lock(version_id):
    document = KnowledgeDocument.objects.select_for_update().get(versions=version_id)
    version = DocumentVersion.objects.select_for_update().get(pk=version_id)
    version.document = document
    return version


def publish(version):
    """Decide what happens to a verified version. Call with the locks held."""
    document, current = version.document, version.document.current_version
    if current and current.version_no > version.version_no:
        # A newer upload finished first. The older one must never replace it.
        version.status = Status.SUPERSEDED
        version.save(update_fields=["status"])
        return
    version.status = Status.INDEXED
    version.save(update_fields=["status"])
    if version.effective_from > timezone.localdate() or current == version:
        return
    document.current_version = version
    document.save(update_fields=["current_version", "updated_at"])
    document.versions.filter(
        version_no__lt=version.version_no, status__in=DocumentVersion.OPEN
    ).update(status=Status.SUPERSEDED)
    changes = {"version": [current.version_no if current else None, version.version_no]}
    audit("document.version_live", document, changes=changes)


def close_open_versions(document):
    document.current_version = None
    document.save(update_fields=["current_version", "updated_at"])
    document.versions.filter(status__in=DocumentVersion.OPEN).update(status=Status.REMOVED)
