from django.urls import path

from . import views

urlpatterns = [
    path("assistant", views.chat, name="assistant"),
    path("assistant/<int:pk>", views.chat, name="assistant-session"),
    path("assistant/answers/<int:pk>/rating", views.rate, name="answer-rating"),
    path("assistant/answers/<int:pk>/query", views.send_as_query, name="answer-query"),
    path("manage/assistant", views.manage_answers, name="manage-assistant"),
    path("manage/assistant/<int:pk>", views.manage_session, name="manage-session"),
]
