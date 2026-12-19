import logging
from datetime import timedelta

from celery import shared_task
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.core.queueing import enqueue

from .emails import build
from .models import Announcement, Notification, NotificationDeliveryLog

logger = logging.getLogger(__name__)
EmailStatus = Notification.EmailStatus

# Waits between attempts. After the last one the email is marked failed.
RETRY_MINUTES = (1, 5, 30, 120, 720)
# A worker that stops while sending gives the email up after this long.
LEASE = timedelta(minutes=5)
SWEEP_SIZE = 500
BATCH = 1000


@shared_task
def deliver_email(notification_id):
    with transaction.atomic():
        notification = (
            Notification.objects.select_for_update(skip_locked=True, of=("self",))
            .select_related("recipient")
            .filter(pk=notification_id, email_status=EmailStatus.PENDING)
            .first()
        )
        now = timezone.now()
        # The first attempt may run at once; after that, the lease or retry time must pass.
        claimed = notification and (
            notification.email_attempts == 0
            and notification.email_next_at <= notification.created_at + timedelta(minutes=1)
            or notification.email_next_at <= now
        )
        if not claimed:
            return
        notification.email_next_at = now + LEASE
        notification.save(update_fields=["email_next_at"])
    attempt, problem = notification.email_attempts + 1, ""
    try:
        content = build(notification) if notification.recipient.is_active else None
        if content:
            send_mail(content[0], content[1], None, [notification.recipient.email])
        status = EmailStatus.SENT if content else EmailStatus.SKIPPED
    except Exception as exc:
        # The class name only: mail errors can contain addresses.
        problem = type(exc).__name__
        logger.warning("Email for notification %s failed: %s", notification_id, problem)
        final = attempt > len(RETRY_MINUTES)
        status = EmailStatus.FAILED if final else EmailStatus.PENDING
        if not final:
            wait = timedelta(minutes=RETRY_MINUTES[attempt - 1])
            notification.email_next_at = timezone.now() + wait
    notification.email_attempts, notification.email_status = attempt, status
    with transaction.atomic():
        notification.save(update_fields=["email_attempts", "email_status", "email_next_at"])
        NotificationDeliveryLog.objects.create(
            notification=notification,
            channel="email",
            status="failed" if problem else status,
            attempt=attempt,
            error=problem,
        )


@shared_task
def sweep():
    """Queue whatever is due: emails missed while Redis was down, retries, announcements."""
    due = Notification.objects.filter(
        email_status=EmailStatus.PENDING, email_next_at__lte=timezone.now()
    ).order_by("email_next_at")
    for pk in list(due.values_list("pk", flat=True)[:SWEEP_SIZE]):
        enqueue(deliver_email, pk)
    late = timezone.now() - timedelta(minutes=1)
    waiting = Announcement.objects.filter(is_active=True, distributed_at=None, created_at__lte=late)
    for pk in list(waiting.values_list("pk", flat=True)):
        enqueue(distribute_announcement, pk)


def audience(announcement):
    """The active accounts an announcement is for."""
    people = User.objects.filter(
        is_active=True, registration_status=User.RegistrationStatus.APPROVED
    )
    students, staff = Q(role=User.Role.STUDENT), Q(role=User.Role.STAFF)
    if announcement.department_id:
        students &= Q(student_profile__department=announcement.department_id)
        staff &= Q(staff_profile__department=announcement.department_id)
    wanted = {"students": students, "staff": staff, "all": students | staff}
    return people.filter(wanted[announcement.audience])


@shared_task
def distribute_announcement(announcement_id):
    """Safe to run twice: rows that already exist are left alone."""
    announcement = Announcement.objects.get(pk=announcement_id)
    if announcement.distributed_at or not announcement.is_active:
        return
    link, last = f"{reverse('announcements')}#announcement-{announcement.pk}", 0
    while True:
        ids = list(
            audience(announcement)
            .filter(pk__gt=last)
            .order_by("pk")
            .values_list("pk", flat=True)[:BATCH]
        )
        if not ids:
            break
        Notification.objects.bulk_create(
            [
                Notification(
                    recipient_id=pk,
                    event="announcement",
                    dedupe_key=f"announcement:{announcement.pk}:{pk}",
                    title=f"Announcement: {announcement.title}",
                    link=link,
                )
                for pk in ids
            ],
            ignore_conflicts=True,
        )
        last = ids[-1]
    Announcement.objects.filter(pk=announcement.pk).update(distributed_at=timezone.now())
