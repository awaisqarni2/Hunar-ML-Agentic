"""URL routes for profiles + settings (CONTRACT §3)."""
from django.urls import path

from .views import CvUploadView, PlanSettingsView, ProfileView

urlpatterns = [
    path("profile/", ProfileView.as_view(), name="profile"),
    path("profile/cv/", CvUploadView.as_view(), name="profile_cv"),
    path("settings/", PlanSettingsView.as_view(), name="settings"),
]
