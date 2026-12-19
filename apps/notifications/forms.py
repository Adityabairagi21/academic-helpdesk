from django import forms

from apps.core.forms import StyledMixin
from apps.institution.models import Department

from .models import Announcement


class AnnouncementTextForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Announcement
        fields = ["title", "body"]
        widgets = {"body": forms.Textarea(attrs={"rows": 8})}
        labels = {"body": "Message"}


class AnnouncementForm(AnnouncementTextForm):
    class Meta(AnnouncementTextForm.Meta):
        fields = ["title", "body", "audience", "department"]
        labels = {"body": "Message", "audience": "Who should see this?"}
        help_texts = {"audience": "This and the department cannot be changed after publishing."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["department"]
        field.queryset = Department.objects.filter(is_active=True)
        field.empty_label = "All departments"
