"""Django admin for Message + AgentLog.
What it does: lists messages/logs but NEVER shows full chat text in
list views (only the first words), and hides nothing else sensitive.
"""
from django.contrib import admin

from .models import AgentLog, ChatSession, Message


@admin.register(ChatSession)
class ChatSessionAdmin(admin.ModelAdmin):
    """Admin page for chat sessions (titles only, no chat text)."""

    list_display = ("user", "title", "is_pinned", "created_at",
                    "updated_at")
    search_fields = ("user__username", "title")
    list_filter = ("is_pinned",)


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    """Admin page for chat messages (text kept out of list_display)."""

    list_display = ("user", "role", "language", "created_at")
    search_fields = ("user__username",)
    list_filter = ("role", "language")


@admin.register(AgentLog)
class AgentLogAdmin(admin.ModelAdmin):
    """Admin page for agent logs."""

    list_display = ("user", "agent", "event_type", "created_at")
    search_fields = ("agent", "event_type", "user__username")
    list_filter = ("agent", "event_type")
