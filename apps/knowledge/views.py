from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.core.exceptions import ConflictError
from apps.core.files import download
from apps.core.pages import PAGE_SIZE, filter_query
from apps.core.permissions import role_required
from apps.notifications.services import mark_read

from . import services
from .forms import AccessForm, DetailsForm, DocumentFilterForm, UploadForm, VersionForm
from .models import DocumentVersion, KnowledgeDocument
from .selectors import downloadable, visible_documents

ANY_ROLE = ("student", "staff", "admin")
DONE = {
    "confirm": "The version is confirmed and will be processed.",
    "discard": "The version is discarded.",
    "reprocess": "The version will be processed again.",
}


def _page(request, template):
    form = DocumentFilterForm(request.GET)
    filters = form.cleaned_data if form.is_valid() else {}
    page = Paginator(visible_documents(request.user, **filters), PAGE_SIZE).get_page(
        request.GET.get("page")
    )
    context = {"page": page, "filter_form": form, "query": filter_query(request)}
    return render(request, template, context | {"filtered": any(filters.values())})


@never_cache
@role_required("student", "staff")
@require_GET
def document_list(request):
    return _page(request, "knowledge/list.html")


@never_cache
@role_required(*ANY_ROLE)
@require_GET
def document_download(request, pk):
    return download_response(request.user, pk, request.GET.get("version"))


def download_response(user, pk, version_no):
    if version_no is not None and not version_no.isdecimal():
        raise Http404
    version = downloadable(user, pk, version_no)
    if version is None:
        raise Http404
    return download(version)


@never_cache
@role_required("admin")
@require_GET
def manage_list(request):
    return _page(request, "knowledge/manage.html")


@never_cache
@role_required("admin")
@require_http_methods(["GET", "POST"])
def document_new(request):
    form = UploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            document = services.create_document(request.user, **form.cleaned_data)
            messages.success(request, "The document is uploaded and will be processed.")
            return redirect("manage-document", pk=document.pk)
        except ConflictError as exc:
            form.add_error(None, str(exc))
    return render(request, "knowledge/new.html", {"form": form})


FORMS = {
    "details": (DetailsForm, "The details are saved."),
    "access": (AccessForm, "The readers are saved."),
    "version": (VersionForm, "The new version is uploaded and will be processed."),
}


@never_cache
@role_required("admin")
@require_http_methods(["GET", "POST"])
def manage_document(request, pk):
    document = get_object_or_404(KnowledgeDocument, pk=pk)
    forms = {
        "details": DetailsForm(instance=document, auto_id="details-%s"),
        "access": AccessForm(current=services.access_of(document), auto_id="access-%s"),
        "version": VersionForm(auto_id="version-%s"),
    }
    failed, status = "", 200
    if request.method == "POST":
        failed = request.POST.get("form", "")
        if failed not in FORMS:
            raise Http404
        form_class, done = FORMS[failed]
        extra = {"instance": get_object_or_404(KnowledgeDocument, pk=pk)}
        if failed != "details":
            extra = {"current": services.access_of(document)} if failed == "access" else {}
        form = form_class(request.POST, request.FILES, auto_id=f"{failed}-%s", **extra)
        status = 400
        if form.is_valid():
            try:
                _save(request.user, pk, failed, form.cleaned_data)
                messages.success(request, done)
                return redirect("manage-document", pk=pk)
            except ConflictError as exc:
                form.add_error(None, str(exc))
                status = 409
        forms[failed] = form
    else:
        mark_read(request.user, link=request.path)
    versions = list(document.versions.select_related("uploaded_by", "confirmed_by"))
    for version in versions:
        version.document = document
        version.job = version.jobs.first()
        version.chunk_count = version.chunks.count()
    context = {
        "document": document,
        "forms": forms,
        "failed": failed,
        "failed_form": forms.get(failed),
        "versions": versions,
        "working": any(v.status in ("queued", "processing") for v in versions),
        "removable": any(v.status in DocumentVersion.OPEN for v in versions),
    }
    return render(request, "knowledge/manage_document.html", context, status=status)


def _save(actor, pk, name, values):
    if name == "details":
        services.update_document(actor, pk, values)
    elif name == "access":
        services.set_access(actor, pk, **values)
    else:
        services.add_version(actor, pk, **values)


def _act(request, pk, done, action, *args):
    try:
        action(request.user, pk, *args)
        messages.success(request, done)
    except (KnowledgeDocument.DoesNotExist, DocumentVersion.DoesNotExist):
        raise Http404 from None
    except ConflictError as exc:
        messages.error(request, str(exc))
    return redirect("manage-document", pk=pk)


@role_required("admin")
@require_POST
def version_action(request, pk, version_no, action):
    if action not in services.VERSION_ACTIONS:
        raise Http404
    return _act(request, pk, DONE[action], services.VERSION_ACTIONS[action], version_no)


@role_required("admin")
@require_POST
def document_remove(request, pk):
    done = "The document is removed. Students and staff can no longer find it."
    return _act(request, pk, done, services.remove_from_search)


@role_required("admin")
@require_POST
def document_active(request, pk):
    active = request.POST.get("active") == "yes"
    done = "The document is visible again." if active else "The document is hidden."
    return _act(request, pk, done, services.update_document, {"is_active": active})
