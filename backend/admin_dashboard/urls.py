"""URL routes for the custom Admin Dashboard (all /admin/*, SRS §3.2.9/10).

The LLM Providers tab keeps its own routes (llm_providers/urls.py);
these are the Users, Analytics, Logs, Settings and Roadmaps pages.
The Roadmaps routes use IsAdminRole (superuser or role "Admin"),
the same gate as the LLM Providers tab — unlike Users/Analytics/
Logs/Settings here, which use IsAdminUser (staff).
"""
from django.urls import path

from roadmaps.tier_views import (
    AdminCoreRoadmapDetailView,
    AdminCoreRoadmapListCreateView,
    AdminCoreRoadmapRefreshView,
    AdminCoreRoadmapStaleView,
    AdminPersonalizedRoadmapDetailView,
    AdminPersonalizedRoadmapListView,
)
from .roadmaps_admin import (
    AdminRoadmapBuildView,
    AdminRoadmapDetailView,
    AdminRoadmapListView,
    AdminRoadmapUploadView,
    AdminUserRoadmapDetailView,
)
from .views import (
    AdminAnalyticsView,
    AdminLogsView,
    AdminSettingsView,
    AdminTavilyTestView,
    AdminUserDetailView,
    AdminUsersView,
)

urlpatterns = [
    path("admin/users/", AdminUsersView.as_view(), name="admin_users"),
    path("admin/users/<int:user_id>/", AdminUserDetailView.as_view(),
         name="admin_user_detail"),
    path("admin/analytics/", AdminAnalyticsView.as_view(),
         name="admin_analytics"),
    path("admin/logs/", AdminLogsView.as_view(), name="admin_logs"),
    path("admin/settings/", AdminSettingsView.as_view(),
         name="admin_settings"),
    path("admin/settings/tavily/test/", AdminTavilyTestView.as_view(),
         name="admin_tavily_test"),
    path("admin/roadmaps/", AdminRoadmapListView.as_view(),
         name="admin_roadmaps"),
    # Upload BEFORE the <key> route: "upload" must not match as a key.
    path("admin/roadmaps/upload/", AdminRoadmapUploadView.as_view(),
         name="admin_roadmap_upload"),
    # Build BEFORE the <key> route too: "build" must not match as a key.
    path("admin/roadmaps/build/", AdminRoadmapBuildView.as_view(),
         name="admin_roadmap_build"),
    # Tier 1 Canonical Core Roadmaps (30-day TTL freshness + One-Click Refresh + Delete).
    path("admin/roadmaps/stale/", AdminCoreRoadmapStaleView.as_view(),
         name="admin_roadmaps_stale"),
    path("admin/roadmaps/core/", AdminCoreRoadmapListCreateView.as_view(),
         name="admin_roadmaps_core"),
    path("admin/roadmaps/core/<slug:role_slug>/refresh/",
         AdminCoreRoadmapRefreshView.as_view(),
         name="admin_roadmaps_core_refresh"),
    path("admin/roadmaps/core/<slug:role_slug>/",
         AdminCoreRoadmapDetailView.as_view(),
         name="admin_roadmaps_core_detail"),
    # Tier 2 User Personalized Roadmaps (list + delete).
    path("admin/roadmaps/personalized/",
         AdminPersonalizedRoadmapListView.as_view(),
         name="admin_roadmaps_personalized"),
    path("admin/roadmaps/personalized/<uuid:roadmap_id>/",
         AdminPersonalizedRoadmapDetailView.as_view(),
         name="admin_roadmaps_personalized_detail"),
    # One user's roadmap: JSON edit (new version) + delete.
    # Before the <key> route, so "users" is never read as a key.
    path("admin/roadmaps/users/<int:roadmap_id>/",
         AdminUserRoadmapDetailView.as_view(),
         name="admin_user_roadmap_detail"),
    path("admin/roadmaps/<slug:key>/", AdminRoadmapDetailView.as_view(),
         name="admin_roadmap_detail"),
]
