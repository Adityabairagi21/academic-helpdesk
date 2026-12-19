from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.text import Truncator

from apps.accounts.models import User
from apps.audit.services import record as audit
from apps.core.changes import apply_changes
from apps.core.permissions import require_admin
from apps.core.queueing import enqueue
from apps.institution.services import lock_active_department

from . import tasks
from .models import Announcement, Notification

EmailStatus = Notification.EmailStatus
# How long the minute sweep leaves a new email alone, so it does not race the direct task.
SWEEP_GRACE = timedelta(seconds=30)


def notify(recipient, event, key, title, link, *, email=False, in_app=True):
    """Record a notification. Call it inside the transaction that causes it.

    The email is queued after commit. If the queue is down, the sweep sends it later.
    """
    if not recipient.is_active:
        return
    notification, created = Notification.objects.get_or_create(
        dedupe_key=f"{event}:{key}:{recipient.pk}",
        defaults={
            "recipient": recipient,
            "event": event,
            # One line, because the title is also the email subject.
            "title": Truncator(" ".join(title.split())).chars(300),
            "link": link,
            "in_app": in_app,
            "email_status": EmailStatus.PENDING if email else EmailStatus.NONE,
            "email_next_at": timezone.now() + SWEEP_GRACE if email else None,
        },
    )
    if created and email:
        transaction.on_commit(lambda: enqueue(tasks.deliver_email, notification.pk))


def notify_admins(event, key, title, link, *, exclude=None):
    for admin in User.objects.filter(role=User.Role.ADMIN, is_active=True).exclude(pk=exclude):
        notify(admin, event, key, title, link)


def mark_read(user, pk=None, link=None):
    unread = Notification.objects.filter(recipient=user, read_at=None)
    if pk:
        unread = unread.filter(pk=pk)
    if link:
        unread = unread.filter(link=link)
    return unread.update(read_at=timezone.now())


@transaction.atomic
def publish_announcement(actor, *, title, body, audience, department=None):
    require_admin(actor)
    if department:
        lock_active_department(department.pk)
    announcement = Announcement.objects.create(
        title=title, body=body, audience=audience, department=department, published_by=actor
    )
    audit("announcement.published", announcement, actor=actor)
    transaction.on_commit(lambda: enqueue(tasks.distribute_announcement, announcement.pk))
    return announcement


@transaction.atomic
def update_announcement(actor, pk, values):
    """Text and visibility only. The audience is fixed, because people were already notified."""
    require_admin(actor)
    announcement = Announcement.objects.select_for_update().get(pk=pk)
    changes = apply_changes(announcement, values)
    if changes:
        announcement.save()
        audit("announcement.updated", announcement, actor=actor, changes=changes)
    return announcement
