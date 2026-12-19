from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.core.exceptions import ConflictError, ThrottledError
from apps.core.pages import filter_query
from apps.core.permissions import role_required
from apps.helpdesk.forms import QueryForm

from . import selectors, services
from .forms import AnswerFilterForm, QuestionForm, RatingForm
from .models import ChatMessage, ChatSession

TOO_MANY = "You have asked the most questions allowed in one hour. Try again later."


@never_cache
@role_required("student")
@require_http_methods(["GET", "POST"])
def chat(request, pk=None):
    session = get_object_or_404(selectors.my_sessions(request.user), pk=pk) if pk else None
    form, status = QuestionForm(request.POST or None), 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                message = services.ask(request.user, form.cleaned_data["question"], pk)
                return redirect(f"{message.session.get_absolute_url()}#latest")
            except ConflictError as exc:
                form.add_error(None, str(exc))
                status = 409
            except ThrottledError:
                form.add_error(None, TOO_MANY)
                status = 429
    thread = selectors.thread(session, request.user) if session else []
    waiting = next((m for m in thread if m.status != ChatMessage.Status.DONE), None)
    context = {
        "session": session,
        "thread": thread,
        "waiting": waiting,
        "form": form,
        "sessions": selectors.my_sessions(request.user)[:20],
    }
    return render(request, "assistant/chat.html", context, status=status)


def _my_answer(request, pk):
    answers = selectors.my_answers(request.user).filter(status=ChatMessage.Status.DONE)
    return get_object_or_404(answers, pk=pk)


@role_required("student")
@require_POST
def rate(request, pk):
    message, form = _my_answer(request, pk), RatingForm(request.POST)
    if form.is_valid():
        services.rate(request.user, pk, **form.values())
        messages.success(request, "Thank you. Your rating is saved.")
    return redirect(message.session)


@never_cache
@role_required("student")
@require_http_methods(["GET", "POST"])
def send_as_query(request, pk):
    message, status = _my_answer(request, pk), 200
    if message.helpdesk_query:
        return redirect("query-detail", pk=message.helpdesk_query.pk)
    if request.method == "GET":
        form = QueryForm.blank()
        form.initial |= services.query_draft(message)
    else:
        form, status = QueryForm(request.POST, request.FILES), 400
        if form.is_valid():
            try:
                query = services.send_as_query(request.user, pk, **form.cleaned_data)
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
@role_required("admin")
@require_GET
def manage_answers(request):
    form = AnswerFilterForm(request.GET)
    filters = form.cleaned_data if form.is_valid() else {}
    found = selectors.answers_for_review(request.user, **filters)
    query = filter_query(request)
    context = {
        "filter_form": form,
        "page": Paginator(found, 25).get_page(request.GET.get("page")),
        "query": query,
        "filtered": bool(query),
    }
    return render(request, "assistant/manage.html", context)


@never_cache
@role_required("admin")
@require_GET
def manage_session(request, pk):
    try:
        session = services.open_student_session(request.user, pk)
    except ChatSession.DoesNotExist:
        raise Http404 from None
    context = {"session": session, "thread": selectors.thread(session, request.user)}
    return render(request, "assistant/manage_session.html", context)
