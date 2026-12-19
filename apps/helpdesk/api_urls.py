from django.urls import path

from . import api

urlpatterns = [
    path("queries", api.Queries.as_view()),
    path("queries/<int:pk>", api.QueryDetail.as_view()),
    path("queries/<int:pk>/messages", api.Messages.as_view()),
    path("queries/<int:pk>/history", api.History.as_view()),
    path("queries/<int:pk>/classification", api.Classification.as_view()),
    path("queries/<int:pk>/feedback", api.Feedback.as_view()),
    path("attachments/<int:pk>", api.Attachment.as_view()),
]
for name in ("assign", "forward", "start", "request-information", "resolve", "close", "reopen"):
    urlpatterns.append(path(f"queries/<int:pk>/{name}", api.Action.as_view(action=name)))
