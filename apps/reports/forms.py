from datetime import timedelta

from django import forms
from django.utils import timezone

from apps.core.forms import StyledMixin
from apps.helpdesk.models import HelpdeskQuery
from apps.institution.models import Department, QueryCategory

DAYS = 30
MOST_DAYS = 400


class PeriodForm(StyledMixin, forms.Form):
    """Empty dates mean the last 30 days."""

    date_from = forms.DateField(
        required=False, label="From", widget=forms.DateInput(attrs={"type": "date"})
    )
    date_to = forms.DateField(
        required=False, label="To", widget=forms.DateInput(attrs={"type": "date"})
    )

    def __init__(self, data=None, **kwargs):
        today = timezone.localdate()
        values = {"date_from": today - timedelta(days=DAYS - 1), "date_to": today}
        given = {key: value for key, value in (data or {}).items() if value}
        if "date_to" in given and "date_from" not in given:
            values.pop("date_from")
        super().__init__({**{k: v.isoformat() for k, v in values.items()}, **given}, **kwargs)

    def clean(self):
        values = super().clean()
        start, end = values.get("date_from"), values.get("date_to")
        if end and not start and "date_from" not in self.errors:
            start = values["date_from"] = end - timedelta(days=DAYS - 1)
        if start and end:
            if start > end:
                self.add_error("date_to", "This must not be before the first day.")
            elif (end - start).days >= MOST_DAYS:
                self.add_error("date_from", f"Choose at most {MOST_DAYS} days.")
        return values


class QueryReportForm(PeriodForm):
    department = forms.ModelChoiceField(
        Department.objects.all(), required=False, empty_label="Any department"
    )
    category = forms.ModelChoiceField(
        QueryCategory.objects.all(), required=False, empty_label="Any category"
    )
    status = forms.ChoiceField(
        required=False, choices=[("", "Any status"), *HelpdeskQuery.Status.choices]
    )
