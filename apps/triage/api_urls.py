from django.urls import path

from . import api

urlpatterns = [
    path("queries/<int:pk>/similar", api.Similar.as_view()),
    path("queries/<int:pk>/analysis/retry", api.AnalysisRetry.as_view()),
    path("queries/<int:pk>/drafts", api.Drafts.as_view()),
    path("queries/<int:pk>/drafts/<int:draft_id>", api.Draft.as_view()),
    path("queries/<int:pk>/drafts/<int:draft_id>/post", api.PostDraft.as_view()),
    path("documents/search", api.Search.as_view()),
    path("documents/search/<int:pk>", api.SearchResult.as_view()),
]
