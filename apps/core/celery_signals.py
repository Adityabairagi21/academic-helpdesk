"""Carry the web request id into Celery tasks so logs can be joined up."""

from celery.signals import before_task_publish, task_postrun, task_prerun

from .logging import request_id_var

HEADER = "x_request_id"


@before_task_publish.connect
def add_request_id(headers=None, **kwargs):
    if headers is not None:
        headers.setdefault(HEADER, request_id_var.get())


@task_prerun.connect
def restore_request_id(task=None, **kwargs):
    request_id_var.set(getattr(task.request, HEADER, None) or "-")


@task_postrun.connect
def clear_request_id(**kwargs):
    request_id_var.set("-")
