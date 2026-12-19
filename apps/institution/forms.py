from django import forms
from django.core.validators import RegexValidator
from django.db.models import Q

from apps.core.forms import StyledMixin

from .models import Department, Faq, QueryCategory


def active_or_current(model, current):
    """Active choices, plus the one already saved so other fields stay editable."""
    return model.objects.filter(Q(is_active=True) | Q(pk=current))


class DepartmentForm(StyledMixin, forms.ModelForm):
    code = forms.CharField(
        max_length=20,
        validators=[RegexValidator(r"\A[A-Za-z0-9-]+\Z", "Use letters, numbers and hyphens only.")],
        help_text="Short and unique, for example CSE",
    )

    class Meta:
        model = Department
        fields = ["name", "code"]

    def clean_code(self):
        return self.cleaned_data["code"].upper()


class CategoryForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = QueryCategory
        fields = ["name", "department"]
        help_texts = {"department": "Queries go here. Leave empty for an Admin to assign them."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["department"]
        field.queryset = active_or_current(Department, self.instance.department_id)
        field.empty_label = "No department"


class FaqForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Faq
        fields = ["category", "question", "answer", "keywords"]
        widgets = {"answer": forms.Textarea(attrs={"rows": 8})}
        help_texts = {"keywords": "Other words people may search for, separated by commas"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["category"]
        field.queryset = active_or_current(QueryCategory, self.instance.category_id)
        field.empty_label = "Choose a category"


class SettingsForm(StyledMixin, forms.Form):
    assignment_mode = forms.ChoiceField(
        label="Assigning new queries",
        choices=[
            ("auto", "Automatic, to the staff member with the fewest open queries"),
            ("manual", "Manual, an Admin assigns every query"),
        ],
    )
    auto_close_days = forms.IntegerField(
        label="Close resolved queries after (days)", min_value=1, max_value=90
    )
    reopen_days = forms.IntegerField(
        label="Let students reopen closed queries for (days)", min_value=1, max_value=90
    )
