from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import AppendOnlyModel


class HelpdeskQuery(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ASSIGNED = "assigned", "Assigned"
        IN_PROGRESS = "in_progress", "In progress"
        AWAITING_STUDENT = "awaiting_student", "Awaiting student"
        RESOLVED = "resolved", "Resolved"
        CLOSED = "closed", "Closed"
        REOPENED = "reopened", "Reopened"

    class Priority(models.TextChoices):
        LOW = "low", "Low"
        NORMAL = "normal", "Normal"
        HIGH = "high", "High"
        URGENT = "urgent", "Urgent"

    query_number = models.CharField(max_length=20, unique=True, null=True)  # noqa: DJ001
    # Made when the form opens, so sending the same form twice creates one query.
    client_token = models.UUIDField(unique=True)
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="queries"
    )
    subject = models.CharField(max_length=200)
    description = models.TextField(max_length=5000)
    category = models.ForeignKey(
        "institution.QueryCategory", null=True, on_delete=models.PROTECT, related_name="queries"
    )
    priority = models.CharField(max_length=10, choices=Priority, default=Priority.NORMAL)
    department = models.ForeignKey(
        "institution.Department", null=True, on_delete=models.PROTECT, related_name="queries"
    )
    assigned_staff = models.ForeignKey(
        "accounts.StaffProfile", null=True, on_delete=models.PROTECT, related_name="queries"
    )
    status = models.CharField(max_length=20, choices=Status, default=Status.PENDING)
    lock_version = models.PositiveIntegerField(default=1)
    # Both are empty exactly while the query is open.
    resolved_at = models.DateTimeField(null=True)
    closed_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "helpdesk_queries"
        constraints = [
            models.CheckConstraint(
                name="query_status_valid",
                condition=Q(
                    status__in=[
                        "pending",
                        "assigned",
                        "in_progress",
                        "awaiting_student",
                        "resolved",
                        "closed",
                        "reopened",
                    ]
                ),
            ),
            models.CheckConstraint(
                name="query_priority_valid",
                condition=Q(priority__in=["low", "normal", "high", "urgent"]),
            ),
        ]
        indexes = [
            models.Index(
                fields=["assigned_staff", "status", "created_at"], name="query_staff_queue_idx"
            ),
            models.Index(fields=["student", "created_at"], name="query_student_idx"),
            models.Index(
                fields=["department", "status", "created_at"], name="query_department_idx"
            ),
            models.Index(fields=["status", "created_at"], name="query_status_idx"),
            models.Index(fields=["category", "created_at"], name="query_category_idx"),
            models.Index(fields=["created_at"], name="query_created_idx"),
        ]

    def __str__(self):
        return self.query_number or "New query"


Status = HelpdeskQuery.Status


class QueryMessage(AppendOnlyModel):
    class Kind(models.TextChoices):
        REPLY = "reply", "Reply"
        INFORMATION_REQUEST = "information_request", "Information requested"
        RESOLUTION = "resolution", "Resolution"
        REOPEN_REASON = "reopen_reason", "Reopened"

    query = models.ForeignKey(HelpdeskQuery, on_delete=models.PROTECT, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    sender_role = models.CharField(max_length=10)
    kind = models.CharField(max_length=20, choices=Kind, default=Kind.REPLY)
    body = models.TextField(max_length=5000)

    class Meta:
        db_table = "query_messages"
        ordering = ["id"]

    def __str__(self):
        return f"{self.kind} {self.pk}"


class QueryAttachment(AppendOnlyModel):
    query = models.ForeignKey(HelpdeskQuery, on_delete=models.PROTECT, related_name="attachments")
    # Empty for files sent with the query itself.
    message = models.ForeignKey(
        QueryMessage, null=True, on_delete=models.PROTECT, related_name="attachments"
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    original_name = models.CharField(max_length=150)
    storage_key = models.CharField(max_length=100, unique=True)
    content_type = models.CharField(max_length=100)
    size = models.PositiveIntegerField()
    checksum_sha256 = models.CharField(max_length=64)

    class Meta:
        db_table = "query_attachments"
        ordering = ["id"]

    def __str__(self):
        return self.original_name


class QueryStatusHistory(AppendOnlyModel):
    query = models.ForeignKey(
        HelpdeskQuery, on_delete=models.PROTECT, related_name="status_history"
    )
    from_status = models.CharField(max_length=20, choices=Status, blank=True)
    to_status = models.CharField(max_length=20, choices=Status)
    # Empty when the system made the change.
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    # Students can read this. Internal reasons belong in the assignment history.
    remarks = models.CharField(max_length=500, blank=True)

    class Meta:
        db_table = "query_status_history"
        ordering = ["id"]

    def __str__(self):
        return f"{self.from_status} to {self.to_status}"


class QueryAssignmentHistory(AppendOnlyModel):
    class Action(models.TextChoices):
        ASSIGNED = "assigned", "Assigned"
        REASSIGNED = "reassigned", "Reassigned"
        FORWARDED = "forwarded", "Forwarded"
        RELEASED = "released", "Released"

    query = models.ForeignKey(
        HelpdeskQuery, on_delete=models.PROTECT, related_name="assignment_history"
    )
    action = models.CharField(max_length=12, choices=Action)
    from_department = models.ForeignKey(
        "institution.Department", null=True, on_delete=models.PROTECT, related_name="+"
    )
    to_department = models.ForeignKey(
        "institution.Department", null=True, on_delete=models.PROTECT, related_name="+"
    )
    from_staff = models.ForeignKey(
        "accounts.StaffProfile", null=True, on_delete=models.PROTECT, related_name="+"
    )
    to_staff = models.ForeignKey(
        "accounts.StaffProfile", null=True, on_delete=models.PROTECT, related_name="+"
    )
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    reason = models.CharField(max_length=500, blank=True)

    class Meta:
        db_table = "query_assignment_history"
        ordering = ["id"]

    def __str__(self):
        return f"{self.action} {self.pk}"


class ServiceFeedback(models.Model):
    query = models.OneToOneField(HelpdeskQuery, on_delete=models.PROTECT, related_name="feedback")
    rating = models.PositiveSmallIntegerField()
    comment = models.CharField(max_length=1000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "service_feedback"
        constraints = [
            models.CheckConstraint(
                name="feedback_rating_valid", condition=Q(rating__gte=1, rating__lte=5)
            )
        ]

    def __str__(self):
        return f"{self.rating}/5"
