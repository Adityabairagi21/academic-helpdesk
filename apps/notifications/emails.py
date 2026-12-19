"""Email wording. Emails never quote messages or files: people read those after signing in."""

from django.conf import settings

BUILDERS = {}


def builder(event):
    """Register a function for an event that needs more than its title and a link.

    It takes the recipient and returns (subject, text), or None if the email is out of date.
    Links that carry a secret are made here, at sending time, so they are never stored.
    """

    def register(function):
        BUILDERS[event] = function
        return function

    return register


def build(notification):
    if notification.event in BUILDERS:
        return BUILDERS[notification.event](notification.recipient)
    text = (
        f"Hello {notification.recipient.full_name},\n\n"
        f"{notification.title}\n\n"
        f"Sign in to read it: {settings.SITE_URL}{notification.link}\n"
    )
    return notification.title, text
