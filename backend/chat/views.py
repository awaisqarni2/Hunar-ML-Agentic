"""Chat views (CONTRACT §3).
What they do: POST /chat/ saves the user message, asks the agent
graph for a reply (lazy import, with a plain fallback when the graph
is not ready yet), saves the assistant reply, and returns it — for
a ROADMAP intent the reply comes back WITH the finished roadmap
(the build runs synchronously inside the request; there is no job
to poll). GET returns history.
Receives: the authenticated, unlocked user + {text}.
Returns: {reply, roadmap|null, intent, answered_by, confirmation,
options, suggestions, llm_error, offline} / message history. answered_by is
{"provider", "model", "label"} when the LLM answered a general
message, else None (canned/SmartLocal reply). llm_error is True
when a provider is configured but failed on this turn — the reply
is then the honest "could not reach the AI" sentence, never a fake
normal reply. offline is True when no provider is configured at
all and the canned reply is the offline answer. confirmation is
None, or {"type": "roadmap", "goal", "days", "question"} when the
user must choose replace-or-keep first. options is None, or
the quick-reply buttons for a setup question (["Industry
Standard", "Customised"]). suggestions is always a
list of 2-3 short follow-up questions the frontend shows as
small buttons under the latest assistant reply: the LLM's own
follow-ups when it answered (its trailing SUGGESTIONS line,
stripped from the reply text first), else a fixed per-intent
list — see agents.supervisor.suggestions_for_reply.
"""
import logging

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsUnlocked
from .models import AgentLog, ChatSession, Message, get_default_session
from .serializers import (ChatInputSerializer, ChatSessionDetailSerializer,
                          ChatSessionSerializer, MessageSerializer)

# Words that mean "build me a roadmap" — used by the fallback classifier
# when the agent graph is not ready yet.
ROADMAP_WORDS = ["roadmap", "learning plan", "study plan", "learn ",
                 "teach me", "become a", "career path"]


def _detect_intent(text):
    """Classify chat text without the LLM (fallback classifier).

    Returns 'ROADMAP' when the user asks for a learning plan, else
    'GENERAL'. The real graph (agents/graph.py) replaces this when ready.
    """
    lowered = text.lower()
    if any(word in lowered for word in ROADMAP_WORDS):
        return "ROADMAP"
    return "GENERAL"


def _fallback_reply(user, text, intent):
    """Plain reply used when agents/graph.py is not ready yet."""
    if intent == "ROADMAP":
        return ("Got it — I'll build your personal roadmap now.")
    return ("Hi! I can help with your learning plan, your tasks, or your "
            "progress. Just tell me your goal and I'll build you a "
            "roadmap.")


