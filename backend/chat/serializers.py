"""Serializers for chat messages + chat sessions.
What they do: turn Message / ChatSession rows into JSON; validate
chat input (and session create/rename input).
Receives: model instances / {text} / {title, is_pinned}.
Returns: validated JSON dicts.
"""
from rest_framework import serializers

from .models import ChatSession, Message


class MessageSerializer(serializers.ModelSerializer):
    """Message JSON: role, text, language, sources, created_at, session id."""

    class Meta:
        model = Message
        fields = ["id", "role", "text", "language", "sources", "created_at",
                  "session"]


class ChatInputSerializer(serializers.Serializer):
    """Validates POST /chat/ — the user's text + optional session, model, thinking_level.

    session_id is optional: missing (or not one of the user's own
    sessions) means "use the user's default session", never an error.
    """

    text = serializers.CharField(max_length=5000)
    session_id = serializers.IntegerField(required=False, allow_null=True)
    model = serializers.CharField(max_length=120, required=False,
                                  allow_blank=True, allow_null=True)
    thinking_level = serializers.ChoiceField(
        choices=["lite", "medium", "high"], required=False, default="medium"
    )


class ChatSessionSerializer(serializers.ModelSerializer):
    """ChatSession JSON for the list + detail endpoints.

    message_count is how many messages the session holds;
    last_message_text / last_message_at describe its newest message
    (both None when the session is still empty), so the popup can
    show a preview line without fetching every session's messages.
    """

    message_count = serializers.SerializerMethodField()
    last_message_text = serializers.SerializerMethodField()
    last_message_at = serializers.SerializerMethodField()

    class Meta:
        model = ChatSession
        fields = ["id", "title", "is_pinned", "created_at", "updated_at",
                  "message_count", "last_message_text", "last_message_at"]
        read_only_fields = ["id", "created_at", "updated_at",
                            "message_count", "last_message_text",
                            "last_message_at"]

    def _last_message(self, session):
        """The session's newest message, or None (empty session)."""
        return session.messages.order_by("-created_at", "-id").first()

    def get_message_count(self, session):
        """How many messages this session holds."""
        return session.messages.count()

    def get_last_message_text(self, session):
        """First 120 characters of the newest message, or None."""
        last = self._last_message(session)
        if last is None:
            return None
        return (last.text or "")[:120]

    def get_last_message_at(self, session):
        """When the newest message was sent, or None."""
        last = self._last_message(session)
        return last.created_at if last is not None else None


class ChatSessionDetailSerializer(ChatSessionSerializer):
    """ChatSession JSON for GET detail: the session + its messages."""

    messages = MessageSerializer(many=True, read_only=True)

    class Meta(ChatSessionSerializer.Meta):
        fields = ChatSessionSerializer.Meta.fields + ["messages"]
        read_only_fields = (ChatSessionSerializer.Meta.read_only_fields
                            + ["messages"])
