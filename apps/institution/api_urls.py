from django.urls import path

from . import api
from .records import KINDS

urlpatterns = [path("settings", api.Settings.as_view())]
for slug in KINDS:
    urlpatterns += [
        path(slug, api.RecordList.as_view(slug=slug)),
        path(f"{slug}/<int:pk>", api.RecordDetail.as_view(slug=slug)),
    ]
