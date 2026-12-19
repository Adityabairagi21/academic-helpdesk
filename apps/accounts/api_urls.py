from django.urls import path

from apps.audit.api import AuditLogs

from . import api

urlpatterns = [
    path("auth/register", api.Register.as_view()),
    path("auth/verify", api.VerifyEmail.as_view()),
    path("auth/verify/request", api.RequestVerification.as_view()),
    path("auth/login", api.Login.as_view()),
    path("auth/logout", api.Logout.as_view()),
    path("auth/password/change", api.ChangePassword.as_view()),
    path("auth/password/reset", api.ResetPassword.as_view()),
    path("auth/password/reset/confirm", api.ResetPasswordConfirm.as_view()),
    path("me", api.Me.as_view()),
    path("students", api.Students.as_view()),
    path("students/bulk", api.Bulk.as_view()),
    path("students/<int:pk>", api.Student.as_view()),
    path("students/<int:pk>/approve", api.Approve.as_view()),
    path("students/<int:pk>/reject", api.Reject.as_view()),
    path("students/<int:pk>/activate", api.SetActive.as_view(active=True)),
    path("students/<int:pk>/deactivate", api.SetActive.as_view(active=False)),
    path("staff", api.StaffList.as_view()),
    path("staff/<int:pk>", api.StaffDetail.as_view()),
    path("staff/<int:pk>/activate", api.SetStaffActive.as_view(active=True)),
    path("staff/<int:pk>/deactivate", api.SetStaffActive.as_view(active=False)),
    path("audit-logs", AuditLogs.as_view()),
]
