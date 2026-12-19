from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse

from apps.core.models import AppendOnlyModel


class ChatSession(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="chat_sessions"
    )
    title = models.CharField(max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "chat_sessions"
        ordering = ["-updated_at", "-id"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("assistant-session", args=[self.pk])


class ChatMessage(models.Model):
    class Role(models.TextChoices):
        USER = "user", "Student"
        ASSISTANT = "assistant", "Assistant"

    class Status(models.TextChoices):
        QUEUED = "queued", "Waiting"
        RUNNING = "running", "Working"
        DONE = "done", "Done"

    class Outcome(models.TextChoices):
        NONE = "", "Not finished"
        ANSWERED = "answered", "Answered"
        INSUFFICIENT = "insufficient_evidence", "No answer in the documents"
        PERSONAL = "personal_data", "Asked for personal records"
        FAILED = "failed", "Failed"

    session = models.ForeignKey(ChatSession, on_delete=models.PROTECT, related_name="messages")
    role = models.CharField(max_length=10, choices=Role)
    content = models.TextField(blank=True)
    # The fields below are only used on the assistant's messages.
    question = models.OneToOneField(
        "self", null=True, on_delete=models.PROTECT, related_name="answer"
    )
    rewritten_question = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=10, choices=Status, default=Status.DONE)
    stage = models.CharField(max_length=20, blank=True)
    outcome = models.CharField(max_length=25, choices=Outcome, default=Outcome.NONE, blank=True)
    # The best passage's score, kept so the threshold can be checked against real questions.
    top_score = models.FloatField(null=True)
    latency_ms = models.PositiveIntegerField(null=True)
    helpdesk_query = models.OneToOneField(
        "helpdesk.HelpdeskQuery",
        null=True,
        on_delete=models.PROTECT,
        related_name="chat_message",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "chat_messages"
        ordering = ["id"]
        indexes = [
            models.Index(fields=["session", "id"], name="chat_session_idx"),
            models.Index(fields=["outcome", "created_at"], name="chat_outcome_idx"),
            models.Index(fields=["status", "created_at"], name="chat_status_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                name="chat_message_status", condition=Q(status__in=["queued", "running", "done"])
            )
        ]

    def __str__(self):
        return f"{self.role} {self.pk}"

    @property
    def seconds(self):
        return None if self.latency_ms is None else round(self.latency_ms / 1000, 1)


class ChatMessageSource(AppendOnlyModel):
    """A copy of what an answer was based on, kept after the document changes."""

    message = models.ForeignKey(ChatMessage, on_delete=models.PROTECT, related_name="sources")
    chunk = models.ForeignKey(
        "knowledge.DocumentChunk", null=True, on_delete=models.SET_NULL, related_name="+"
    )
    document = models.ForeignKey(
        "knowledge.KnowledgeDocument", on_delete=models.PROTECT, related_name="+"
    )
    citation_no = models.PositiveSmallIntegerField()
    title_snapshot = models.CharField(max_length=200)
    version_snapshot = models.PositiveIntegerField()
    section_snapshot = models.CharField(max_length=200, blank=True)
    page_snapshot = models.CharField(max_length=30, blank=True)
    excerpt_snapshot = models.TextField()
    rerank_score = models.FloatField()

    class Meta:
        db_table = "chat_message_sources"
        ordering = ["citation_no"]
        constraints = [
            models.UniqueConstraint(
                fields=["message", "citation_no"], name="chat_source_number_unique"
            )
        ]

    def __str__(self):
        return f"[{self.citation_no}] {self.title_snapshot}"


class ChatAnswerFeedback(models.Model):
    message = models.OneToOneField(ChatMessage, on_delete=models.PROTECT, related_name="feedback")
    helpful = models.BooleanField()
    comment = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "chat_answer_feedback"

    def __str__(self):
        return "helpful" if self.helpful else "not helpful"
