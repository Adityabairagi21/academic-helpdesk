from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from django.utils.text import Truncator

from apps.accounts.models import User
from apps.audit.services import record as audit
from apps.core.exceptions import ConflictError, ThrottledError
from apps.core.permissions import has_role, require_admin
from apps.core.queueing import enqueue
from apps.helpdesk import workflow

from . import answering, tasks
from .models import ChatAnswerFeedback, ChatMessage, ChatSession

Outcome, Role, Status = ChatMessage.Outcome, ChatMessage.Role, ChatMessage.Status


def ask(student, question, session_id=None):
    """Save the question and queue the answer. Returns the assistant's empty message."""
    if not has_role(student, "student"):
        raise PermissionDenied
    with transaction.atomic():
        # One question at a time for each student, also when two tabs are open.
        User.objects.select_for_update().get(pk=student.pk)
        mine = ChatMessage.objects.filter(session__user=student, role=Role.ASSISTANT)
        if mine.exclude(status=Status.DONE).exists():
            raise ConflictError("Wait for the answer to your last question first.")
        since = timezone.now() - timedelta(hours=1)
        if mine.filter(created_at__gte=since).count() >= settings.CHAT_LIMIT_PER_HOUR:
            raise ThrottledError(60 * 60)
        if session_id is None:
            title = Truncator(" ".join(question.split())).chars(80)
            session = ChatSession.objects.create(user=student, title=title)
        else:
            session = ChatSession.objects.get(pk=session_id, user=student)
            session.save(update_fields=["updated_at"])
        asked = ChatMessage.objects.create(session=session, role=Role.USER, content=question)
        message = ChatMessage.objects.create(
            session=session, role=Role.ASSISTANT, question=asked, status=Status.QUEUED
        )
        transaction.on_commit(lambda: _start(message))
    message.refresh_from_db()
    return message


def _start(message):
    if not enqueue(tasks.answer, message.pk):
        answering.finish(message, Outcome.FAILED)


def rate(student, message_id, *, helpful, comment=""):
    message = ChatMessage.objects.get(
        pk=message_id, session__user=student, role=Role.ASSISTANT, status=Status.DONE
    )
    feedback, _ = ChatAnswerFeedback.objects.update_or_create(
        message=message, defaults={"helpful": helpful, "comment": comment}
    )
    return feedback


def query_draft(message):
    """A starting point for a helpdesk query. The student edits and sends it."""
    question = message.question.content
    return {
        "subject": Truncator(" ".join(question.split())).chars(200),
        "description": question,
    }


def send_as_query(student, message_id, **values):
    with transaction.atomic():
        message = ChatMessage.objects.select_for_update().get(
            pk=message_id, session__user=student, role=Role.ASSISTANT, status=Status.DONE
        )
        if message.helpdesk_query:
            return message.helpdesk_query
        message.helpdesk_query = workflow.submit_query(student, **values)
        message.save(update_fields=["helpdesk_query"])
        return message.helpdesk_query


def open_student_session(admin, pk):
    """Reading a student's chat is recorded in the audit log."""
    require_admin(admin)
    session = ChatSession.objects.select_related("user").get(pk=pk)
    audit("chat.viewed", session, actor=admin)
    return session
