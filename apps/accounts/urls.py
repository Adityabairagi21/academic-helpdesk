from django.urls import path

from . import views

urlpatterns = [
    path("login", views.sign_in, name="login"),
    path("logout", views.sign_out, name="logout"),
    path("register", views.register, name="register"),
    path("register/done", views.register_done, name="register-done"),
    path("register/verify", views.verify_request, name="verify-request"),
    path("register/verify/<str:token>", views.verify_email, name="verify-email"),
    path("profile", views.profile, name="profile"),
    path("password/change", views.change_password, name="password-change"),
    path("password/reset", views.reset_request, name="password-reset"),
    path(
        "password/reset/<uidb64>/<token>",
        views.ResetConfirm.as_view(),
        name="password-reset-confirm",
    ),
    path("manage/students", views.students, name="students"),
    path("manage/students/bulk", views.students_bulk, name="students-bulk"),
    path("manage/students/roster", views.roster, name="roster"),
    path("manage/students/<int:pk>", views.student_detail, name="student-detail"),
    path("manage/students/<int:pk>/<str:action>", views.student_action, name="student-action"),
    path("manage/staff", views.staff_list, name="staff"),
    path("manage/staff/new", views.staff_edit, name="staff-new"),
    path("manage/staff/<int:pk>", views.staff_edit, name="staff-edit"),
    path("manage/staff/<int:pk>/active", views.staff_active, name="staff-active"),
    path("manage/audit-log", views.audit_log, name="audit-log"),
]
