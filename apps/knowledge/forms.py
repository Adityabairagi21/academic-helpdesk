from django import forms
from django.db.models import Q
from django.utils import timezone

from apps.core.files import check_file
from apps.core.forms import StyledMixin
from apps.institution.forms import active_or_current
from apps.institution.models import Department, QueryCategory

from .models import DocumentAccessPolicy, KnowledgeDocument

MAX_MB = 25
ALLOWED = (".pdf", ".docx", ".txt")


class DocumentField(forms.FileField):
    def __init__(self, **kwargs):
        super().__init__(
            help_text=f"PDF, DOCX or TXT, up to {MAX_MB} MB. Scanned PDFs cannot be read.",
            widget=forms.FileInput(attrs={"accept": ",".join(ALLOWED)}),
            **kwargs,
        )

    def clean(self, data, initial=None):
        file = super().clean(data, initial)
        check_file(file, allowed=ALLOWED, max_mb=MAX_MB)
        return file


def date_input():
    return forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class VersionForm(StyledMixin, forms.Form):
    file = DocumentField()
    effective_from = forms.DateField(
        required=False,
        label="Valid from",
        widget=date_input(),
        help_text="Leave empty for today. A later date keeps the live version until then.",
    )
    effective_to = forms.DateField(
        required=False,
        label="Valid until (optional)",
        widget=date_input(),
        help_text="After this date the document is no longer used.",
    )

    def clean(self):
        values = super().clean()
        if "effective_from" in values:
            start = values["effective_from"] = values["effective_from"] or timezone.localdate()
            end = values.get("effective_to")
            if end and end < start:
                self.add_error("effective_to", "This is before the first valid date.")
        return values


class DetailsForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = KnowledgeDocument
        fields = ["title", "category", "department"]
        labels = {"department": "Owned by"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, model in (("category", QueryCategory), ("department", Department)):
            field = self.fields[name]
            field.queryset = active_or_current(model, getattr(self.instance, f"{name}_id"))
            field.empty_label = f"No {name}"


class AccessForm(StyledMixin, forms.Form):
    audience = forms.ChoiceField(
        required=False,
        label="Who can read this?",
        choices=[*DocumentAccessPolicy.Audience.choices, ("", "Only Admins")],
    )
    departments = forms.ModelMultipleChoiceField(
        Department.objects.none(),
        required=False,
        label="Only these departments",
        help_text="Leave all unticked for every department.",
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, current=None, **kwargs):
        """`current` is what access_of() returned for the saved document."""
        if current:
            kwargs["initial"] = current
        super().__init__(*args, **kwargs)
        field = self.fields["departments"]
        saved = [department.pk for department in current["departments"]] if current else []
        field.queryset = Department.objects.filter(Q(is_active=True) | Q(pk__in=saved))
        field.widget.attrs["class"] = "form-check-input"


class UploadForm(VersionForm, AccessForm, DetailsForm):
    """A new document: its details, its readers and its first file."""

    field_order = ["title", "file", "category", "department", "audience", "departments"]


class DocumentFilterForm(StyledMixin, forms.Form):
    search = forms.CharField(required=False, max_length=100, label="Title")
    category = forms.ModelChoiceField(
        QueryCategory.objects.all(), required=False, empty_label="Any category"
    )
