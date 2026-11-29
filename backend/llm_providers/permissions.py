"""Admin-only permission for the LLM Provider Manager API.

What it does: IsAdminRole allows only users whose role is Admin
(or superusers). Everyone else gets 403 — including logged-in,
PIN-unlocked normal users.
"""
from rest_framework.permissions import BasePermission


class IsAdminRole(BasePermission):
    """Allow only Admin-role users (or superusers)."""

    message = "Admin only."

    def has_permission(self, request, view):
        """Return True when the user is an admin."""
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return False
        return user.is_superuser or getattr(user, "role", "") == "Admin"
