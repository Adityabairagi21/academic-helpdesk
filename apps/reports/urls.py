from django.urls import path

from . import views

urlpatterns = [
    path("reports/<slug:name>", views.report, name="report"),
    path("reports/<slug:name>/export.<slug:extension>", views.report_export, name="report-export"),
    path("manage/system", views.system, name="system"),
]
