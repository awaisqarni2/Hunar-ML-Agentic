"""URL routes for chat (CONTRACT §3)."""
from django.urls import path

from .views import (AvailableModelsView, ChatMessageV2View, ChatMessagesView,
                    ChatSessionDetailView, ChatSessionListCreateView,
                    ChatView, VoiceTranscribeView)

urlpatterns = [
    path("chat/", ChatView.as_view(), name="chat"),
    path("chat/message/", ChatMessageV2View.as_view(), name="chat_message_v2"),
    path("chat/models/", AvailableModelsView.as_view(), name="chat_models"),
    path("chat/transcribe/", VoiceTranscribeView.as_view(),
         name="chat_transcribe"),
    path("chat/messages/", ChatMessagesView.as_view(), name="chat_messages"),
    path("chat/sessions/", ChatSessionListCreateView.as_view(),
         name="chat_sessions"),
    path("chat/sessions/<int:session_id>/",
         ChatSessionDetailView.as_view(), name="chat_session_detail"),
]
