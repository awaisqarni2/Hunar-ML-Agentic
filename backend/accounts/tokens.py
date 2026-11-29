"""Helpers that mint JWTs with the `unlocked` claim.
What it does: builds a refresh token for a user and stamps its access
token with unlocked=True (login / PIN verify) or False (refresh flow).
Receives: a User and the unlocked flag. Returns: (refresh_str, access_str).
"""
from rest_framework_simplejwt.tokens import RefreshToken


def tokens_for_user(user, unlocked=True):
    """Mint a refresh+access pair for `user` with the unlocked claim set.

    The access token is what data endpoints check (IsUnlocked); the
    refresh token never carries the claim because it is only used to
    mint a new (locked) access token.
    """
    refresh = RefreshToken.for_user(user)
    access = refresh.access_token
    access["unlocked"] = bool(unlocked)
    return str(refresh), str(access)
