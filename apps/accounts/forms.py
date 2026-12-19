from django import forms
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.contrib.auth.password_validation import validate_password
from django.core.validators import RegexValidator
from django.db.models import Q

from apps.core.forms import StyledMixin
from apps.institution.models import Department

from .models import StudentProfile, User

PASSWORD_HELP = "At least 10 characters. Avoid common passwords and your own name."  # noqa: S105
YEARS = [(n, f"Year {n}") for n in range(1, StudentProfile.MAX_YEAR + 1)]


def password_input(autocomplete):
    return forms.PasswordInput(attrs={"autocomplete": autocomplete})


def clean_mobile(value):
    number = value.replace(" ", "").replace("-", "")
    digits = number.removeprefix("+")
    if not (digits.isascii() and digits.isdigit() and 10 <= len(digits) <= 13):
        raise forms.ValidationError("Enter a mobile number with 10 to 13 digits.")
    return number


class LoginForm(StyledMixin, forms.Form):
    email = forms.EmailField(
        max_length=254, widget=forms.EmailInput(attrs={"autocomplete": "username"})
    )
    password = forms.CharField(
        strip=False, max_length=1000, widget=password_input("current-password")
    )


class MobileForm(StyledMixin, forms.Form):
    mobile = forms.CharField(
        max_length=20, widget=forms.TextInput(attrs={"autocomplete": "tel", "inputmode": "tel"})
    )

    def clean_mobile(self):
        return clean_mobile(self.cleaned_data["mobile"])


class StudentDetailsForm(StyledMixin, forms.Form):
    full_name = forms.CharField(
        max_length=150, widget=forms.TextInput(attrs={"autocomplete": "name"})
    )
    email = forms.EmailField(
        max_length=254, widget=forms.EmailInput(attrs={"autocomplete": "email"})
    )
    mobile = forms.CharField(
        max_length=20, widget=forms.TextInput(attrs={"autocomplete": "tel", "inputmode": "tel"})
    )
    roll_number = forms.CharField(
        max_length=30,
        validators=[
            RegexValidator(
                r"\A[A-Za-z0-9][A-Za-z0-9/-]{2,29}\Z",
                "Use 3 to 30 letters, numbers, hyphens or slashes.",
            )
        ],
    )
    department = forms.ModelChoiceField(
        Department.objects.filter(is_active=True), empty_label="Choose a department"
    )
    course = forms.CharField(max_length=100, help_text="For example, B.Tech")
    branch = forms.CharField(max_length=100)
    year = forms.TypedChoiceField(choices=[("", "Choose a year"), *YEARS], coerce=int)
    section = forms.CharField(max_length=10)

    def __init__(self, *args, current_department=None, **kwargs):
        super().__init__(*args, **kwargs)
        if current_department:
            # Other details must stay editable after the student's department is deactivated.
            self.fields["department"].queryset = Department.objects.filter(
                Q(is_active=True) | Q(pk=current_department)
            )

    def clean_email(self):
        return User.objects.normalize_email(self.cleaned_data["email"])

    def clean_roll_number(self):
        return self.cleaned_data["roll_number"].upper()

    def clean_section(self):
        return self.cleaned_data["section"].upper()

    def clean_mobile(self):
        return clean_mobile(self.cleaned_data["mobile"])


class RegistrationForm(StudentDetailsForm):
    password = forms.CharField(
        strip=False, max_length=1000, help_text=PASSWORD_HELP, widget=password_input("new-password")
    )
    password_confirm = forms.CharField(
        label="Confirm password", strip=False, widget=password_input("new-password")
    )

    def clean(self):
        data = super().clean()
        password = data.get("password")
        if password:
            user = User(email=data.get("email", ""), full_name=data.get("full_name", ""))
            if "password_confirm" in data and data["password_confirm"] != password:
                self.add_error("password_confirm", "The two passwords do not match.")
            try:
                validate_password(password, user)
            except forms.ValidationError as exc:
                self.add_error("password", exc)
        return data


class ResetRequestForm(StyledMixin, forms.Form):
    email = forms.EmailField(
        max_length=254, widget=forms.EmailInput(attrs={"autocomplete": "email"})
    )


class PasswordHelpMixin(StyledMixin):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["new_password1"].help_text = PASSWORD_HELP
        self.fields["new_password2"].help_text = ""


class NewPasswordForm(PasswordHelpMixin, SetPasswordForm):
    pass


class ChangePasswordForm(PasswordHelpMixin, PasswordChangeForm):
    pass


class VerifyEmailForm(StyledMixin, forms.Form):
    password = forms.CharField(
        strip=False,
        max_length=1000,
        help_text="The password you chose when you registered.",
        widget=password_input("current-password"),
    )


