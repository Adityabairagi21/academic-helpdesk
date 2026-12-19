from celery import shared_task

from .workflow import close_expired


@shared_task
def close_expired_queries():
    close_expired()
