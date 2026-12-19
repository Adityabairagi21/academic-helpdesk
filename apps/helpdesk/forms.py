import uuid

from django import forms

from apps.accounts.models import User
from apps.core.forms import StyledMixin
from apps.institution.forms import active_or_current
from apps.institution.models import Department, QueryCategory

from .attachments import ACCEPT, MAX_FILES, check_files
from .models import HelpdeskQuery

FILE_HELP = f"Up to {MAX_FILES} files, 5 MB each: PDF, PNG, JPG or DOCX."


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class FilesField(forms.FileField):
    def __init__(self, **kwargs):
        widget = MultipleFileInput(attrs={"accept": ACCEPT})
        super().__init__(
            required=False, label="Attachments", help_text=FILE_HELP, widget=widget, **kwargs
        )

    def clean(self, data, initial=None):
        files = [super(FilesField, self).clean(item, initial) for item in data or [] if item]
        check_files(files)
        return files


def text_area(rows):
    return forms.Textarea(attrs={"rows": rows})


class QueryForm(StyledMixin, forms.Form):
    client_token = forms.UUIDField(widget=forms.HiddenInput)
    category = forms.ModelChoiceField(
        QueryCategory.objects.filter(is_active=True),
        required=False,
        empty_label="Not sure",
        help_text="This decides which department receives your query.",
    )
    subject = forms.CharField(max_length=200)
    description = forms.CharField(max_length=5000, widget=text_area(7))
    files = FilesField()

    @classmethod
    def blank(cls):
        return cls(initial={"client_token": uuid.uuid4()})


class ActionForm(StyledMixin, forms.Form):
    """Base for changes to one query. `lock_version` is the version the person was looking at."""

    lock_version = forms.IntegerField(min_value=1, widget=forms.HiddenInput)

    def __init__(self, *args, actor, query, **kwargs):
        super().__init__(*args, **kwargs)
        self.actor, self.query = actor, query


class MessageForm(ActionForm):
    body = forms.CharField(label="Message", max_length=5000, widget=text_area(5))
    files = FilesField()


class ReplyForm(MessageForm):
    lock_version = None


class ForwardForm(ActionForm):
    department = forms.ModelChoiceField(
        Department.objects.filter(is_active=True), empty_label="Choose a department"
    )
    reason = forms.CharField(max_length=500, help_text="Staff and Admins can read this.")


class StaffChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, user):
        return f"{user.full_name}, {user.staff_profile.department.name}"


class AssignForm(ActionForm):
    staff = StaffChoiceField(
        User.objects.filter(role="staff", is_active=True)
        .select_related("staff_profile__department")
        .order_by("staff_profile__department__name", "full_name"),
        empty_label="Choose a staff member",
    )
    reason = forms.CharField(required=False, max_length=500, label="Note (optional)")


class CloseForm(ActionForm):
    reason = forms.CharField(required=False, max_length=500, help_text="The student can read this.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.actor.role == "admin":
            self.fields["reason"].required = True
        else:
            del self.fields["reason"]


class ReopenForm(ActionForm):
    reason = forms.CharField(
        label="What still needs attention?", max_length=2000, widget=text_area(3)
    )


class ClassifyForm(ActionForm):
    category = forms.ModelChoiceField(
        QueryCategory.objects.none(), required=False, empty_label="No category"
    )
    priority = forms.ChoiceField(choices=HelpdeskQuery.Priority.choices)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = active_or_current(QueryCategory, self.query.category_id)


class FeedbackForm(ActionForm):
    lock_version = None
    rating = forms.TypedChoiceField(
        label="How was this handled?",
        coerce=int,
        choices=[
            ("", "Choose a rating"),
            (5, "5, very good"),
            (4, "4, good"),
            (3, "3, acceptable"),
            (2, "2, poor"),
            (1, "1, very poor"),
        ],
    )
    comment = forms.CharField(
        required=False, label="Comment (optional)", max_length=1000, widget=text_area(3)
    )


class QueryFilterForm(StyledMixin, forms.Form):
    ADMIN_ONLY = ("department", "staff")

    search = forms.CharField(required=False, max_length=100, label="Subject or query no.")
    status = forms.ChoiceField(
        required=False,
        choices=[("", "Any status"), ("open", "All open"), *HelpdeskQuery.Status.choices],
    )
    priority = forms.ChoiceField(
        required=False, choices=[("", "Any priority"), *HelpdeskQuery.Priority.choices]
    )
    category = forms.ModelChoiceField(
        QueryCategory.objects.all(), required=False, empty_label="Any category"
    )
    department = forms.ModelChoiceField(
        Department.objects.all(), required=False, empty_label="Any department"
    )
    staff = StaffChoiceField(
        User.objects.filter(role="staff")
        .select_related("staff_profile__department")
        .order_by("full_name"),
        required=False,
        empty_label="Anyone",
    )
    date_from = forms.DateField(
        required=False, label="From", widget=forms.DateInput(attrs={"type": "date"})
    )
    date_to = forms.DateField(
        required=False, label="To", widget=forms.DateInput(attrs={"type": "date"})
    )
    ordering = forms.ChoiceField(
        required=False,
        label="Sort by",
        choices=[("newest", "Newest first"), ("oldest", "Oldest first")],
    )

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)
        if actor.role != "admin":
            for name in self.ADMIN_ONLY:
                del self.fields[name]
        if actor.role == "student":
            del self.fields["priority"]
