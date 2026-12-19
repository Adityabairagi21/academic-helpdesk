from django.contrib import messages
from django.core.files.storage import default_storage
from django.core.paginator import Paginator
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.core.exceptions import ConflictError, ThrottledError
from apps.core.pages import filter_query
from apps.core.permissions import role_required
from apps.notifications.services import mark_read

from . import workflow
from .actions import ACTIONS
from .forms import QueryFilterForm, QueryForm
from .models import HelpdeskQuery
from .selectors import list_queries, visible_attachments, visible_queries

ANY_ROLE = ("student", "staff", "admin")
# One message box on the page serves these three buttons.
COMPOSER = ("reply", "request-information", "resolve")
DONE = {
    "reply": "Your message is sent.",
    "start": "The query is in progress.",
    "request-information": "Your request is sent to the student.",
    "resolve": "The query is resolved.",
    "forward": "The query is forwarded.",
    "assign": "The query is assigned.",
    "close": "The query is closed.",
    "reopen": "The query is open again.",
    "classify": "Category and priority are saved.",
    "feedback": "Thank you. Your feedback is saved.",
}


@never_cache
@role_required(*ANY_ROLE)
@require_GET
def query_list(request):
    form = QueryFilterForm(request.GET, actor=request.user)
    found = list_queries(request.user, form.cleaned_data if form.is_valid() else {})
    query = filter_query(request)
    context = {
        "filter_form": form,
        "page": Paginator(found, 25).get_page(request.GET.get("page")),
        "query": query,
        "filtered": bool(query),
    }
    return render(request, "helpdesk/list.html", context)


@never_cache
@role_required("student")
@require_http_methods(["GET", "POST"])
def query_new(request):
    status = 200
    if request.method == "GET":
        form = QueryForm.blank()
    else:
        form = QueryForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                query = workflow.submit_query(request.user, **form.cleaned_data)
                messages.success(request, f"Your query is sent. Its number is {query}.")
                return redirect("query-detail", pk=query.pk)
            except ConflictError as exc:
                form.add_error(None, str(exc))
                status = 409
            except ThrottledError:
                form.add_error(None, "You have sent the most queries allowed in one day.")
                status = 429
    return render(request, "helpdesk/new.html", {"form": form}, status=status)


@never_cache
@role_required(*ANY_ROLE)
@require_GET
def query_detail(request, pk):
    query = get_object_or_404(visible_queries(request.user), pk=pk)
    mark_read(request.user, link=request.path)
    return _detail(request, query)


def _detail(request, query, *, failed=None, status=200):
    """`failed` is an (action, form) pair that goes back on the page with its errors."""
    user = request.user
    allowed = workflow.allowed_actions(user, query)
    feedback = getattr(query, "feedback", None)
    initial = {
        "classify": {"category": query.category_id, "priority": query.priority},
        "feedback": {"rating": feedback.rating, "comment": feedback.comment} if feedback else {},
    }
    forms = {
        name: ACTIONS[name][0](
            actor=user, query=query, initial=initial.get(name), auto_id=f"{name}-%s"
        )
        for name in allowed
        if name not in COMPOSER
    }
    composer = None
    if allowed & set(COMPOSER):
        composer = ACTIONS["reply"][0](actor=user, query=query, auto_id="composer-%s")
    if failed:
        action, form = failed
        if action in COMPOSER:
            composer = form
        else:
            forms[action] = form
    context = {
        "query": query,
        "allowed": allowed,
        "forms": forms,
        "composer": composer,
        "failed": failed[0] if failed else "",
        "failed_form": failed[1] if failed else None,
        "first_files": query.attachments.filter(message=None),
        "thread": query.messages.select_related("sender").prefetch_related("attachments"),
        "history": query.status_history.select_related("changed_by"),
        "feedback": feedback,
        "reopen_until": workflow.reopen_deadline(query) if "reopen" in allowed else None,
    }
    if user.role != "student":
        context["assignments"] = query.assignment_history.select_related(
            "from_department",
            "to_department",
            "from_staff__user",
            "to_staff__user",
            "changed_by",
        )
    return render(request, "helpdesk/detail.html", context, status=status)


@role_required(*ANY_ROLE)
@require_POST
def query_action(request, pk, action):
    if action not in ACTIONS:
        raise Http404
    query = get_object_or_404(visible_queries(request.user), pk=pk)
    form_class, run = ACTIONS[action]
    prefix = "composer" if action in COMPOSER else action
    form = form_class(
        request.POST, request.FILES, actor=request.user, query=query, auto_id=f"{prefix}-%s"
    )
    if not form.is_valid():
        return _detail(request, query, failed=(action, form), status=400)
    try:
        run(request.user, pk, **form.cleaned_data)
    except HelpdeskQuery.DoesNotExist:
        raise Http404 from None
    except ConflictError as exc:
        form.add_error(None, str(exc))
        query = get_object_or_404(visible_queries(request.user), pk=pk)
        return _detail(request, query, failed=(action, form), status=409)
    messages.success(request, DONE[action])
    # Forwarding ends this officer's access, so there is no page to go back to.
    if visible_queries(request.user).filter(pk=pk).exists():
        return redirect("query-detail", pk=pk)
    return redirect("queries")


@never_cache
@role_required(*ANY_ROLE)
@require_GET
def attachment(request, pk):
    return attachment_response(request.user, pk)


def attachment_response(user, pk):
    item = get_object_or_404(visible_attachments(user), pk=pk)
    try:
        file = default_storage.open(item.storage_key)
    except FileNotFoundError:
        raise Http404 from None
    return FileResponse(
        file, as_attachment=True, filename=item.original_name, content_type=item.content_type
    )
