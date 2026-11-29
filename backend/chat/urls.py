"""URL routes for chat (CONTRACT §3)."""
from django.urls import path

from .views import (AvailableModelsView, ChatMessagesView,
                    ChatSessionDetailView, ChatSessionListCreateView,
                    ChatView, VoiceTranscribeView)

urlpatterns = [
    path("chat/", ChatView.as_view(), name="chat"),
    path("chat/models/", AvailableModelsView.as_view(), name="chat_models"),
    path("chat/transcribe/", VoiceTranscribeView.as_view(),
         name="chat_transcribe"),
    path("chat/messages/", ChatMessagesView.as_view(), name="chat_messages"),
    path("chat/sessions/", ChatSessionListCreateView.as_view(),
         name="chat_sessions"),
    path("chat/sessions/<int:session_id>/",
         ChatSessionDetailView.as_view(), name="chat_session_detail"),
]
