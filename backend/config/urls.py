"""Root URL map.
What it does: mounts Django admin at /admin/ and every app's API
routes under /api/v1/ (see each app's urls.py).
"""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("accounts.urls")),
    path("api/v1/", include("profiles.urls")),
    path("api/v1/", include("roadmaps.urls")),
    path("api/v1/", include("tasks.urls")),
    path("api/v1/", include("reports.urls")),
    path("api/v1/", include("chat.urls")),
    path("api/v1/", include("llm_providers.urls")),
    path("api/v1/", include("admin_dashboard.urls")),
]
