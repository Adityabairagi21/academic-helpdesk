from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.views import PasswordResetConfirmView
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.audit.models import AuditLog
from apps.audit.selectors import list_audit_logs
from apps.core.exceptions import ConflictError, ThrottledError
from apps.core.pages import PAGE_SIZE, filter_query
from apps.core.permissions import role_required

from . import forms, selectors, services
from .api import staff_initial, student_initial
from .models import StudentProfile, User
from .services import NO_EMAIL

ANY_ROLE = ("student", "staff", "admin")


def _next_url(request):
    """Only follow addresses inside this site, so sign-in cannot redirect elsewhere."""
    target = request.POST.get("next") or request.GET.get("next") or ""
    allowed = url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    return target if allowed else reverse("home")


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def sign_in(request):
    if request.user.is_authenticated:
        return redirect(_next_url(request))
    form = forms.LoginForm(request.POST or None)
    status = 200
    if request.method == "POST" and form.is_valid():
        try:
            services.sign_in(request, **form.cleaned_data)
            return redirect(_next_url(request))
        except services.InvalidCredentials as exc:
            form.add_error(None, str(exc))
        except ThrottledError as exc:
            form.add_error(None, str(exc))
            status = 429
    context = {"form": form, "next": _next_url(request)}
    return render(request, "accounts/login.html", context, status=status)


@require_POST
def sign_out(request):
    logout(request)
    return redirect("login")


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def register(request):
    if request.user.is_authenticated:
        return redirect("home")
    form = forms.RegistrationForm(request.POST or None)
    status = 200
    if request.method == "POST" and form.is_valid():
        data = {k: v for k, v in form.cleaned_data.items() if k != "password_confirm"}
        try:
            services.register_student(**data)
            return redirect("register-done")
        except ConflictError as exc:
            form.add_error(None, str(exc))
        except ThrottledError as exc:
            form.add_error(None, str(exc))
            status = 429
    return render(request, "accounts/register.html", {"form": form}, status=status)


@require_GET
def register_done(request):
    return render(request, "accounts/register_done.html")


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def verify_email(request, token):
    user = services.user_for_verification(token)
    if user is None:
        return render(request, "accounts/verify_invalid.html", status=400)
    form = forms.VerifyEmailForm(request.POST or None)
    status = 200
    if request.method == "POST" and form.is_valid():
        try:
            services.verify_email(user, form.cleaned_data["password"])
            return render(request, "accounts/verify_done.html")
        except services.InvalidCredentials:
            form.add_error("password", "This is not the password you registered with.")
        except ThrottledError as exc:
            form.add_error(None, str(exc))
            status = 429
    return render(request, "accounts/verify.html", {"form": form, "owner": user}, status=status)


@require_http_methods(["GET", "POST"])
def verify_request(request):
    form = forms.ResetRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if services.request_verification(form.cleaned_data["email"]):
            return render(request, "accounts/verify_sent.html")
        form.add_error(None, NO_EMAIL)
        return render(request, "accounts/verify_request.html", {"form": form}, status=503)
    return render(request, "accounts/verify_request.html", {"form": form})


@require_http_methods(["GET", "POST"])
def reset_request(request):
    form = forms.ResetRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if services.request_password_reset(form.cleaned_data["email"]):
            return render(request, "accounts/reset_sent.html")
        form.add_error(None, NO_EMAIL)
        return render(request, "accounts/reset_request.html", {"form": form}, status=503)
    return render(request, "accounts/reset_request.html", {"form": form})


class ResetConfirm(PasswordResetConfirmView):
    form_class = forms.NewPasswordForm
    template_name = "accounts/reset_confirm.html"
    success_url = reverse_lazy("login")

    def form_valid(self, form):
        services.save_password(form, "password.reset")
        self.request.session.pop("_password_reset_token", None)
        messages.success(self.request, "Your password is changed. Sign in with the new one.")
        return redirect(self.success_url)


@never_cache
@sensitive_post_parameters()
@role_required(*ANY_ROLE)
@require_http_methods(["GET", "POST"])
def change_password(request):
    form = forms.ChangePasswordForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        services.save_password(form, "password.changed")
        update_session_auth_hash(request, form.user)
        messages.success(request, "Your password is changed. Other devices are signed out.")
        return redirect("profile")
    return render(request, "accounts/change_password.html", {"form": form})


@never_cache
@role_required(*ANY_ROLE)
@require_http_methods(["GET", "POST"])
def profile(request):
    details = form = None
    if request.user.role == User.Role.STUDENT:
        details = StudentProfile.objects.select_related("department").get(user=request.user)
        form = forms.MobileForm(request.POST or None, initial={"mobile": details.mobile})
        if request.method == "POST" and form.is_valid():
            services.update_own_mobile(request.user, form.cleaned_data["mobile"])
            messages.success(request, "Your mobile number is saved.")
            return redirect("profile")
    staff = getattr(request.user, "staff_profile", None)
    context = {"details": details, "form": form, "staff": staff}
    return render(request, "accounts/profile.html", context)


@never_cache
@role_required("admin")
@require_GET
def students(request):
    return _students_page(request, forms.BulkForm())


def _students_page(request, bulk_form, *, results=(), selected=(), status=200):
    filter_form = forms.StudentFilterForm(request.GET)
    filters = filter_form.cleaned_data if filter_form.is_valid() else {}
    page = Paginator(selectors.list_students(request.user, filters), PAGE_SIZE).get_page(
        request.GET.get("page")
    )
    query = filter_query(request)
    context = {
        "filter_form": filter_form,
        "bulk_form": bulk_form,
        "page": page,
        "query": query,
        "filtered": bool(query),
        "results": results,
        "selected": selected,
    }
    return render(request, "accounts/students.html", context, status=status)