class ChatView(APIView):
    """POST /chat/ — send a message, get a reply (+ roadmap for ROADMAP)."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request):
        """Save the message, get a reply, save it, return reply+roadmap."""
        serializer = ChatInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        text = serializer.validated_data["text"]
        requested_model = serializer.validated_data.get("model") or None
        thinking_level = serializer.validated_data.get("thinking_level") or "medium"
        user = request.user
        # Which conversation is this message in? The posted
        # session_id when it names one of the user's own sessions;
        # anything else (missing, or another user's id, or a deleted
        # id) falls back to the user's default session — never an
        # error, so an old client that sends no session_id keeps
        # working exactly as before.
        session = None
        posted_id = serializer.validated_data.get("session_id")
        if posted_id is not None:
            session = ChatSession.objects.filter(
                user=user, id=posted_id).first()
        if session is None:
            session = get_default_session(user)
        # A still-untitled session takes its title from the first
        # message sent in it (first 40 characters), so the popup
        # lists something recognisable instead of "New chat" rows.
        if session.title == "New chat":
            session.title = (text or "New chat")[:40] or "New chat"
        Message.objects.create(user=user, role=Message.Role.USER,
                               text=text, session=session)

        reply = None
        intent = None
        roadmap = None
        answered_by = None
        confirmation = None
        options = None
        actions = []
        sources = []
        generation = None
        llm_error = False
        offline = False
        graph_ok = False
        # Try the real agent graph first (lazy import — another agent owns it).
        # run_chat returns {reply, intent, roadmap, answered_by,
        # confirmation, options, actions, generation, llm_error, offline}: the graph itself
        # builds the roadmap or queues async deep-reasoning builds.
        try:
            from agents.graph import run_chat

            # The session goes to the graph too: its short history
            # (last ~10 messages) is read from THIS session only, so
            # a follow-up in one chat never answers from another
            # chat's messages. run_chat(user, text) without a session
            # still works exactly as before (all messages).
            chat_kwargs = {"session": session}
            if requested_model and str(requested_model).strip().lower() != "auto":
                chat_kwargs["model"] = str(requested_model).strip()
            if thinking_level in ("lite", "medium", "high") and thinking_level != "medium":
                chat_kwargs["thinking_level"] = thinking_level
            result = run_chat(user, text, **chat_kwargs)
            if isinstance(result, dict):
                reply = result.get("reply")
                intent = result.get("intent")
                answered_by = result.get("answered_by")
                confirmation = result.get("confirmation")
                options = result.get("options")
                actions = list(result.get("actions") or [])
                sources = list(result.get("sources") or [])
                generation = result.get("generation")
                roadmap = result.get("roadmap")
                llm_error = bool(result.get("llm_error"))
                offline = bool(result.get("offline"))
                graph_ok = reply is not None
        except Exception:
            # A crash in the graph must not vanish: log it (with the
            # user id, never the chat text) and fall through to the
            # plain fallback below — the old code swallowed it
            # silently and still answered 201 with a canned reply.
            logger = logging.getLogger(__name__)
            logger.exception("run_chat failed for user %s", user.id)
            reply, intent, roadmap = None, None, None
        if reply is None:
            intent = _detect_intent(text)
            reply = _fallback_reply(user, text, intent)

        if intent == "ROADMAP" and roadmap is None and not graph_ok:
            # Fallback only (the graph import failed): the graph is
            # not there to ask replace-or-keep, so this branch
            # does it itself — an Active roadmap means "store the
            # request and ask", never "build a second one".
            from profiles.models import Profile
            from roadmaps.models import PendingRoadmapRequest, Roadmap

            # Parse the goal + days out of the chat text properly
            # (agents.roadmap.parse_roadmap_request) — the raw chat
            # text must never be stored as the goal.
            profile = Profile.objects.filter(user=user).first()
            parsed_goal = (profile.goal if profile is not None
                           and profile.goal else "Frontend Developer")
            parsed_days = 84
            try:
                from agents.roadmap import parse_roadmap_request

                parsed = parse_roadmap_request(text, profile)
                parsed_goal = parsed["goal"]
                parsed_days = parsed["days"]
            except Exception:
                pass  # fall back to the profile goal / 84 days above
            active = Roadmap.objects.filter(
                user=user, status=Roadmap.Status.ACTIVE
            ).order_by("-version").first()
            if active is not None:
                PendingRoadmapRequest.objects.update_or_create(
                    user=user,
                    defaults={"goal": parsed_goal,
                              "duration_days": parsed_days,
                              "daily_minutes": 60},
                )
                # One source of truth for the question text: the
                # same replace-or-keep question the Roadmap agent
                # asks (roadmap._confirmation_question).
                from agents.roadmap import _confirmation_question

                question = _confirmation_question(
                    active, parsed_goal, parsed_days)
                reply = question
                confirmation = {"type": "roadmap", "goal": parsed_goal,
                                "days": parsed_days, "question": question}
            else:
                # ROADMAP intent: build it now, in this request,
                # and return the finished roadmap with the reply.
                try:
                    from agents.roadmap_engine import build_roadmap
                    from roadmaps.serializers import RoadmapSerializer

                    built = build_roadmap(
                        user, goal=parsed_goal, days=parsed_days)
                    roadmap = RoadmapSerializer(built).data
                    reply = (f"Done — your {parsed_days}-day "
                             f"{parsed_goal} roadmap is ready. You can "
                             "see it on the Roadmap page.")
                except ValueError as exc:
                    reply = (f"I could not build your {parsed_goal} "
                             f"roadmap: {exc}")
        # Follow-up buttons for this reply (2-3 short questions):
        # the LLM's own follow-ups when it answered — its trailing
        # SUGGESTIONS line is stripped from the reply here, so the
        # saved message and the shown text never contain it — else
        # a fixed per-intent list (offline / tracker / roadmap
        # replies). Done here, after every branch that can rewrite
        # the reply, so the buttons always match the final text.
        from agents.supervisor import suggestions_for_reply

        reply, suggestions = suggestions_for_reply(reply, intent)
        try:
            from agents.chat_brain import extract_markdown_sources
            sources = extract_markdown_sources(reply, sources)
        except Exception:
            sources = list(sources or [])
        AgentLog.objects.create(user=user, agent="chat",
                                event_type="message",
                                detail=f"intent={intent}")
        Message.objects.create(user=user, role=Message.Role.ASSISTANT,
                               text=reply, session=session, sources=sources)
        # A new message makes the session the most recently updated
        # one, so the popup lists it at the top (pinned first).
        session.updated_at = timezone.now()
        session.save(update_fields=["updated_at", "title"])
        return Response({"reply": reply, "roadmap": roadmap,
                         "intent": intent, "answered_by": answered_by,
                         "confirmation": confirmation, "options": options,
                         "actions": actions,
                         "sources": sources,
                         "generation": generation,
                         "suggestions": suggestions,
                         "llm_error": llm_error, "offline": offline,
                         "session_id": session.id},
                        status=status.HTTP_201_CREATED)


class ChatMessagesView(APIView):
    """GET /chat/messages/ — the user's chat history, oldest first.

    ?session=<id> returns that session's messages only (404 when
    the id is not one of the user's own sessions). With no ?session=
    it returns the DEFAULT session's messages — after the migration
    every old message lives in the default session, so an old client
    sees exactly the one flat history it always saw.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        """List the user's messages (never anyone else's)."""
        session_id = request.query_params.get("session")
        if session_id is not None:
            session = _own_session_or_404(request.user, session_id)
        else:
            session = get_default_session(request.user)
        messages = Message.objects.filter(user=request.user,
                                          session=session)
        return Response(MessageSerializer(messages, many=True).data)