class StaffForm(StyledMixin, forms.Form):
    full_name = forms.CharField(max_length=150)
    email = forms.EmailField(max_length=254)
    department = forms.ModelChoiceField(
        Department.objects.filter(is_active=True), empty_label="Choose a department"
    )
    employee_code = forms.CharField(max_length=30)
    designation = forms.CharField(max_length=100)

    def __init__(self, *args, current_department=None, **kwargs):
        super().__init__(*args, **kwargs)
        if current_department:
            self.fields["department"].queryset = Department.objects.filter(
                Q(is_active=True) | Q(pk=current_department)
            )

    def clean_email(self):
        return User.objects.normalize_email(self.cleaned_data["email"])

    def clean_employee_code(self):
        return self.cleaned_data["employee_code"].upper()


class StaffFilterForm(StyledMixin, forms.Form):
    search = forms.CharField(required=False, max_length=100, label="Name, email or code")
    department = forms.ModelChoiceField(
        Department.objects.all(), required=False, empty_label="Any department"
    )
    active = forms.ChoiceField(
        required=False,
        label="Account",
        choices=[("", "Any"), ("yes", "Active"), ("no", "Deactivated")],
    )


class ReasonForm(StyledMixin, forms.Form):
    reason = forms.CharField(max_length=500, help_text="The student receives this by email.")


class StudentFilterForm(StyledMixin, forms.Form):
    search = forms.CharField(required=False, max_length=100, label="Name, email or roll no.")
    status = forms.ChoiceField(
        required=False, choices=[("", "Any status"), *User.RegistrationStatus.choices]
    )
    department = forms.ModelChoiceField(
        Department.objects.all(), required=False, empty_label="Any department"
    )
    year = forms.TypedChoiceField(
        required=False, choices=[("", "Any year"), *YEARS], coerce=int, empty_value=None
    )
    course = forms.CharField(required=False, max_length=100)
    branch = forms.CharField(required=False, max_length=100)
    roster = forms.ChoiceField(
        required=False, choices=[("", "Any"), ("match", "Roster match"), ("none", "No match")]
    )
    active = forms.ChoiceField(
        required=False,
        label="Account",
        choices=[("", "Any"), ("yes", "Active"), ("no", "Deactivated")],
    )
    verified = forms.ChoiceField(
        required=False,
        label="Email",
        choices=[("", "Any"), ("yes", "Verified"), ("no", "Not verified")],
    )
    ordering = forms.ChoiceField(
        required=False,
        label="Sort by",
        choices=[
            ("newest", "Newest first"),
            ("oldest", "Oldest first"),
            ("name", "Name"),
            ("roll_number", "Roll number"),
        ],
    )


class BulkForm(StyledMixin, forms.Form):
    MAX_ROWS = 500

    action = forms.ChoiceField(
        choices=[
            ("approve", "Approve"),
            ("reject", "Reject"),
            ("update", "Change year or section"),
        ]
    )
    reason = forms.CharField(required=False, max_length=500, label="Reason (for reject)")
    year = forms.TypedChoiceField(
        required=False,
        label="New year",
        choices=[("", "Keep year"), *YEARS],
        coerce=int,
        empty_value=None,
    )
    section = forms.CharField(required=False, max_length=10, label="New section")

    def __init__(self, data=None, *, ids=(), **kwargs):
        super().__init__(data, **kwargs)
        self.raw_ids = ids

    def clean_section(self):
        return self.cleaned_data["section"].upper()

    def clean(self):
        data = super().clean()
        try:
            data["ids"] = [int(value) for value in self.raw_ids]
        except (TypeError, ValueError):
            raise forms.ValidationError("The selected students are not valid.") from None
        if not data["ids"]:
            raise forms.ValidationError("Select at least one student.")
        if len(data["ids"]) > self.MAX_ROWS:
            raise forms.ValidationError(f"Select at most {self.MAX_ROWS} students.")
        if data.get("action") == "reject" and not data.get("reason"):
            self.add_error("reason", "Give a reason for rejecting.")
        if data.get("action") == "update" and not (data.get("year") or data.get("section")):
            raise forms.ValidationError("Choose a new year or section.")
        return data


class RosterForm(StyledMixin, forms.Form):
    MAX_BYTES = 5 * 1024 * 1024

    file = forms.FileField(
        label="CSV file", help_text="Columns: roll_number and email. Up to 5 MB."
    )

    def clean_file(self):
        uploaded = self.cleaned_data["file"]
        if uploaded.size > self.MAX_BYTES:
            raise forms.ValidationError("The file is larger than 5 MB.")
        return uploaded
