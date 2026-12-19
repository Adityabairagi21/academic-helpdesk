from django.urls import path

from . import views

urlpatterns = [
    path("documents", views.document_list, name="documents"),
    path("documents/<int:pk>/download", views.document_download, name="document-download"),
    path("manage/documents", views.manage_list, name="manage-documents"),
    path("manage/documents/new", views.document_new, name="document-new"),
    path("manage/documents/<int:pk>", views.manage_document, name="manage-document"),
    path("manage/documents/<int:pk>/active", views.document_active, name="document-active"),
    path("manage/documents/<int:pk>/remove", views.document_remove, name="document-remove"),
    path(
        "manage/documents/<int:pk>/versions/<int:version_no>/<slug:action>",
        views.version_action,
        name="document-version-action",
    ),
]