def _own_session_or_404(user, session_id):
    """Return the user's session, or 404.

    Owner-scoped on purpose: another user's id answers 404, never
    403 — the id must not leak whether that session exists at all.
    A non-numeric id also 404s (Django raises ValueError first, so
    it is caught and turned into a 404 the same way).
    """
    try:
        return get_object_or_404(ChatSession, user=user, id=session_id)
    except ValueError:
        return get_object_or_404(ChatSession, user=user, id=-1)


class ChatSessionListCreateView(APIView):
    """GET /chat/sessions/ — list; POST — create a new session."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        """List the user's sessions, pinned first, newest first."""
        sessions = ChatSession.objects.filter(user=request.user)
        return Response(
            ChatSessionSerializer(sessions, many=True).data)

    def post(self, request):
        """Create a session; {title} is optional ("New chat")."""
        serializer = ChatSessionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        session = serializer.save(user=request.user)
        return Response(ChatSessionSerializer(session).data,
                        status=status.HTTP_201_CREATED)


class ChatSessionDetailView(APIView):
    """GET / PATCH / DELETE /chat/sessions/<id>/ — one session.

    GET returns the session WITH its messages (oldest first).
    PATCH renames it ({title}) and/or pins it ({is_pinned}).
    DELETE removes the session and all its messages (CASCADE).
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request, session_id):
        """Detail of one session, with its messages."""
        session = _own_session_or_404(request.user, session_id)
        return Response(ChatSessionDetailSerializer(session).data)

    def patch(self, request, session_id):
        """Rename ({title}) and/or pin/unpin ({is_pinned})."""
        session = _own_session_or_404(request.user, session_id)
        serializer = ChatSessionSerializer(session, data=request.data,
                                           partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def delete(self, request, session_id):
        """Delete the session and its messages."""
        session = _own_session_or_404(request.user, session_id)
        session.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class AvailableModelsView(APIView):
    """GET /chat/models/ — list available configured models + descriptions."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        from agents.llm import list_available_models

        return Response({
            "models": list_available_models(),
            "thinking_levels": [
                {"id": "lite", "label": "Lite", "description": "Fast & concise"},
                {"id": "medium", "label": "Medium", "description": "Balanced depth & speed"},
                {"id": "high", "label": "High", "description": "Deep step-by-step reasoning"},
            ],
            "default_model": "auto",
        })


