from django.urls import path

from . import views

urlpatterns = [
    path("queries", views.query_list, name="queries"),
    path("queries/new", views.query_new, name="query-new"),
    path("queries/<int:pk>", views.query_detail, name="query-detail"),
    path("queries/<int:pk>/<slug:action>", views.query_action, name="query-action"),
    path("attachments/<int:pk>", views.attachment, name="attachment"),
]
