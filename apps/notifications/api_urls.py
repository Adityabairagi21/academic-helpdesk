from django.urls import path

from . import api

urlpatterns = [
    path("notifications", api.Notifications.as_view()),
    path("notifications/<int:pk>/read", api.ReadNotification.as_view()),
    path("notifications/read-all", api.ReadAll.as_view()),
    path("announcements", api.Announcements.as_view()),
    path("announcements/<int:pk>", api.AnnouncementDetail.as_view()),
]
