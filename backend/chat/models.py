"""Message + AgentLog models (CONTRACT §2).
What they do: Message stores one chat turn; AgentLog stores agent
events. AgentLog.detail must NEVER hold chat text, passwords or PINs.
Receives: a User and text/event. Returns: the stored rows.
"""
from django.conf import settings
from django.db import models


class ChatSession(models.Model):
    """One chat conversation (a named, pinnable chat thread).

    Why a real model: the chat popup lists the user's conversations,
    so each one needs a title, a pin flag and an order — one flat
    message list cannot do that. Messages point at their session;
    deleting a session deletes its messages too (CASCADE on
    Message.session). The user's FIRST session is their "default"
    session — see get_default_session() below.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL,
                             on_delete=models.CASCADE,
                             related_name="chat_sessions")
    title = models.CharField(max_length=100, default="New chat")
    is_pinned = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_pinned", "-updated_at"]

    def __str__(self):
        """Return the title, for admin lists."""
        return f"{self.user.username} — {self.title}"


def get_default_session(user):
    """Return the user's default session, creating it when needed.

    Receives: a User. Returns: their earliest-created session (the
    default one), creating a "New chat" session when they have none.
    Any message with no session yet (written before sessions
    existed) is attached to it here too, so no history is ever lost
    or left floating outside every session.
    """
    session = (ChatSession.objects.filter(user=user)
               .order_by("created_at", "id").first())
    if session is None:
        session = ChatSession.objects.create(user=user, title="New chat")
    # Attach orphan messages (session NULL) to the default session.
    Message.objects.filter(user=user, session__isnull=True).update(
        session=session)
    return session


class Message(models.Model):
    """One chat message, from the user or the assistant."""

    class Role(models.TextChoices):
        USER = "user", "user"
        ASSISTANT = "assistant", "assistant"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="messages")
    # The conversation this message belongs to. NULL = written before
    # sessions existed; get_default_session() attaches those to the
    # user's default session, so NULL never survives long in practice.
    session = models.ForeignKey(ChatSession, on_delete=models.CASCADE,
                                null=True, blank=True,
                                related_name="messages")
    role = models.CharField(max_length=10, choices=Role.choices)
    text = models.TextField()
    language = models.CharField(max_length=5, default="en")
    sources = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        """Return role + first words, for admin lists (no full text)."""
        return f"{self.role}: {self.text[:40]}"


class AgentLog(models.Model):
    """One agent event (node run, tool call, fallback). No secrets here."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                             null=True, blank=True, related_name="agent_logs")
    agent = models.CharField(max_length=50)
    event_type = models.CharField(max_length=50)
    detail = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        """Return agent + event, for admin lists."""
        return f"{self.agent} — {self.event_type}"


class ConversationState(models.Model):
    """Where the Supervisor left the conversation (v2 spec section 3).

    Why a real model row: sticky routing — when a specialist agent
    asks the user a question, the next reply must go back to THAT
    specialist, even after a page refresh. One row per user (the
    latest chat session is the live one; `session` records which
    one, so a different chat thread never inherits the state).
    `active_agent` is "roadmap" / "tracker" / "" (none — the
    Supervisor is talking), `awaiting` is what that agent waits
    for ("skills", "cv_confirmation", "handoff_confirmation",
    ...), `pending_handoff` is the handoff dict (spec section 6)
    waiting for the user to confirm, and `handoff_declined_at`
    records when the user said no to a roadmap update — the
    Tracker must not ask again for 3 days (spec section 5.7).
    No chat text is stored here — only agent names and short keys.
    """

    user = models.OneToOneField(settings.AUTH_USER_MODEL,
                                on_delete=models.CASCADE,
                                related_name="conversation_state")
    session = models.ForeignKey(ChatSession, on_delete=models.SET_NULL,
                                null=True, blank=True,
                                related_name="conversation_states")
    active_agent = models.CharField(max_length=20, blank=True, default="")
    awaiting = models.CharField(max_length=50, blank=True, default="")
    pending_handoff = models.JSONField(default=dict, blank=True)
    handoff_declined_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        """Return the user + active agent, for admin lists."""
        return (f"{self.user.username} — "
                f"{self.active_agent or 'supervisor'}"
                f"{' awaiting ' + self.awaiting if self.awaiting else ''}")


class PendingAction(models.Model):
    """One unanswered "are you sure?" question for a chat action.

    Why a real model row: a destructive chat action (delete a
    roadmap, a milestone, a topic, dismiss all of today's tasks)
    asks for confirmation first, and the question must survive a
    page refresh — so it lives in the database, exactly one per
    user, like PendingRoadmapRequest. `action` is the action name
    (agents/actions.py), `params` its arguments as JSON, `question`
    the exact question the user was asked. It is deleted as soon as
    the user answers "yes" (the action runs) or "no" (cancelled).
    No chat text is stored here — only the action name + params.
    """

    user = models.OneToOneField(settings.AUTH_USER_MODEL,
                                on_delete=models.CASCADE,
                                related_name="pending_action")
    action = models.CharField(max_length=50)
    params = models.JSONField(default=dict, blank=True)
    question = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        """Return the user + action, for admin lists."""
        return f"{self.user.username} — pending {self.action}"
