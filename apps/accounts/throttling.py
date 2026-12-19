from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apps.core.exceptions import ThrottledError
from apps.core.logging import client_ip_var

from .models import LoginAttempt, User

Kind = LoginAttempt.Kind


def identifier_hash(email):
    email = User.objects.normalize_email(email)
    return salted_hmac("login-attempt", email, algorithm="sha256").hexdigest()


def record(kind, email, *, succeeded=False, user=None):
    LoginAttempt.objects.create(
        kind=kind,
        identifier_hash=identifier_hash(email),
        ip=client_ip_var.get(),
        user=user,
        succeeded=succeeded,
    )


def _recent(kind, seconds):
    return LoginAttempt.objects.filter(
        kind=kind, created_at__gte=timezone.now() - timedelta(seconds=seconds)
    )


def check_login(email):
    window = settings.LOGIN_WINDOW_SECONDS
    recent = _recent(Kind.LOGIN, window)
    failures = recent.filter(succeeded=False)
    account, ip = identifier_hash(email), client_ip_var.get()
    here = failures.filter(identifier_hash=account, ip=ip)
    # A successful sign-in clears the count for that account at that address only.
    success = recent.filter(identifier_hash=account, ip=ip, succeeded=True).order_by("-id").first()
    if success:
        here = here.filter(id__gt=success.id)
    if (
        here.count() >= settings.LOGIN_LIMIT_ACCOUNT_AND_IP
        or failures.filter(identifier_hash=account).count() >= settings.LOGIN_LIMIT_ACCOUNT
        or failures.filter(ip=ip).count() >= settings.LOGIN_LIMIT_IP
    ):
        raise ThrottledError(window)


def check_registration():
    window = settings.REQUEST_WINDOW_SECONDS
    recent = _recent(Kind.REGISTER, window).filter(ip=client_ip_var.get())
    if recent.count() >= settings.REGISTER_LIMIT_IP:
        raise ThrottledError(window)


def email_allowed(kind, email):
    """Returns False instead of raising: the visitor sees the same response either way."""
    recent = _recent(kind, settings.REQUEST_WINDOW_SECONDS)
    for_account = recent.filter(identifier_hash=identifier_hash(email)).count()
    for_ip = recent.filter(ip=client_ip_var.get()).count()
    return for_account < settings.EMAIL_LIMIT_ACCOUNT and for_ip < settings.EMAIL_LIMIT_IP
