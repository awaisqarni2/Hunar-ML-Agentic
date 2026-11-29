"""Permissions for data endpoints (CONTRACT §3).
What it does: IsUnlocked checks the JWT access token's `unlocked` claim.
Receives: the request (its .auth is the decoded SimpleJWT token).
Returns: True only when the token says unlocked=true.
"""
from rest_framework.permissions import BasePermission


class IsUnlocked(BasePermission):
    """Allow only requests whose access token carries unlocked=true.

    Login issues an unlocked token; a token obtained from a refresh is
    locked until the user passes the PIN screen. Auth/PIN/health
    endpoints do NOT use this permission.
    """

    # The message must say "lock" plainly: the frontend tells a
    # PIN-locked session (403, this message) apart from "not an
    # admin" (403, "Admin only." / "You do not have permission...").
    # An expired access token is a 401 from SimpleJWT, before this
    # permission ever runs — so 401 = expired, 403 + "lock" = locked.
    message = "PIN locked — unlock with your PIN to continue."

    def has_permission(self, request, view):
        """Return True when request.auth has payload unlocked=True."""
        auth = getattr(request, "auth", None)
        if auth is None:
            return False
        # SimpleJWT tokens expose .payload; test doubles may be plain dicts.
        payload = getattr(auth, "payload", None)
        if isinstance(payload, dict):
            return payload.get("unlocked") is True
        if isinstance(auth, dict):
            return auth.get("unlocked") is True
        return False
