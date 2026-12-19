from django.urls import include, path

from apps.core import views

urlpatterns = [
    path("", views.home, name="home"),
    path("health/live", views.health_live, name="health-live"),
    path("health/ready", views.health_ready, name="health-ready"),
    path("", include("apps.accounts.urls")),
    path("", include("apps.institution.urls")),
    path("", include("apps.helpdesk.urls")),
    path("", include("apps.notifications.urls")),
    path("", include("apps.knowledge.urls")),
    path("api/v1/", include("apps.knowledge.api_urls")),
    path("api/v1/", include("apps.notifications.api_urls")),
    path("api/v1/", include("apps.helpdesk.api_urls")),
    path("api/v1/", include("apps.accounts.api_urls")),
    path("api/v1/", include("apps.institution.api_urls")),
]
