from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api import body, invalid, paginated
from apps.core.permissions import IsAdmin, has_role

from . import services
from .forms import AccessForm, DetailsForm, DocumentFilterForm, UploadForm, VersionForm
from .models import DocumentVersion, KnowledgeDocument
from .selectors import visible_documents
from .views import download_response


def version_data(version):
    job = version.jobs.first()
    return {
        "version": version.version_no,
        "status": version.status,
        "is_current": version.is_current,
        "file": version.original_name,
        "size": version.size,
        "effective_from": version.effective_from,
        "effective_to": version.effective_to,
        "pages": version.page_count,
        "chunks": version.chunks.count(),
        "warnings": version.warnings,
        "notes": version.notes,
        "job": job and {"status": job.status, "attempt": job.attempt, "error": job.error},
        "created_at": version.created_at,
    }


def document_data(document, user):
    current = document.current_version
    data = {
        "id": document.pk,
        "title": document.title,
        "category": document.category.name if document.category else None,
        "department": document.department.name if document.department else None,
        "version": current.version_no if current else None,
        "effective_from": current.effective_from if current else None,
        "effective_to": current.effective_to if current else None,
    }
    if has_role(user, "admin"):
        access = services.access_of(document)
        data |= {
            "is_active": document.is_active,
            "audience": access["audience"] or None,
            "audience_departments": [department.pk for department in access["departments"]],
        }
    return data


class AdminWrites(APIView):
    def get_permissions(self):
        return super().get_permissions() if self.request.method == "GET" else [IsAdmin()]

    def document(self, pk):
        return get_object_or_404(visible_documents(self.request.user), pk=pk)

    def answer(self, pk, http_status=status.HTTP_200_OK):
        return Response(document_data(self.document(pk), self.request.user), status=http_status)


class Documents(AdminWrites):
    def get(self, request):
        form = DocumentFilterForm(request.query_params)
        if not form.is_valid():
            return invalid(form)
        found = visible_documents(request.user, **form.cleaned_data)
        return paginated(request, found, lambda item: document_data(item, request.user))

    def post(self, request):
        form = UploadForm(body(request), request.FILES)
        if not form.is_valid():
            return invalid(form)
        document = services.create_document(request.user, **form.cleaned_data)
        return self.answer(document.pk, status.HTTP_202_ACCEPTED)


class DocumentDetail(AdminWrites):
    def get(self, request, pk):
        return self.answer(pk)

    def patch(self, request, pk):
        document = self.document(pk)
        sent, extra = dict(body(request).items()), {}
        if set(sent) - {"title", "category", "department", "is_active"}:
            raise exceptions.ParseError(
                "Only title, category, department and is_active can be changed."
            )
        if "is_active" in sent:
            if not isinstance(sent["is_active"], bool):
                raise exceptions.ParseError("is_active must be true or false.")
            extra["is_active"] = sent.pop("is_active")
        saved = {
            "title": document.title,
            "category": document.category_id,
            "department": document.department_id,
        }
        form = DetailsForm(saved | sent, instance=document)
        if not form.is_valid():
            return invalid(form)
        services.update_document(request.user, pk, form.cleaned_data | extra)
        return self.answer(pk)


class AccessPolicies(APIView):
    permission_classes = [IsAdmin]

    def put(self, request, pk):
        document = get_object_or_404(KnowledgeDocument, pk=pk)
        sent = body(request)
        # Leaving it out must not silently mean "only Admins".
        if "audience" not in sent:
            raise exceptions.ParseError("audience is required. Use an empty text for Admins only.")
        form = AccessForm(sent, current=services.access_of(document))
        if not form.is_valid():
            return invalid(form)
        services.set_access(request.user, pk, **form.cleaned_data)
        document.refresh_from_db()
        return Response(document_data(document, request.user))


class Versions(APIView):
    permission_classes = [IsAdmin]

    def get(self, request, pk):
        document = get_object_or_404(KnowledgeDocument, pk=pk)
        found = document.versions.select_related("document")
        return paginated(request, found, version_data)

    def post(self, request, pk):
        get_object_or_404(KnowledgeDocument, pk=pk)
        form = VersionForm(body(request), request.FILES)
        if not form.is_valid():
            return invalid(form)
        version = services.add_version(request.user, pk, **form.cleaned_data)
        return Response(version_data(version), status=status.HTTP_202_ACCEPTED)


class VersionAction(APIView):
    permission_classes = [IsAdmin]
    action = None

    def post(self, request, pk, version_no):
        try:
            services.VERSION_ACTIONS[self.action](request.user, pk, version_no)
        except (KnowledgeDocument.DoesNotExist, DocumentVersion.DoesNotExist):
            raise Http404 from None
        version = DocumentVersion.objects.select_related("document").get(
            document=pk, version_no=version_no
        )
        return Response(version_data(version), status=status.HTTP_202_ACCEPTED)


class Index(APIView):
    permission_classes = [IsAdmin]

    def delete(self, request, pk):
        get_object_or_404(KnowledgeDocument, pk=pk)
        services.remove_from_search(request.user, pk)
        return Response(status=status.HTTP_204_NO_CONTENT)


class Download(APIView):
    def get(self, request, pk):
        return download_response(request.user, pk, request.query_params.get("version"))
