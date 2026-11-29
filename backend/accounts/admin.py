"""Django admin for the User model.
What it does: lists users with role/plan, searchable by username/email,
and never shows password or pin_hash in list views.
"""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    """Admin page for users: hide secrets, show role/plan/lockout state."""

    list_display = ("username", "email", "role", "plan", "is_staff",
                    "pin_failed_attempts", "pin_locked_until")
    search_fields = ("username", "email")
    list_filter = ("role", "plan", "is_staff")
    # Keep the hashed PIN out of the edit form's visible fields list too.
    fieldsets = BaseUserAdmin.fieldsets + (
        ("Hunar", {"fields": ("role", "plan", "pin_failed_attempts",
                              "pin_locked_until", "last_active_at")}),
    )
