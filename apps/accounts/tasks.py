"""Emails a visitor asks for by typing an address.

The account lookup happens here, so the page cannot reveal whether the account exists.
"""

from celery import shared_task
from django.core.mail import send_mail
from django.core.management import call_command

from . import emails
from .models import User

RETRY = {"autoretry_for": (OSError,), "retry_backoff": 30, "max_retries": 5}


def _find(email):
    return User.objects.filter(email=User.objects.normalize_email(email)).first()


@shared_task(**RETRY)
def send_email_verification(email):
    user = _find(email)
    content = emails.verification(user) if user else None
    if content:
        send_mail(*content, None, [user.email])


@shared_task(**RETRY)
def send_password_reset(email):
    user = _find(email)
    if user and user.can_sign_in:
        send_mail(*emails.password_reset(user), None, [user.email])


@shared_task
def clear_expired_sessions():
    call_command("clearsessions")
