from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core import signing
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from apps.notifications.emails import builder

from .models import User

VERIFY_SALT = "accounts.verify-email"
Status = User.RegistrationStatus


def _url(name, *args):
    return f"{settings.SITE_URL}{reverse(name, args=args)}"


def _password_url(user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    return _url("password-reset-confirm", uid, default_token_generator.make_token(user))


@builder("verify_email")
def verification(user):
    if user.registration_status != Status.PENDING or user.email_verified_at:
        return None
    link = _url("verify-email", signing.dumps([user.pk, user.email], salt=VERIFY_SALT))
    return (
        "Verify your email for Academic Helpdesk",
        f"Hello {user.full_name},\n\n"
        "Open this link and enter the password you chose to verify your email address. "
        "It expires in 3 days. An administrator reviews your registration after this step.\n\n"
        f"{link}\n\n"
        "If you did not register, ignore this email.\n",
    )


@builder("registration_decision")
def registration_decision(user):
    if user.registration_status == Status.APPROVED:
        subject = "Your Academic Helpdesk registration is approved"
        text = f"You can now sign in: {_url('login')}"
    elif user.registration_status == Status.REJECTED:
        subject = "Your Academic Helpdesk registration was not approved"
        text = (
            f"Reason: {user.rejection_reason}\n\n"
            f"You can correct the details and register again: {_url('register')}"
        )
    else:
        return None
    return subject, f"Hello {user.full_name},\n\n{text}\n"


@builder("staff_invitation")
def staff_invitation(user):
    if user.has_usable_password() or not user.can_sign_in:
        return None
    return (
        "Your Academic Helpdesk staff account",
        f"Hello {user.full_name},\n\n"
        "An administrator created a staff account for you. Choose your password here within "
        f"one hour:\n\n{_password_url(user)}\n\n"
        f"If the link has expired, request a new one: {_url('password-reset')}\n",
    )


def password_reset(user):
    return (
        "Reset your Academic Helpdesk password",
        f"Hello {user.full_name},\n\n"
        "Use this link to choose a new password. It works once and expires in one hour.\n\n"
        f"{_password_url(user)}\n\n"
        "If you did not ask for this, ignore this email. Your password has not changed.\n",
    )
