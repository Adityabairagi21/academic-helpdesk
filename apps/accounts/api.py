from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.tokens import default_token_generator
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.utils.http import urlsafe_base64_decode
from django.views.decorators.csrf import csrf_protect
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api import body, error, invalid, paginated
from apps.core.permissions import IsAdmin

from . import forms, selectors, services
from .models import User
from .services import NO_EMAIL

BAD_LINK = "This link is not valid or has expired."


def student_data(user, *, admin=False):
    profile = user.student_profile
    data = {
        "id": user.pk,
        "full_name": user.full_name,
        "email": user.email,
        "roll_number": profile.roll_number,
        "department": {"id": profile.department_id, "name": profile.department.name},
        "course": profile.course,
        "branch": profile.branch,
        "year": profile.year,
        "section": profile.section,
        "mobile": profile.mobile,
    }
    if admin:
        data |= {
            "registration_status": user.registration_status,
            "rejection_reason": user.rejection_reason,
            "is_active": user.is_active,
            "roster_match": user.roster_match,
            "email_verified": user.email_verified_at is not None,
            "reviewed_by": user.reviewed_by.email if user.reviewed_by else None,
            "reviewed_at": user.reviewed_at,
            "created_at": user.created_at,
        }
    return data


def staff_data(user):
    profile = user.staff_profile
    return {
        "id": user.pk,
        "full_name": user.full_name,
        "email": user.email,
        "department": {"id": profile.department_id, "name": profile.department.name},
        "employee_code": profile.employee_code,
        "designation": profile.designation,
        "is_active": user.is_active,
    }


def staff_initial(user):
    profile = user.staff_profile
    return {
        "full_name": user.full_name,
        "email": user.email,
        "department": profile.department_id,
        "employee_code": profile.employee_code,
        "designation": profile.designation,
    }


def student_initial(user):
    profile = user.student_profile
    values = {name: getattr(profile, name) for name in services.PROFILE_FIELDS}
    values["department"] = profile.department_id
    return {"full_name": user.full_name, "email": user.email, **values}


def me_data(user):
    if user.role == User.Role.STUDENT:
        return student_data(user) | {"role": user.role}
    if user.role == User.Role.STAFF:
        return staff_data(user) | {"role": user.role}
    return {"id": user.pk, "full_name": user.full_name, "email": user.email, "role": user.role}


@method_decorator(csrf_protect, name="dispatch")
class PublicView(APIView):
    """DRF checks CSRF only for signed-in users; these endpoints need it without a session."""

    permission_classes = [AllowAny]


class Register(PublicView):
    def post(self, request):
        form = forms.RegistrationForm(body(request))
        if not form.is_valid():
            return invalid(form)
        data = form.cleaned_data
        data.pop("password_confirm")
        services.register_student(**data)
        return Response({"registration_status": "pending"}, status=status.HTTP_201_CREATED)


class Login(PublicView):
    def post(self, request):
        form = forms.LoginForm(body(request))
        if not form.is_valid():
            return invalid(form)
        try:
            user = services.sign_in(request._request, **form.cleaned_data)
        except services.InvalidCredentials as exc:
            return error("invalid_credentials", str(exc), status.HTTP_400_BAD_REQUEST)
        return Response(me_data(user))


