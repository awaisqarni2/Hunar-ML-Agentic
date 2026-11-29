"""Django admin for Roadmap + Milestone.
What it does: lists roadmaps/milestones searchable by title/username.
"""
from django.contrib import admin

from .models import Milestone, PendingRoadmapRequest, Roadmap, StandardRoadmap


@admin.register(Roadmap)
class RoadmapAdmin(admin.ModelAdmin):
    """Admin page for roadmaps."""

    list_display = ("title", "user", "version", "status", "total_days", "created_at")
    search_fields = ("title", "user__username")
    list_filter = ("status", "version")


@admin.register(Milestone)
class MilestoneAdmin(admin.ModelAdmin):
    """Admin page for milestones."""

    list_display = ("title", "roadmap", "order", "start_date", "end_date")
    search_fields = ("title", "roadmap__title")
    list_filter = ("roadmap",)


@admin.register(StandardRoadmap)
class StandardRoadmapAdmin(admin.ModelAdmin):
    """Admin page for stored standard roadmaps (templates)."""

    list_display = ("key", "title", "source", "is_active", "updated_at")
    search_fields = ("key", "title")
    list_filter = ("source", "is_active")


@admin.register(PendingRoadmapRequest)
class PendingRoadmapRequestAdmin(admin.ModelAdmin):
    """Admin page for unanswered replace-confirmation questions."""

    list_display = ("user", "goal", "duration_days", "created_at")
    search_fields = ("user__username", "goal")
