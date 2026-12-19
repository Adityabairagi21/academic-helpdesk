from django.urls import path

from . import views

urlpatterns = [
    path("notifications", views.notification_list, name="notifications"),
    path("notifications/read-all", views.notification_read_all, name="notifications-read"),
    path("notifications/<int:pk>", views.notification_open, name="notification-open"),
    path("announcements", views.announcements, name="announcements"),
    path("manage/announcements", views.manage_announcements, name="manage-announcements"),
    path("manage/announcements/new", views.announcement_edit, name="announcement-new"),
    path("manage/announcements/<int:pk>", views.announcement_edit, name="announcement-edit"),
    path(
        "manage/announcements/<int:pk>/active",
        views.announcement_active,
        name="announcement-active",
    ),
]