class Logout(APIView):
    def post(self, request):
        logout(request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ChangePassword(APIView):
    def post(self, request):
        form = forms.ChangePasswordForm(request.user, body(request))
        if not form.is_valid():
            return invalid(form)
        services.save_password(form, "password.changed")
        update_session_auth_hash(request._request, form.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class RequestVerification(PublicView):
    def post(self, request):
        form = forms.ResetRequestForm(body(request))
        if not form.is_valid():
            return invalid(form)
        if not services.request_verification(form.cleaned_data["email"]):
            return error("email_unavailable", NO_EMAIL, status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(status=status.HTTP_202_ACCEPTED)


class VerifyEmail(PublicView):
    def post(self, request):
        data = body(request)
        user = services.user_for_verification(str(data.get("token", "")))
        if user is None:
            return error("invalid_token", BAD_LINK, status.HTTP_400_BAD_REQUEST)
        form = forms.VerifyEmailForm(data)
        if not form.is_valid():
            return invalid(form)
        try:
            services.verify_email(user, form.cleaned_data["password"])
        except services.InvalidCredentials:
            form.add_error("password", "This is not the password you registered with.")
            return invalid(form)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ResetPassword(PublicView):
    def post(self, request):
        form = forms.ResetRequestForm(body(request))
        if not form.is_valid():
            return invalid(form)
        if not services.request_password_reset(form.cleaned_data["email"]):
            return error("email_unavailable", NO_EMAIL, status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(status=status.HTTP_202_ACCEPTED)


class ResetPasswordConfirm(PublicView):
    def post(self, request):
        data = body(request)
        try:
            user = User.objects.get(pk=int(urlsafe_base64_decode(str(data.get("uid", "")))))
        except (ValueError, OverflowError, User.DoesNotExist):
            user = None
        if user is None or not default_token_generator.check_token(user, str(data.get("token"))):
            return error(
                "invalid_token",
                BAD_LINK,
                status.HTTP_400_BAD_REQUEST,
            )
        form = forms.NewPasswordForm(user, data)
        if not form.is_valid():
            return invalid(form)
        services.save_password(form, "password.reset")
        return Response(status=status.HTTP_204_NO_CONTENT)


class Me(APIView):
    def get(self, request):
        return Response(me_data(request.user))

    def patch(self, request):
        data = body(request)
        if request.user.role != User.Role.STUDENT or set(data) - {"mobile"}:
            return error(
                "not_editable",
                "Only a student's mobile number can be changed here.",
                status.HTTP_400_BAD_REQUEST,
            )
        form = forms.MobileForm(data)
        if not form.is_valid():
            return invalid(form)
        services.update_own_mobile(request.user, form.cleaned_data["mobile"])
        return Response(me_data(User.objects.get(pk=request.user.pk)))


class AdminView(APIView):
    permission_classes = [IsAdmin]

    def student(self, pk):
        return get_object_or_404(selectors.students(self.request.user), pk=pk)

    def respond(self, pk):
        return Response(student_data(self.student(pk), admin=True))

    def act(self, service, pk, *args):
        try:
            service(self.request.user, pk, *args)
        except User.DoesNotExist:
            raise Http404 from None
        return self.respond(pk)


class Students(AdminView):
    def get(self, request):
        form = forms.StudentFilterForm(request.query_params)
        if not form.is_valid():
            return invalid(form)
        found = selectors.list_students(request.user, form.cleaned_data)
        return paginated(request, found, lambda user: student_data(user, admin=True))


class Student(AdminView):
    def get(self, request, pk):
        return self.respond(pk)

    def patch(self, request, pk):
        user = self.student(pk)
        form = forms.StudentDetailsForm(
            student_initial(user) | dict(body(request).items()),
            current_department=user.student_profile.department_id,
        )
        if not form.is_valid():
            return invalid(form)
        return self.act(services.update_student, pk, form.cleaned_data)


class Approve(AdminView):
    def post(self, request, pk):
        return self.act(services.approve_student, pk)


class Reject(AdminView):
    def post(self, request, pk):
        form = forms.ReasonForm(body(request))
        if not form.is_valid():
            return invalid(form)
        return self.act(services.reject_student, pk, form.cleaned_data["reason"])


class SetActive(AdminView):
    active = True

    def post(self, request, pk):
        return self.act(services.set_student_active, pk, self.active)


class Bulk(AdminView):
    def post(self, request):
        data = body(request)
        ids = data.get("ids")
        form = forms.BulkForm(data, ids=ids if isinstance(ids, list) else [])
        if not form.is_valid():
            return invalid(form)
        return Response({"results": services.bulk_students(request.user, **form.cleaned_data)})


class StaffList(AdminView):
    def get(self, request):
        form = forms.StaffFilterForm(request.query_params)
        if not form.is_valid():
            return invalid(form)
        return paginated(request, selectors.list_staff(request.user, form.cleaned_data), staff_data)

    def post(self, request):
        form = forms.StaffForm(body(request))
        if not form.is_valid():
            return invalid(form)
        user = services.create_staff(request.user, form.cleaned_data)
        return Response(staff_data(user), status=status.HTTP_201_CREATED)


class StaffView(AdminView):
    def staff(self, pk):
        return get_object_or_404(selectors.list_staff(self.request.user), pk=pk)

    def respond(self, pk):
        return Response(staff_data(self.staff(pk)))


class StaffDetail(StaffView):
    def get(self, request, pk):
        return self.respond(pk)

    def patch(self, request, pk):
        user = self.staff(pk)
        form = forms.StaffForm(
            staff_initial(user) | dict(body(request).items()),
            current_department=user.staff_profile.department_id,
        )
        if not form.is_valid():
            return invalid(form)
        return self.act(services.update_staff, pk, form.cleaned_data)


class SetStaffActive(StaffView):
    active = True

    def post(self, request, pk):
        return self.act(services.set_staff_active, pk, self.active)
