from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.audit.services import record as audit
from apps.core.changes import apply_changes
from apps.core.exceptions import ConflictError
from apps.core.files import removed_on_error, sha256, store
from apps.core.permissions import require_admin
from apps.core.queueing import enqueue

from . import lifecycle, tasks
from .models import (
    DocumentAccessPolicy,
    DocumentProcessingJob,
    DocumentVersion,
    KnowledgeDocument,
)

Status = DocumentVersion.Status


def create_document(
    actor, *, title, file, effective_from, effective_to, audience, departments, **details
):
    require_admin(actor)
    with removed_on_error() as stored, transaction.atomic():
        document = KnowledgeDocument.objects.create(title=title, **details)
        _write_policies(document, audience, departments)
        audit("document.created", document, actor=actor)
        _add_version(stored, actor, document, file, effective_from, effective_to)
    return document


def add_version(actor, pk, *, file, effective_from, effective_to):
    """The live version keeps serving until this one is indexed and checked."""
    require_admin(actor)
    with removed_on_error() as stored, transaction.atomic():
        document = KnowledgeDocument.objects.select_for_update().get(pk=pk)
        return _add_version(stored, actor, document, file, effective_from, effective_to)


def _add_version(stored, actor, document, file, effective_from, effective_to):
    same = (
        DocumentVersion.objects.filter(
            checksum_sha256=sha256(file), status__in=DocumentVersion.OPEN
        )
        .select_related("document")
        .first()
    )
    if same:
        raise ConflictError(
            f"This file is already uploaded: {same.document.title}, version {same.version_no}."
        )
    last = document.versions.aggregate(last=Max("version_no"))["last"] or 0
    version = DocumentVersion.objects.create(
        document=document,
        version_no=last + 1,
        effective_from=effective_from,
        effective_to=effective_to,
        uploaded_by=actor,
        **store(stored, file, "documents"),
    )
    changes = {"version": [None, version.version_no], "file": [None, version.original_name]}
    audit("document.version_uploaded", document, actor=actor, changes=changes)
    _queue(version)
    return version


def _queue(version):
    DocumentProcessingJob.objects.create(version=version)
    transaction.on_commit(lambda: enqueue(tasks.process_due))


@transaction.atomic
def update_document(actor, pk, values):
    require_admin(actor)
    document = KnowledgeDocument.objects.select_for_update().get(pk=pk)
    changes = apply_changes(document, values)
    if changes:
        document.save()
        audit("document.updated", document, actor=actor, changes=changes)
    return document


def _write_policies(document, audience, departments):
    document.policies.all().delete()
    if audience:
        DocumentAccessPolicy.objects.bulk_create(
            DocumentAccessPolicy(document=document, audience=audience, department=department)
            for department in list(departments) or [None]
        )


def access_of(document):
    """The policies as one audience and a list of departments, the way they are written."""
    policies = list(document.policies.select_related("department"))
    return {
        "audience": policies[0].audience if policies else "",
        "departments": [policy.department for policy in policies if policy.department],
    }


def _describe_access(document):
    access = access_of(document)
    codes = sorted(department.code for department in access["departments"])
    return f"{access['audience'] or 'admins'}: {', '.join(codes) or 'every department'}"


@transaction.atomic
def set_access(actor, pk, *, audience, departments):
    """Takes effect at once, because reading always checks the policies."""
    require_admin(actor)
    document = KnowledgeDocument.objects.select_for_update().get(pk=pk)
    before = _describe_access(document)
    _write_policies(document, audience, departments)
    after = _describe_access(document)
    if before != after:
        audit("document.access_changed", document, actor=actor, changes={"access": [before, after]})
    return document


def _version(actor, pk, version_no):
    require_admin(actor)
    document = KnowledgeDocument.objects.select_for_update().get(pk=pk)
    version = document.versions.select_for_update().get(version_no=version_no)
    version.document = document
    return version


@transaction.atomic
def confirm_version(actor, pk, version_no):
    """The Admin has looked at the warnings and says the file may be indexed."""
    version = _version(actor, pk, version_no)
    if version.status != Status.NEEDS_REVIEW:
        raise ConflictError("This version is not waiting for a review.")
    version.status, version.confirmed_by = Status.QUEUED, actor
    version.confirmed_at = timezone.now()
    version.save()
    changes = {"version": [None, version.version_no], "warnings": [None, version.warnings]}
    audit("document.version_confirmed", version.document, actor=actor, changes=changes)
    _queue(version)


@transaction.atomic
def discard_version(actor, pk, version_no):
    version = _version(actor, pk, version_no)
    if version.status not in DocumentVersion.OPEN or version.is_current:
        raise ConflictError("Only a version that is not live yet can be discarded.")
    version.status = Status.REMOVED
    version.save(update_fields=["status"])
    changes = {"version": [version.version_no, None]}
    audit("document.version_discarded", version.document, actor=actor, changes=changes)


@transaction.atomic
def reprocess_version(actor, pk, version_no):
    version = _version(actor, pk, version_no)
    if version.status not in (Status.FAILED, Status.REMOVED):
        raise ConflictError("Only a failed or removed version can be processed again.")
    newer = version.document.versions.filter(
        version_no__gt=version.version_no, status__in=DocumentVersion.OPEN
    )
    if newer.exists():
        raise ConflictError("There is a newer version. Upload this file again to go back to it.")
    version.status = Status.QUEUED
    version.save(update_fields=["status"])
    changes = {"version": [None, version.version_no]}
    audit("document.version_reprocessed", version.document, actor=actor, changes=changes)
    _queue(version)


VERSION_ACTIONS = {
    "confirm": confirm_version,
    "discard": discard_version,
    "reprocess": reprocess_version,
}


@transaction.atomic
def remove_from_search(actor, pk):
    """Nobody can find or read any version afterwards. The files and history stay."""
    require_admin(actor)
    document = KnowledgeDocument.objects.select_for_update().get(pk=pk)
    if not document.versions.filter(status__in=DocumentVersion.OPEN).exists():
        raise ConflictError("This document is already removed.")
    lifecycle.close_open_versions(document)
    audit("document.removed_from_search", document, actor=actor)
    transaction.on_commit(lambda: enqueue(tasks.process_due))
