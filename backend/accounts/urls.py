"""URL routes for accounts (CONTRACT §3).
What it does: maps /health/, /auth/* and /pin/* to their views.
"""
from django.urls import path

from .views import (
    HealthView,
    LoginView,
    PinChangeView,
    PinResetView,
    PinSetView,
    PinVerifyView,
    RefreshView,
    RegisterView,
)

urlpatterns = [
    path("health/", HealthView.as_view(), name="health"),
    path("auth/register/", RegisterView.as_view(), name="register"),
    path("auth/login/", LoginView.as_view(), name="login"),
    path("auth/refresh/", RefreshView.as_view(), name="token_refresh"),
    path("auth/set-pin/", PinSetView.as_view(), name="pin_set"),
    path("pin/verify/", PinVerifyView.as_view(), name="pin_verify"),
    path("pin/change/", PinChangeView.as_view(), name="pin_change"),
    path("pin/reset/", PinResetView.as_view(), name="pin_reset"),
]
