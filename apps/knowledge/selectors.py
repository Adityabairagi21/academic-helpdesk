from django.db.models import Exists, F, OuterRef, Q
from django.utils import timezone

from apps.core.permissions import has_role

from . import index
from .models import DocumentAccessPolicy, DocumentChunk, DocumentVersion, KnowledgeDocument


def usable_versions(user):
    """The versions this person may read today. Every search result is checked against this."""
    today = timezone.localdate()
    found = DocumentVersion.objects.filter(
        Q(effective_to=None) | Q(effective_to__gte=today),
        document__is_active=True,
        document__current_version=F("pk"),
        status=DocumentVersion.Status.INDEXED,
        effective_from__lte=today,
    )
    if has_role(user, "admin"):
        return found
    if has_role(user, "student"):
        audience, department = "students", user.student_profile.department_id
    elif has_role(user, "staff"):
        audience, department = "staff", user.staff_profile.department_id
    else:
        return found.none()
    allowed = DocumentAccessPolicy.objects.filter(
        Q(department=None) | Q(department=department),
        document=OuterRef("document"),
        audience__in=["all", audience],
    )
    return found.filter(Exists(allowed))


def usable_chunks(user):
    return DocumentChunk.objects.filter(
        version__in=usable_versions(user), embedding_model=index.embedder().key
    )


def visible_documents(user, *, search="", category=None):
    found = KnowledgeDocument.objects.select_related("category", "department", "current_version")
    if not has_role(user, "admin"):
        found = found.filter(current_version__in=usable_versions(user))
    if search:
        found = found.filter(title__icontains=search)
    if category:
        found = found.filter(category=category)
    return found


def downloadable(user, document_id, version_no=None):
    """The version to send, or None. Only Admins can ask for one that is not live."""
    if has_role(user, "admin"):
        versions = DocumentVersion.objects.filter(document=document_id)
        if version_no is not None:
            return versions.filter(version_no=version_no).first()
        return versions.filter(document__current_version=F("pk")).first() or versions.first()
    if version_no is not None:
        return None
    return usable_versions(user).filter(document=document_id).first()