@role_required("admin")
@require_POST
def students_bulk(request):
    ids = request.POST.getlist("ids")
    form = forms.BulkForm(request.POST, ids=ids)
    if not form.is_valid():
        return _students_page(request, form, selected=ids, status=400)
    results = services.bulk_students(request.user, **form.cleaned_data)
    done = sum(result["ok"] for result in results)
    if done:
        messages.success(request, f"{done} of {len(results)} students updated.")
    failed = [result for result in results if not result["ok"]]
    if failed:
        names = dict(
            User.objects.filter(pk__in=[r["id"] for r in failed]).values_list("id", "full_name")
        )
        for result in failed:
            result["name"] = names.get(result["id"], f"Student {result['id']}")
        return _students_page(request, forms.BulkForm(), results=failed)
    return redirect(f"{reverse('students')}?{request.GET.urlencode()}")


@never_cache
@role_required("admin")
@require_http_methods(["GET", "POST"])
def student_detail(request, pk):
    student = get_object_or_404(selectors.students(request.user), pk=pk)
    details = student.student_profile
    form = forms.StudentDetailsForm(
        request.POST or None,
        initial=student_initial(student),
        current_department=details.department_id,
    )
    if request.method == "POST" and form.is_valid():
        try:
            services.update_student(request.user, pk, form.cleaned_data)
            messages.success(request, "Student details are saved.")
            return redirect("student-detail", pk=pk)
        except ConflictError as exc:
            form.add_error(None, str(exc))
    context = {"student": student, "form": form, "reason_form": forms.ReasonForm()}
    return render(request, "accounts/student_detail.html", context)


@role_required("admin")
@require_POST
def student_action(request, pk, action):
    if action == "reject":
        form = forms.ReasonForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Give a reason for rejecting, up to 500 characters.")
            return redirect("student-detail", pk=pk)
    try:
        if action == "approve":
            services.approve_student(request.user, pk)
            done = "Registration approved."
        elif action == "reject":
            services.reject_student(request.user, pk, form.cleaned_data["reason"])
            done = "Registration rejected."
        elif action in ("activate", "deactivate"):
            services.set_student_active(request.user, pk, action == "activate")
            done = f"Account {action}d."
        else:
            raise Http404
        messages.success(request, done)
    except User.DoesNotExist:
        raise Http404 from None
    except ConflictError as exc:
        messages.error(request, str(exc))
    return redirect("student-detail", pk=pk)


@role_required("admin")
@require_http_methods(["GET", "POST"])
def roster(request):
    form = forms.RosterForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            count = services.import_roster(request.user, form.cleaned_data["file"])
            messages.success(request, f"{count:,} roster entries imported.")
            return redirect("students")
        except ValidationError as exc:
            form.add_error("file", exc)
    return render(request, "accounts/roster.html", {"form": form})


@never_cache
@role_required("admin")
@require_GET
def audit_log(request):
    search, action = request.GET.get("search", "")[:100], request.GET.get("action", "")[:60]
    logs = list_audit_logs(request.user, search=search, action=action)
    context = {
        "page": Paginator(logs, PAGE_SIZE).get_page(request.GET.get("page")),
        "search": search,
        "action": action,
        "actions": AuditLog.objects.order_by("action").values_list("action", flat=True).distinct(),
        "query": urlencode({k: v for k, v in (("search", search), ("action", action)) if v}),
        "filtered": bool(search or action),
    }
    return render(request, "accounts/audit_log.html", context)


@never_cache
@role_required("admin")
@require_GET
def staff_list(request):
    form = forms.StaffFilterForm(request.GET)
    found = selectors.list_staff(request.user, form.cleaned_data if form.is_valid() else {})
    query = filter_query(request)
    context = {
        "filter_form": form,
        "page": Paginator(found, PAGE_SIZE).get_page(request.GET.get("page")),
        "query": query,
        "filtered": bool(query),
    }
    return render(request, "accounts/staff.html", context)


@never_cache
@role_required("admin")
@require_http_methods(["GET", "POST"])
def staff_edit(request, pk=None):
    member, options = None, {}
    if pk:
        member = get_object_or_404(selectors.list_staff(request.user), pk=pk)
        options = {
            "initial": staff_initial(member),
            "current_department": member.staff_profile.department_id,
        }
    form = forms.StaffForm(request.POST or None, **options)
    if request.method == "POST" and form.is_valid():
        try:
            if member:
                services.update_staff(request.user, pk, form.cleaned_data)
                messages.success(request, "Staff details are saved.")
            else:
                services.create_staff(request.user, form.cleaned_data)
                messages.success(
                    request, "Staff account created. A link to choose a password is on its way."
                )
            return redirect("staff")
        except ConflictError as exc:
            form.add_error(None, str(exc))
    context = {
        "form": form,
        "heading": member.full_name if member else "Add staff member",
        "back_url": reverse("staff"),
        "back_label": "All staff",
        "record": member,
        "toggle_url": reverse("staff-active", args=[pk]) if member else "",
        "submit_label": "Save details" if member else "Create account",
    }
    return render(request, "institution/record_form.html", context)


@role_required("admin")
@require_POST
def staff_active(request, pk):
    active = request.POST.get("active") == "yes"
    try:
        services.set_staff_active(request.user, pk, active)
        messages.success(request, f"Account {'activated' if active else 'deactivated'}.")
    except User.DoesNotExist:
        raise Http404 from None
    except ConflictError as exc:
        messages.error(request, str(exc))
    return redirect("staff-edit", pk=pk)
