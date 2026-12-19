from django.urls import path

from . import api

urlpatterns = [
    path("documents", api.Documents.as_view()),
    path("documents/<int:pk>", api.DocumentDetail.as_view()),
    path("documents/<int:pk>/download", api.Download.as_view()),
    path("documents/<int:pk>/access-policies", api.AccessPolicies.as_view()),
    path("documents/<int:pk>/versions", api.Versions.as_view()),
    path("documents/<int:pk>/index", api.Index.as_view()),
]
for name in ("confirm", "discard", "reprocess"):
    urlpatterns.append(
        path(
            f"documents/<int:pk>/versions/<int:version_no>/{name}",
            api.VersionAction.as_view(action=name),
        )
    )
