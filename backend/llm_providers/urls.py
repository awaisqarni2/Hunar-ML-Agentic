"""URL routes for the LLM Provider Manager admin API (all /admin/llm-*)."""
from django.urls import path

from .views import (
    CatalogView,
    ProviderDetailView,
    ProviderListCreateView,
    ProviderTestView,
    SettingsView,
)

urlpatterns = [
    path("admin/llm-providers/", ProviderListCreateView.as_view(),
         name="llm_providers_list"),
    path("admin/llm-providers/<int:config_id>/", ProviderDetailView.as_view(),
         name="llm_providers_detail"),
    path("admin/llm-providers/<int:config_id>/test/", ProviderTestView.as_view(),
         name="llm_providers_test"),
    path("admin/llm-catalog/", CatalogView.as_view(), name="llm_catalog"),
    path("admin/llm-settings/", SettingsView.as_view(), name="llm_settings"),
]
