from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from apps.core.exceptions import ConflictError, ThrottledError
from apps.core.permissions import role_required
from apps.helpdesk.models import HelpdeskQuery

from . import searching, selectors, services
from .forms import DraftForm, SearchForm
from .models import QueryResponseDraft

TOO_MANY = "You have used the AI tools the most times allowed in one hour. Try again later."


def _back(request, pk, change, done=""):
    """Run a change, say how it went and return to the query."""
    try:
        change()
        if done:
            messages.success(request, done)
    except (HelpdeskQuery.DoesNotExist, QueryResponseDraft.DoesNotExist):
        raise Http404 from None
    except ConflictError as exc:
        messages.error(request, str(exc))
    except ThrottledError:
        messages.error(request, TOO_MANY)
    return redirect("query-detail", pk=pk)


@role_required("staff")
@require_POST
def draft_new(request, pk):
    return _back(request, pk, lambda: services.request_draft(request.user, pk))


@role_required("staff")
@require_POST
def draft_send(request, pk, draft_id):
    form = DraftForm(request.POST)
    if not form.is_valid():
        messages.error(request, "The reply must have text, up to 5,000 characters.")
        return redirect("query-detail", pk=pk)
    text = form.cleaned_data["text"]
    return _back(
        request,
        pk,
        lambda: services.post_draft(request.user, pk, draft_id, text=text),
        "Your message is sent.",
    )


@role_required("staff")
@require_POST
def draft_discard(request, pk, draft_id):
    return _back(request, pk, lambda: services.discard_draft(request.user, pk, draft_id))


@role_required("admin")
@require_POST
def analysis_retry(request, pk):
    return _back(
        request,
        pk,
        lambda: services.retry_analysis(request.user, pk),
        "The query will be analysed again.",
    )


@never_cache
@role_required("staff", "admin")
@require_http_methods(["GET", "POST"])
def document_search(request, pk=None):
    search = get_object_or_404(selectors.my_searches(request.user), pk=pk) if pk else None
    initial = {"text": search.text} if search else None
    form, status = SearchForm(request.POST or None, initial=initial), 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                found = services.search_documents(request.user, form.cleaned_data["text"])
                return redirect("document-search-result", pk=found.pk)
            except ThrottledError:
                form.add_error(None, TOO_MANY)
                status = 429
    results = searching.results(search, request.user) if search else []
    context = {"form": form, "search": search, "results": results}
    return render(request, "triage/search.html", context, status=status)
