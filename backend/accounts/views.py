"""Auth + PIN views (CONTRACT §3).
What it does: register, login (unlocked token), refresh, PIN verify /
change / reset, and a health check. PIN lockout: 5 wrong tries = 5 min.
Receives: JSON bodies described in CONTRACT §3.
Returns: JSON with tokens / messages / lockout errors.
"""
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .serializers import (
    MyTokenObtainPairSerializer,
    PinChangeSerializer,
    PinResetSerializer,
    PinSetSerializer,
    PinVerifySerializer,
    RegisterSerializer,
)
from .tokens import tokens_for_user


def _pin_locked_response(user):
    """Return a 423 response telling the client how long the lock lasts."""
    seconds = int((user.pin_locked_until - timezone.now()).total_seconds())
    return Response(
        {"detail": f"PIN locked. Try again in {max(seconds, 1)} seconds.",
         "locked_for_seconds": max(seconds, 1)},
        status=423,
    )


def _record_failed_pin(user):
    """Count one failed PIN try; lock for 5 min when the limit is hit."""
    user.pin_failed_attempts += 1
    if user.pin_failed_attempts >= settings.PIN_MAX_ATTEMPTS:
        from datetime import timedelta

        user.pin_locked_until = timezone.now() + timedelta(
            minutes=settings.PIN_LOCK_MINUTES
        )
        user.pin_failed_attempts = 0
    user.save(update_fields=["pin_failed_attempts", "pin_locked_until"])


def _clear_pin_failures(user):
    """Reset the failure counter and any lock after a correct PIN."""
    user.pin_failed_attempts = 0
    user.pin_locked_until = None
    user.save(update_fields=["pin_failed_attempts", "pin_locked_until"])


class HealthView(APIView):
    """GET /health/ — returns {"status": "ok"}; no auth needed."""

    permission_classes = [AllowAny]

    def get(self, request):
        """Return a tiny ok payload so uptime checks can find the API."""
        return Response({"status": "ok"})


class RegisterView(APIView):
    """POST /auth/register/ — creates User+Profile+PlanSettings.

    Returns 201 with the new username on success, 400 with field errors.
    """

    permission_classes = [AllowAny]

    def post(self, request):
        """Validate the payload, create the account, return 201."""
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(
            {"username": user.username, "email": user.email},
            status=status.HTTP_201_CREATED,
        )


class LoginView(TokenObtainPairView):
    """POST /auth/login/ — returns {refresh, access} with unlocked=true.

    Uses MyTokenObtainPairSerializer, which stamps the unlocked claim
    onto the access token (see accounts/serializers.py).
    """

    serializer_class = MyTokenObtainPairSerializer


class RefreshView(TokenRefreshView):
    """POST /auth/refresh/ — swaps a refresh token for a new access token.

    NOTE: SimpleJWT's refresh issues a plain access token (no unlocked
    claim), so the frontend must show the PIN screen after a refresh
    until POST /pin/verify/ succeeds. That is the design in CONTRACT §5.
    """


class PinSetView(APIView):
    """POST /auth/set-pin/ — set the user's 6-digit PIN (PIN-setup screen).

    Authenticated only. Accepts {"pin": "123456"} — exactly 6 digits —
    stores it hashed with make_password, the same way the register
    and PIN-change flows store a PIN, clears any lockout, and
    returns 200. The frontend PIN-setup screen calls exactly this
    path and payload; do not change either.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        """Validate the 6-digit PIN, store it hashed, return ok."""
        serializer = PinSetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = request.user
        user.pin_hash = make_password(serializer.validated_data["pin"])
        user.save(update_fields=["pin_hash"])
        _clear_pin_failures(user)
        return Response({"detail": "PIN set."})


class PinVerifyView(APIView):
    """POST /pin/verify/ — checks the PIN, returns an unlocked token pair.

    Wrong PIN: 400 (and counts toward the 5-try lockout). Locked: 423.
    Correct PIN: 200 with {refresh, access(unlocked=true)}.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        """Check the PIN against the stored hash and mint unlocked tokens."""
        serializer = PinVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = request.user
        if user.pin_locked_until and user.pin_locked_until > timezone.now():
            return _pin_locked_response(user)
        if not check_password(serializer.validated_data["pin"], user.pin_hash):
            _record_failed_pin(user)
            return Response(
                {"detail": "Wrong PIN.", "attempts_left": settings.PIN_MAX_ATTEMPTS - user.pin_failed_attempts},
                status=status.HTTP_400_BAD_REQUEST,
            )
        _clear_pin_failures(user)
        refresh, access = tokens_for_user(user, unlocked=True)
        return Response({"refresh": refresh, "access": access})


class PinChangeView(APIView):
    """POST /pin/change/ — change the PIN when the old PIN is known."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        """Verify old PIN, store the new PIN hashed, return ok."""
        serializer = PinChangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = request.user
        if not check_password(serializer.validated_data["old_pin"], user.pin_hash):
            return Response({"detail": "Old PIN is wrong."},
                            status=status.HTTP_400_BAD_REQUEST)
        user.pin_hash = make_password(serializer.validated_data["new_pin"])
        user.save(update_fields=["pin_hash"])
        return Response({"detail": "PIN changed."})


class PinResetView(APIView):
    """POST /pin/reset/ — reset a forgotten PIN using the account password."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        """Verify password, store the new PIN hashed, clear any lock."""
        serializer = PinResetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = request.user
        if not user.check_password(serializer.validated_data["password"]):
            return Response({"detail": "Password is wrong."},
                            status=status.HTTP_400_BAD_REQUEST)
        user.pin_hash = make_password(serializer.validated_data["new_pin"])
        user.save(update_fields=["pin_hash"])
        _clear_pin_failures(user)
        return Response({"detail": "PIN reset."})
