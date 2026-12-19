from django.urls import path

from . import api

urlpatterns = [
    path("reports/<slug:name>", api.Report.as_view()),
    path("reports/<slug:name>/export", api.Export.as_view()),
    path("system/health", api.Health.as_view()),
    path("llm-configurations", api.Configurations.as_view()),
]
