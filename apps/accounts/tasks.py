from celery import shared_task
from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core import signing
from django.core.mail import send_mail
from django.core.management import call_command
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from .models import User

VERIFY_SALT = "accounts.verify-email"

RETRY = {"autoretry_for": (OSError,), "retry_backoff": 30, "max_retries": 5}


@shared_task(**RETRY)
def send_email_verification(email):
    """Looks the account up here so the page cannot reveal whether it exists."""
    user = User.objects.filter(
        email=User.objects.normalize_email(email),
        registration_status=User.RegistrationStatus.PENDING,
        email_verified_at=None,
    ).first()
    if user is None:
        return
    path = reverse("verify-email", args=[signing.dumps([user.pk, user.email], salt=VERIFY_SALT)])
    send_mail(
        "Verify your email for Academic Helpdesk",
        f"Hello {user.full_name},\n\n"
        "Open this link and enter the password you chose to verify your email address. "
        "It expires in 3 days. An administrator reviews your registration after this step.\n\n"
        f"{settings.SITE_URL}{path}\n\n"
        "If you did not register, ignore this email.\n",
        None,
        [user.email],
    )


@shared_task(**RETRY)
def send_staff_invitation(user_id):
    user = User.objects.get(pk=user_id)
    if user.has_usable_password() or not user.can_sign_in:
        return
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    path = reverse("password-reset-confirm", args=[uid, token])
    again = reverse("password-reset")
    send_mail(
        "Your Academic Helpdesk staff account",
        f"Hello {user.full_name},\n\n"
        "An administrator created a staff account for you. Choose your password here within "
        f"one hour:\n\n{settings.SITE_URL}{path}\n\n"
        f"If the link has expired, request a new one: {settings.SITE_URL}{again}\n",
        None,
        [user.email],
    )


@shared_task(**RETRY)
def send_password_reset(email):
    """The account lookup happens here so response time cannot reveal whether it exists."""
    user = User.objects.filter(email=User.objects.normalize_email(email)).first()
    if user is None or not user.can_sign_in:
        return
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    path = reverse("password-reset-confirm", args=[uid, token])
    send_mail(
        "Reset your Academic Helpdesk password",
        f"Hello {user.full_name},\n\n"
        "Use this link to choose a new password. It works once and expires in one hour.\n\n"
        f"{settings.SITE_URL}{path}\n\n"
        "If you did not ask for this, ignore this email. Your password has not changed.\n",
        None,
        [user.email],
    )


@shared_task(**RETRY)
def send_registration_decision(user_id):
    user = User.objects.get(pk=user_id)
    if user.registration_status == User.RegistrationStatus.APPROVED:
        subject = "Your Academic Helpdesk registration is approved"
        text = f"You can now sign in: {settings.SITE_URL}{reverse('login')}"
    elif user.registration_status == User.RegistrationStatus.REJECTED:
        subject = "Your Academic Helpdesk registration was not approved"
        link = f"{settings.SITE_URL}{reverse('register')}"
        text = (
            f"Reason: {user.rejection_reason}\n\n"
            f"You can correct the details and register again: {link}"
        )
    else:
        return
    send_mail(subject, f"Hello {user.full_name},\n\n{text}\n", None, [user.email])


@shared_task
def clear_expired_sessions():
    call_command("clearsessions")
