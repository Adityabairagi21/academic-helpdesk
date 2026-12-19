from django.db import transaction
from django.dispatch import receiver
from django.utils import timezone

from apps.core.queueing import enqueue
from apps.helpdesk.signals import query_classified, query_submitted

from . import tasks
from .models import QueryAnalysis


@receiver(query_submitted)
def queue_analysis(query, **_):
    QueryAnalysis.objects.create(query=query, next_attempt_at=timezone.now())
    transaction.on_commit(lambda: enqueue(tasks.analyse_due))


@receiver(query_classified)
def keep_decision(query, actor, **_):
    QueryAnalysis.objects.filter(query=query).update(reviewed_by=actor)
