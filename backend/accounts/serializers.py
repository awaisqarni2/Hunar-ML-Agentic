"""Serializers for auth (CONTRACT §3).
What it does: validates register / login / PIN payloads and adds the
`unlocked` claim to tokens issued at login.
Receives: request JSON. Returns: validated data / token pairs.
"""
from django.contrib.auth.hashers import make_password
from django.utils import timezone
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from profiles.models import PlanSettings, Profile
from .models import User


class MyTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Login serializer: same as SimpleJWT's, plus unlocked=true on access.

    SimpleJWT calls this when POST /auth/login/ runs; the extra claim
    is what IsUnlocked checks on every data endpoint. The claim is
    stamped ONLY on the access token (in validate, below) — never on
    the refresh token — so a token minted by POST /auth/refresh/ comes
    out locked and the frontend must show the PIN screen again.
    """

    def validate(self, attrs):
        """Validate credentials, stamp unlocked on access only, return tokens."""
        from rest_framework_simplejwt.tokens import RefreshToken

        data = super().validate(attrs)
        # Rebuild the access token from the refresh token with the claim.
        access = RefreshToken(data["refresh"]).access_token
        access["unlocked"] = True
        data["access"] = str(access)
        self.user.last_active_at = timezone.now()
        self.user.save(update_fields=["last_active_at"])
        return data


class RegisterSerializer(serializers.Serializer):
    """Validates POST /auth/register/ and creates User+Profile+settings.

    Fields (CONTRACT §3): name, email, username, password, pin, pin2.
    The PIN is stored hashed (never plain text) in User.pin_hash.
    Registration asks for a PIN, never for a goal: a new Profile's
    goal starts empty (""), and the goal is set later in chat or in
    Profile/Settings. Registration creates NO demo content — only
    the User, their Profile (empty goal) and their PlanSettings.
    """

    name = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, min_length=8)
    pin = serializers.CharField(write_only=True, min_length=4, max_length=6)
    pin2 = serializers.CharField(write_only=True, min_length=4, max_length=6)

    def validate(self, attrs):
        """Check the two PINs match and the username/email are free."""
        if attrs["pin"] != attrs["pin2"]:
            raise serializers.ValidationError({"pin2": "PINs do not match."})
        if not attrs["pin"].isdigit():
            raise serializers.ValidationError({"pin": "PIN must be digits only."})
        if User.objects.filter(username=attrs["username"]).exists():
            raise serializers.ValidationError({"username": "Username already taken."})
        if User.objects.filter(email=attrs["email"]).exists():
            raise serializers.ValidationError({"email": "Email already registered."})
        return attrs

    def create(self, validated_data):
        """Create User, Profile and PlanSettings — nothing else.

        No goal is set here (Profile.goal defaults to ""), and no
        roadmap, task, chat or stats row is created: a new user
        starts blank.
        """
        user = User.objects.create_user(
            username=validated_data["username"],
            email=validated_data["email"],
            password=validated_data["password"],
            first_name=validated_data["name"],
            pin_hash=make_password(validated_data["pin"]),
            plan=User.Plan.FREE,
        )
        Profile.objects.create(user=user, full_name=validated_data["name"])
        PlanSettings.objects.create(user=user)
        return user


class PinSetSerializer(serializers.Serializer):
    """Validates POST /auth/set-pin/ — one 6-digit PIN.

    Exactly 6 digits, nothing else: the PIN-setup screen sends
    {"pin": "123456"} and nothing more.
    """

    pin = serializers.CharField(min_length=6, max_length=6)

    def validate_pin(self, value):
        """Accept only 6 digits."""
        if not value.isdigit():
            raise serializers.ValidationError("PIN must be digits only.")
        return value


class PinVerifySerializer(serializers.Serializer):
    """Validates POST /pin/verify/ — just the PIN digits."""

    pin = serializers.CharField(min_length=4, max_length=6)


class PinChangeSerializer(serializers.Serializer):
    """Validates POST /pin/change/ — old PIN plus the new PIN twice."""

    old_pin = serializers.CharField(min_length=4, max_length=6)
    new_pin = serializers.CharField(min_length=4, max_length=6)
    new_pin2 = serializers.CharField(min_length=4, max_length=6)

    def validate(self, attrs):
        """Check the two new PINs match and are digits only."""
        if attrs["new_pin"] != attrs["new_pin2"]:
            raise serializers.ValidationError({"new_pin2": "New PINs do not match."})
        if not attrs["new_pin"].isdigit():
            raise serializers.ValidationError({"new_pin": "PIN must be digits only."})
        return attrs


class PinResetSerializer(serializers.Serializer):
    """Validates POST /pin/reset/ — account password plus a new PIN."""

    password = serializers.CharField(write_only=True)
    new_pin = serializers.CharField(min_length=4, max_length=6)
    new_pin2 = serializers.CharField(min_length=4, max_length=6)

    def validate(self, attrs):
        """Check the two new PINs match and are digits only."""
        if attrs["new_pin"] != attrs["new_pin2"]:
            raise serializers.ValidationError({"new_pin2": "New PINs do not match."})
        if not attrs["new_pin"].isdigit():
            raise serializers.ValidationError({"new_pin": "PIN must be digits only."})
        return attrs