class VoiceTranscribeView(APIView):
    """POST /chat/transcribe/ — convert recorded audio to text for the chat input."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request):
        from agents.llm import transcribe_audio

        audio_file = request.FILES.get("audio")
        if audio_file is None:
            return Response(
                {"detail": "No audio file uploaded."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if getattr(audio_file, "size", 0) > 10 * 1024 * 1024:
            return Response(
                {"detail": "Recording exceeds 10 MB limit."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        audio_bytes = audio_file.read()
        if not audio_bytes:
            return Response(
                {"detail": "Audio recording was empty."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        mime_type = getattr(audio_file, "content_type", None) or "audio/webm"
        text = transcribe_audio(
            audio_bytes,
            filename=getattr(audio_file, "name", "voice.webm") or "voice.webm",
            mime_type=mime_type,
        )
        if not text:
            return Response(
                {"detail": "Voice transcription unavailable right now."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response({"text": text}, status=status.HTTP_200_OK)


class ChatMessageV2View(APIView):
    """POST /chat/message/ — V2 Understand -> Plan -> Clarify -> Chat/Graph pipeline."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request):
        from pathlib import Path
        import sys

        repo_root = Path(__file__).resolve().parents[2]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))

        from hunar_lm.understand import understand_message
        from tools.tavily_tool import check_online

        serializer = ChatInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        text = serializer.validated_data["text"].strip()
        session_id = serializer.validated_data.get("session_id")
        session = (
            _own_session_or_404(request.user, session_id)
            if session_id is not None
            else get_default_session(request.user)
        )

        # Read profile safely (strictly user-scoped)
        profile_dict = {}
        try:
            from agents import _models as _agent_models

            prof = _agent_models.profile_for(request.user)
            if prof is not None:
                profile_dict = {
                    "goal": getattr(prof, "goal", ""),
                    "level": getattr(prof, "level", ""),
                    "daily_minutes": getattr(prof, "daily_minutes", None),
                }
        except Exception:
            pass

        u_res = understand_message(text, profile=profile_dict)
        is_online = check_online(timeout=1.5)
        as_of = timezone.localdate().isoformat()

        # Log event only (never raw chat text, PINs, or API keys)
        AgentLog.objects.create(
            user=request.user,
            agent="understand",
            event_type="clarify" if u_res.get("needs_clarification") else "route",
            detail=f"intent={u_res.get('intent')}|conf={u_res.get('confidence')}",
        )

        if u_res.get("needs_clarification"):
            Message.objects.create(user=request.user, role=Message.Role.USER, text=text, session=session)
            reply = u_res["clarification_question"]
            Message.objects.create(user=request.user, role=Message.Role.ASSISTANT, text=reply, session=session)
            return Response(
                {
                    "reply": reply,
                    "intent": u_res["intent"],
                    "confidence": u_res["confidence"],
                    "normalized_text": u_res["normalized_text"],
                    "needs_clarification": True,
                    "clarification_question": u_res["clarification_question"],
                    "choices": u_res["choices"],
                    "kb_matches": u_res.get("kb_matches") or [],
                    "online": is_online,
                    "offline": not is_online,
                    "as_of": as_of,
                    "session_id": session.id,
                    "roadmap": None,
                },
                status=status.HTTP_201_CREATED,
            )

        # Delegate clear, confirmed messages to the proven ChatView flow seamlessly
        resp = ChatView().post(request)
        if isinstance(resp.data, dict):
            resp.data["intent"] = resp.data.get("intent") or u_res["intent"]
            resp.data["confidence"] = u_res["confidence"]
            resp.data["needs_clarification"] = False
            resp.data["choices"] = []
            resp.data["online"] = is_online
            resp.data["as_of"] = as_of
        return resp
