from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import AppendOnlyModel
from apps.helpdesk.models import HelpdeskQuery


class QueryAnalysis(models.Model):
    """What the model suggested for a query. The values in force are on the query itself.

    The row is also the durable job: it is created with the query and retried until it is done.
    """

    class Status(models.TextChoices):
        QUEUED = "queued", "Waiting"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    class Sentiment(models.TextChoices):
        NONE = "", "Unknown"
        POSITIVE = "positive", "Positive"
        NEUTRAL = "neutral", "Neutral"
        NEGATIVE = "negative", "Worried or unhappy"

    query = models.OneToOneField(HelpdeskQuery, on_delete=models.PROTECT, related_name="analysis")
    status = models.CharField(max_length=10, choices=Status, default=Status.QUEUED)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField()
    suggested_category = models.ForeignKey(
        "institution.QueryCategory", null=True, on_delete=models.PROTECT, related_name="+"
    )
    suggested_priority = models.CharField(
        max_length=10, choices=HelpdeskQuery.Priority.choices, blank=True
    )
    sentiment = models.CharField(
        max_length=10, choices=Sentiment, default=Sentiment.NONE, blank=True
    )
    raw_output = models.JSONField(default=dict)
    # Set when a person saves the category and priority. The model never overrides them.
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        db_table = "query_ai_analysis"
        indexes = [models.Index(fields=["status", "next_attempt_at"], name="analysis_due_idx")]

    def __str__(self):
        return f"Analysis of {self.query_id}: {self.status}"


class QuerySimilarityMatch(models.Model):
    """An earlier query about the same matter, found when the newer one was analysed."""

    query = models.ForeignKey(HelpdeskQuery, on_delete=models.PROTECT, related_name="matches")
    similar = models.ForeignKey(HelpdeskQuery, on_delete=models.PROTECT, related_name="+")
    score = models.FloatField()

    class Meta:
        db_table = "query_similarity_matches"
        ordering = ["-score", "-similar_id"]
        constraints = [
            models.UniqueConstraint(fields=["query", "similar"], name="similarity_pair_unique"),
            models.CheckConstraint(
                name="similarity_not_itself", condition=~Q(query=models.F("similar"))
            ),
        ]

    def __str__(self):
        return f"{self.query_id} resembles {self.similar_id}"


class QueryResponseDraft(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", "Waiting"
        RUNNING = "running", "Working"
        READY = "ready", "Ready"
        EMPTY = "empty", "Nothing found in the documents"
        FAILED = "failed", "Failed"
        POSTED = "posted", "Sent"
        DISCARDED = "discarded", "Discarded"

    WAITING = (Status.QUEUED, Status.RUNNING)

    query = models.ForeignKey(HelpdeskQuery, on_delete=models.PROTECT, related_name="drafts")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    status = models.CharField(max_length=10, choices=Status, default=Status.QUEUED)
    generated_text = models.TextField(blank=True)
    edited_text = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    message = models.OneToOneField(
        "helpdesk.QueryMessage", null=True, on_delete=models.PROTECT, related_name="draft"
    )
    latency_ms = models.PositiveIntegerField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "query_response_drafts"
        ordering = ["-id"]
        indexes = [models.Index(fields=["status", "created_at"], name="draft_status_idx")]

    def __str__(self):
        return f"Draft {self.pk}: {self.status}"

    @property
    def text(self):
        return self.edited_text or self.generated_text


class QueryDraftSource(AppendOnlyModel):
    """A copy of what a draft was based on, kept after the document changes."""

    draft = models.ForeignKey(QueryResponseDraft, on_delete=models.PROTECT, related_name="sources")
    document = models.ForeignKey(
        "knowledge.KnowledgeDocument", on_delete=models.PROTECT, related_name="+"
    )
    citation_no = models.PositiveSmallIntegerField()
    title_snapshot = models.CharField(max_length=200)
    version_snapshot = models.PositiveIntegerField()
    section_snapshot = models.CharField(max_length=200, blank=True)
    page_snapshot = models.CharField(max_length=30, blank=True)
    excerpt_snapshot = models.TextField()

    class Meta:
        db_table = "query_draft_sources"
        ordering = ["citation_no"]
        constraints = [
            models.UniqueConstraint(
                fields=["draft", "citation_no"], name="draft_source_number_unique"
            )
        ]

    def __str__(self):
        return f"[{self.citation_no}] {self.title_snapshot}"


class DocumentSearch(models.Model):
    """A staff member's search. The worker that has the models loaded fills in the result."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Searching"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    text = models.CharField(max_length=500)
    status = models.CharField(max_length=10, choices=Status, default=Status.QUEUED)
    # [[chunk id, score]]. The passages are read again, with today's access rules, when shown.
    found = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "document_searches"
        indexes = [models.Index(fields=["status", "created_at"], name="doc_search_status_idx")]

    def __str__(self):
        return f"Search {self.pk}"
