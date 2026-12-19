from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api import body, invalid, paginated
from apps.core.permissions import IsAdmin, has_role

from . import selectors, services
from .forms import AnswerFilterForm, QuestionForm, RatingForm
from .models import ChatMessage, ChatSession


class IsStudent(BasePermission):
    def has_permission(self, request, view):
        return has_role(request.user, "student")


def source_data(source):
    return {
        "number": source.citation_no,
        "document": source.document_id,
        "title": source.title_snapshot,
        "version": source.version_snapshot,
        "section": source.section_snapshot,
        "pages": source.page_snapshot,
        "excerpt": source.excerpt_snapshot,
        "is_current": source.is_current,
    }


def message_data(message, reader=None):
    if reader:
        selectors.mark_current([message], reader)
    data = {
        "id": message.pk,
        "session": message.session_id,
        "role": message.role,
        "content": message.content,
        "created_at": message.created_at,
    }
    if message.role == ChatMessage.Role.ASSISTANT:
        feedback = getattr(message, "feedback", None)
        data |= {
            "status": message.status,
            "stage": message.stage,
            "outcome": message.outcome,
            "helpful": feedback.helpful if feedback else None,
            "query": message.helpdesk_query_id,
            "sources": [source_data(source) for source in message.sources.all()],
        }
    return data


def session_data(session):
    return {"id": session.pk, "title": session.title, "updated_at": session.updated_at}


def full_session(session, reader):
    thread = selectors.thread(session, reader)
    return session_data(session) | {"messages": [message_data(message) for message in thread]}


class StudentView(APIView):
    permission_classes = [IsStudent]

    def ask(self, request, session_id=None):
        form = QuestionForm(body(request))
        if not form.is_valid():
            return invalid(form)
        message = services.ask(request.user, form.cleaned_data["question"], session_id)
        return Response(message_data(message, request.user), status=status.HTTP_202_ACCEPTED)

    def answer(self, pk):
        return get_object_or_404(selectors.my_answers(self.request.user), pk=pk)


class Sessions(StudentView):
    def get(self, request):
        return paginated(request, selectors.my_sessions(request.user), session_data)

    def post(self, request):
        return self.ask(request)


class Session(StudentView):
    def get(self, request, pk):
        session = get_object_or_404(selectors.my_sessions(request.user), pk=pk)
        return Response(full_session(session, request.user))


class Messages(StudentView):
    def post(self, request, pk):
        get_object_or_404(selectors.my_sessions(request.user), pk=pk)
        return self.ask(request, pk)


class Message(StudentView):
    def get(self, request, pk):
        return Response(message_data(self.answer(pk), request.user))


class Feedback(StudentView):
    def put(self, request, pk):
        self.answer(pk)
        form = RatingForm(body(request))
        if not form.is_valid():
            return invalid(form)
        try:
            services.rate(request.user, pk, **form.values())
        except ChatMessage.DoesNotExist:
            raise Http404 from None
        return Response(message_data(self.answer(pk), request.user))


class QueryDraft(StudentView):
    def post(self, request, pk):
        return Response(services.query_draft(self.answer(pk)))


class ReviewMessages(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        form = AnswerFilterForm(request.query_params)
        if not form.is_valid():
            return invalid(form)

        def data(message):
            feedback = getattr(message, "feedback", None)
            return {
                "id": message.pk,
                "session": message.session_id,
                "question": message.question.content,
                "outcome": message.outcome,
                "helpful": feedback.helpful if feedback else None,
                "top_score": message.top_score,
                "latency_ms": message.latency_ms,
                "created_at": message.created_at,
            }

        found = selectors.answers_for_review(request.user, **form.cleaned_data)
        return paginated(request, found, data)


class ReviewSession(APIView):
    permission_classes = [IsAdmin]

    def get(self, request, pk):
        try:
            session = services.open_student_session(request.user, pk)
        except ChatSession.DoesNotExist:
            raise Http404 from None
        return Response(full_session(session, request.user) | {"student": session.user.full_name})
