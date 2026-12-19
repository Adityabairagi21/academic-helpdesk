from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class KnowledgeDocument(models.Model):
    title = models.CharField(max_length=200)
    category = models.ForeignKey(
        "institution.QueryCategory",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="documents",
    )
    # The department that owns the document. Who may read it is set by the access policies.
    department = models.ForeignKey(
        "institution.Department",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="documents",
    )
    # The single switch that decides which text can be found. Only lifecycle.py moves it.
    current_version = models.ForeignKey(
        "DocumentVersion", null=True, on_delete=models.PROTECT, related_name="+"
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "knowledge_documents"
        ordering = ["title", "id"]

    def __str__(self):
        return self.title

    @property
    def state(self):
        return self.current_version.state if self.current_version else "Not live"


class DocumentVersion(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", "Waiting"
        PROCESSING = "processing", "Processing"
        NEEDS_REVIEW = "needs_review", "Needs review"
        INDEXED = "indexed", "Ready"
        FAILED = "failed", "Failed"
        SUPERSEDED = "superseded", "Replaced"
        REMOVED = "removed", "Removed"

    # Versions that are, or may still become, the live one.
    OPEN = (Status.QUEUED, Status.PROCESSING, Status.NEEDS_REVIEW, Status.INDEXED)

    document = models.ForeignKey(
        KnowledgeDocument, on_delete=models.PROTECT, related_name="versions"
    )
    version_no = models.PositiveIntegerField()
    original_name = models.CharField(max_length=150)
    storage_key = models.CharField(max_length=255, unique=True)
    content_type = models.CharField(max_length=100)
    size = models.PositiveIntegerField()
    checksum_sha256 = models.CharField(max_length=64, db_index=True)
    status = models.CharField(max_length=15, choices=Status, default=Status.QUEUED)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    page_count = models.PositiveIntegerField(null=True)
    # Reasons to look before indexing, and things worth knowing. Lists of sentences.
    warnings = models.JSONField(default=list)
    notes = models.JSONField(default=list)
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    confirmed_at = models.DateTimeField(null=True)
    # True while Chroma may hold vectors, so the clean-up knows what is left to delete.
    has_vectors = models.BooleanField(default=False)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "document_versions"
        ordering = ["-version_no"]
        constraints = [
            models.UniqueConstraint(
                fields=["document", "version_no"], name="document_version_unique"
            ),
            models.CheckConstraint(
                name="document_version_dates",
                condition=Q(effective_to=None) | Q(effective_to__gte=F("effective_from")),
            ),
            models.CheckConstraint(
                name="document_version_status",
                condition=Q(
                    status__in=[
                        "queued",
                        "processing",
                        "needs_review",
                        "indexed",
                        "failed",
                        "superseded",
                        "removed",
                    ]
                ),
            ),
        ]

    def __str__(self):
        return f"{self.document} v{self.version_no}"

    @property
    def is_current(self):
        return self.document.current_version_id == self.pk

    @property
    def state(self):
        """What an Admin needs to know: the status together with the dates."""
        if self.status != self.Status.INDEXED:
            return self.get_status_display()
        if not self.is_current:
            return f"Starts on {self.effective_from:%d %b %Y}"
        if self.effective_to and self.effective_to < timezone.localdate():
            return "Expired"
        return "Live"


class DocumentAccessPolicy(models.Model):
    """One group that may read a document. Without any, only Admins can."""

    class Audience(models.TextChoices):
        ALL = "all", "Students and staff"
        STUDENTS = "students", "Students"
        STAFF = "staff", "Staff"

    document = models.ForeignKey(
        KnowledgeDocument, on_delete=models.CASCADE, related_name="policies"
    )
    audience = models.CharField(max_length=10, choices=Audience)
    # Empty means every department.
    department = models.ForeignKey(
        "institution.Department", null=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        db_table = "document_access_policies"
        constraints = [
            models.UniqueConstraint(
                fields=["document", "audience", "department"], name="document_policy_unique"
            ),
            models.CheckConstraint(
                name="document_policy_audience",
                condition=Q(audience__in=["all", "students", "staff"]),
            ),
        ]

    def __str__(self):
        return f"{self.audience} {self.department_id or 'everywhere'}"


class DocumentChunk(models.Model):
    version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="chunks")
    chunk_index = models.PositiveIntegerField()
    vector_id = models.CharField(max_length=120, unique=True)
    page_start = models.PositiveIntegerField(null=True)
    page_end = models.PositiveIntegerField(null=True)
    section = models.CharField(max_length=200, blank=True)
    # Migration 0002 adds a FULLTEXT index here for keyword search.
    content = models.TextField()
    token_count = models.PositiveIntegerField()
    embedding_model = models.CharField(max_length=60)

    class Meta:
        db_table = "document_chunks"
        ordering = ["version", "chunk_index"]
        constraints = [
            models.UniqueConstraint(
                fields=["version", "chunk_index", "embedding_model"], name="document_chunk_unique"
            )
        ]

    def __str__(self):
        return self.vector_id


class DocumentProcessingJob(models.Model):
    """The row is the queue: a lost Redis message only delays the work by a minute."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Waiting"
        RUNNING = "running", "Running"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="jobs")
    status = models.CharField(max_length=10, choices=Status, default=Status.QUEUED)
    stage = models.CharField(max_length=20, blank=True)
    attempt = models.PositiveSmallIntegerField(default=0)
    error = models.CharField(max_length=300, blank=True)
    # When it may run next. While running, the time after which the worker counts as lost.
    next_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "document_processing_jobs"
        ordering = ["-id"]
        indexes = [models.Index(fields=["status", "next_at"], name="document_job_due_idx")]

    def __str__(self):
        return f"job {self.pk} {self.status}"
