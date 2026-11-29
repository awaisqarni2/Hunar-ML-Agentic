"""Admin API for the LLM Provider Manager (admin-only).

What it does: list/create/update/delete provider configs, test one
config, show the catalog, and read/update the model-selection settings.
Receives: admin requests (IsAuthenticated + IsUnlocked + IsAdminRole).
Returns: JSON with keys MASKED. A normal user gets 403 on every route.
"""
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsUnlocked
from .models import LLMProviderConfig, LLMSettings
from .permissions import IsAdminRole
from .serializers import (
    LLMProviderConfigSerializer,
    LLMSettingsSerializer,
    catalog_response,
)
from .services import test_provider_config

# Every view here needs all three: logged in, PIN-unlocked, admin role.
ADMIN_PERMISSIONS = [IsAuthenticated, IsUnlocked, IsAdminRole]


class ProviderListCreateView(APIView):
    """GET /admin/llm-providers/ (list) and POST (create — the + button)."""

    permission_classes = ADMIN_PERMISSIONS

    def get(self, request):
        """List all configs, lowest priority first, keys masked."""
        configs = LLMProviderConfig.objects.all().order_by("priority", "id")
        return Response(LLMProviderConfigSerializer(configs, many=True).data)

    def post(self, request):
        """Create a config. Two configs of the SAME provider are fine."""
        serializer = LLMProviderConfigSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class ProviderDetailView(APIView):
    """GET/PATCH/DELETE /admin/llm-providers/<id>/ — one config."""

    permission_classes = ADMIN_PERMISSIONS

    def _get(self, config_id):
        """Return the config or None (so we can answer 404)."""
        return LLMProviderConfig.objects.filter(id=config_id).first()

    def get(self, request, config_id):
        """Return one config, key masked."""
        config = self._get(config_id)
        if config is None:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(LLMProviderConfigSerializer(config).data)

    def patch(self, request, config_id):
        """Update a config (blank api_key keeps the saved key)."""
        config = self._get(config_id)
        if config is None:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        serializer = LLMProviderConfigSerializer(
            config, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def delete(self, request, config_id):
        """Delete a config. Settings pointing at it become blank."""
        config = self._get(config_id)
        if config is None:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        config.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ProviderTestView(APIView):
    """POST /admin/llm-providers/<id>/test/ — test one config live."""

    permission_classes = ADMIN_PERMISSIONS

    def post(self, request, config_id):
        """Run test_provider_config and return its honest result."""
        config = LLMProviderConfig.objects.filter(id=config_id).first()
        if config is None:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        result = test_provider_config(config)
        result["config"] = LLMProviderConfigSerializer(config).data
        return Response(result)


class CatalogView(APIView):
    """GET /admin/llm-catalog/ — the full catalog + recommendations."""

    permission_classes = ADMIN_PERMISSIONS

    def get(self, request):
        """Return every provider, its models, and the recommended picks."""
        return Response(catalog_response())


class SettingsView(APIView):
    """GET/PATCH /admin/llm-settings/ — reasoning/general picks + failover."""

    permission_classes = ADMIN_PERMISSIONS

    def get(self, request):
        """Return the single settings row."""
        settings = LLMSettings.get_settings()
        return Response(LLMSettingsSerializer(settings).data)

    def patch(self, request):
        """Update the picks (config ids) and the auto-failover toggle."""
        settings = LLMSettings.get_settings()
        serializer = LLMSettingsSerializer(
            settings, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(LLMSettingsSerializer(settings).data)
