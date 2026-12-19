from django.urls import path

from . import views

urlpatterns = [
    path("queries/<int:pk>/drafts", views.draft_new, name="draft-new"),
    path("queries/<int:pk>/drafts/<int:draft_id>/send", views.draft_send, name="draft-send"),
    path(
        "queries/<int:pk>/drafts/<int:draft_id>/discard", views.draft_discard, name="draft-discard"
    ),
    path("queries/<int:pk>/analysis/retry", views.analysis_retry, name="analysis-retry"),
    path("documents/search", views.document_search, name="document-search"),
    path("documents/search/<int:pk>", views.document_search, name="document-search-result"),
]
