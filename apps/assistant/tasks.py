import os
from datetime import timedelta

from celery import shared_task
from celery.signals import worker_ready
from django.conf import settings
from django.utils import timezone

from apps.ai.services import warm_up_model
from apps.knowledge import index

from . import answering, retrieval
from .models import ChatMessage


# An answer nobody is waiting for any more is not worth writing.
@shared_task(expires=settings.CHAT_DEADLINE_SECONDS)
def answer(message_id):
    answering.run(message_id)


@shared_task
def close_late():
    """Tell the student instead of leaving the page waiting for a worker that stopped."""
    limit = timezone.now() - timedelta(seconds=settings.CHAT_DEADLINE_SECONDS)
    late = ChatMessage.objects.filter(created_at__lt=limit).exclude(status=ChatMessage.Status.DONE)
    for message in late:
        answering.finish(message, ChatMessage.Outcome.FAILED)


@shared_task(expires=300)
def warm_up():
    """Load the models before the first student has to wait for them."""
    index.embedder().embed(["ready"])
    retrieval.reranker().score("ready", ["ready"])
    warm_up_model()


@worker_ready.connect
def _warm_up_chat_worker(**_):
    if os.environ.get("WARM_UP"):
        warm_up.apply_async(retry=False)
