from django.urls import path

from . import views
from .records import KINDS

urlpatterns = [
    path("faqs", views.faqs, name="faq-page"),
    path("manage/settings", views.settings_page, name="settings"),
]
for slug in KINDS:
    base, options = f"manage/{slug}", {"slug": slug}
    urlpatterns += [
        path(base, views.record_list, options, name=slug),
        path(f"{base}/new", views.record_edit, options, name=f"{slug}-new"),
        path(f"{base}/<int:pk>", views.record_edit, options, name=f"{slug}-edit"),
        path(f"{base}/<int:pk>/active", views.record_active, options, name=f"{slug}-active"),
    ]
