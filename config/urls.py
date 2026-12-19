from django.urls import include, path

from apps.core import views

urlpatterns = [
    path("", views.home, name="home"),
    path("health/live", views.health_live, name="health-live"),
    path("health/ready", views.health_ready, name="health-ready"),
    path("", include("apps.accounts.urls")),
    path("", include("apps.institution.urls")),
    # Before the helpdesk, whose last pattern takes any action name.
    path("", include("apps.triage.urls")),
    path("", include("apps.helpdesk.urls")),
    path("", include("apps.notifications.urls")),
    path("", include("apps.knowledge.urls")),
    path("", include("apps.assistant.urls")),
    path("", include("apps.reports.urls")),
    path("api/v1/", include("apps.reports.api_urls")),
    path("api/v1/", include("apps.triage.api_urls")),
    path("api/v1/", include("apps.assistant.api_urls")),
    path("api/v1/", include("apps.knowledge.api_urls")),
    path("api/v1/", include("apps.notifications.api_urls")),
    path("api/v1/", include("apps.helpdesk.api_urls")),
    path("api/v1/", include("apps.accounts.api_urls")),
    path("api/v1/", include("apps.institution.api_urls")),
]
