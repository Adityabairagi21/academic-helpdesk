from django.db import models
from django.db.models import Q

from apps.core.models import AppendOnlyModel


class LlmModelConfiguration(models.Model):
    """Which model does which job. A purpose without its own row uses "default"."""

    purpose = models.CharField(max_length=30)
    model_name = models.CharField(max_length=100)
    temperature = models.FloatField(default=0)
    context_tokens = models.PositiveIntegerField(default=8192)
    timeout_s = models.PositiveIntegerField(default=90)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "llm_model_configurations"
        constraints = [
            models.UniqueConstraint(
                fields=["purpose", "model_name"], name="llm_configuration_unique"
            ),
            models.CheckConstraint(
                name="llm_temperature_valid", condition=Q(temperature__gte=0, temperature__lte=2)
            ),
        ]

    def __str__(self):
        return f"{self.purpose}: {self.model_name}"


class AiProcessingLog(AppendOnlyModel):
    """One call to the model: its cost and result, never the text."""

    configuration = models.ForeignKey(
        LlmModelConfiguration, on_delete=models.PROTECT, related_name="logs"
    )
    purpose = models.CharField(max_length=30)
    related_type = models.CharField(max_length=60)
    related_id = models.BigIntegerField()
    status = models.CharField(max_length=10)
    prompt_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    latency_ms = models.PositiveIntegerField()
    error_code = models.CharField(max_length=20, blank=True)

    class Meta:
        db_table = "ai_processing_logs"
        indexes = [models.Index(fields=["purpose", "created_at"], name="ai_log_purpose_idx")]

    def __str__(self):
        return f"{self.purpose} {self.status}"
