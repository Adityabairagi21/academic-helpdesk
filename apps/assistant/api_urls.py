from django.urls import path

from . import api

urlpatterns = [
    path("chat/sessions", api.Sessions.as_view()),
    path("chat/sessions/<int:pk>", api.Session.as_view()),
    path("chat/sessions/<int:pk>/messages", api.Messages.as_view()),
    path("chat/messages/<int:pk>", api.Message.as_view()),
    path("chat/messages/<int:pk>/feedback", api.Feedback.as_view()),
    path("chat/messages/<int:pk>/query-draft", api.QueryDraft.as_view()),
    path("rag/messages", api.ReviewMessages.as_view()),
    path("rag/sessions/<int:pk>", api.ReviewSession.as_view()),
]
