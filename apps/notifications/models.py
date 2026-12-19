from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import AppendOnlyModel


class Notification(models.Model):
    """One message for one person. The row is also the queue entry for its email."""

    class EmailStatus(models.TextChoices):
        NONE = "none", "No email"
        PENDING = "pending", "Waiting"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"
        SKIPPED = "skipped", "No longer needed"

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="notifications"
    )
    event = models.CharField(max_length=40)
    # Stops a retried task from telling someone the same thing twice.
    dedupe_key = models.CharField(max_length=150, unique=True)
    title = models.CharField(max_length=300)
    link = models.CharField(max_length=200)
    # False for emails to people who cannot sign in yet.
    in_app = models.BooleanField(default=True)
    read_at = models.DateTimeField(null=True)
    email_status = models.CharField(max_length=10, choices=EmailStatus, default=EmailStatus.NONE)
    email_attempts = models.PositiveSmallIntegerField(default=0)
    email_next_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "notifications"
        ordering = ["-id"]
        indexes = [
            models.Index(
                fields=["recipient", "read_at", "created_at"], name="notification_unread_idx"
            ),
            models.Index(fields=["email_status", "email_next_at"], name="notification_email_idx"),
        ]

    def __str__(self):
        return f"{self.event} {self.pk}"


class NotificationDeliveryLog(AppendOnlyModel):
    notification = models.ForeignKey(
        Notification, on_delete=models.PROTECT, related_name="deliveries"
    )
    channel = models.CharField(max_length=10)
    status = models.CharField(max_length=10)
    attempt = models.PositiveSmallIntegerField()
    error = models.CharField(max_length=200, blank=True)

    class Meta:
        db_table = "notification_delivery_logs"

    def __str__(self):
        return f"{self.channel} {self.status}"


class Announcement(models.Model):
    class Audience(models.TextChoices):
        ALL = "all", "Students and staff"
        STUDENTS = "students", "Students"
        STAFF = "staff", "Staff"

    title = models.CharField(max_length=200)
    body = models.TextField(max_length=5000)
    audience = models.CharField(max_length=10, choices=Audience, default=Audience.ALL)
    department = models.ForeignKey(
        "institution.Department",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="announcements",
    )
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    is_active = models.BooleanField(default=True)
    # Empty until every targeted person has a notification.
    distributed_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "announcements"
        ordering = ["-id"]
        constraints = [
            models.CheckConstraint(
                name="announcement_audience_valid",
                condition=Q(audience__in=["all", "students", "staff"]),
            )
        ]

    def __str__(self):
        return self.title
