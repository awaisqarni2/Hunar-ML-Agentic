"""Chat Brain: sentiment-aware intent & need analysis, live Tavily context,
navigation action buttons, and structured Roadmap Brief composition.

Pure, defensive, and fast:
- Offline (no LLM key configured): deterministic rule-based sentiment,
  live-info detection, action buttons, and brief generation — zero LLM calls.
- Online (LLM configured): one compact JSON call (`analyze_message`) to
  understand complex or vaguely worded user queries, emotional state,
  implicit profile facts, and whether live Tavily search is needed.
"""
import json
import re
from datetime import date as _date
from urllib.parse import urlparse

from . import _models
from . import tools

_LIVE_INFO_SIGNALS = (
    "latest", "2025", "2026", "current", "trend", "trends", "salary",
    "salaries", "job market", "hiring", "demand", "new version", "release",
    "best course", "best courses", "top paying", "high paying", "in demand",
    "comparison", "vs ", "compare ", "difference between", "market",
    "docs", "documentation", "official guide", "reference", "tutorial",
    "guide", "example", "how does", "how to", "what is", "explain",
    "news", "framework", "library", "python", "javascript", "react",
    "django", "postgres", "postgresql", "sql", "docker", "kubernetes",
    "api", "llm", "ai ", " ai", "ml", "css", "html", "node", "typescript",
    "git", "roadmap for",
)

_NON_WEB_INTERNAL_HINTS = (
    "my roadmap", "my task", "today's task", "todays task", "what should i do today",
    "my progress", "my streak", "daily minutes", "working days", "weekly report",
    "daily report", "mark done", "mark complete",
)

_GREETING_ONLY_RE = re.compile(
    r"^(hi|hello|hey|salam|assalam\s*o\s*alaikum|thanks|thank you|ok|okay|yes|no|bye|good morning|good evening)[!.?]*$",
    re.IGNORECASE,
)

_SENTIMENT_RULES = (
    ("anxious", ("scared", "worried", "anxious", "nervous", "afraid", "overwhelmed",
                 "stressed", "too late", "behind", "lost", "hopeless")),
    ("frustrated", ("stuck", "frustrated", "hate", "annoying", "stupid", "not working",
                    "cant do", "can't do", "failed", "failing", "hard", "difficult")),
    ("confused", ("confused", "don't know", "dont know", "unsure", "not sure",
                  "which field", "what should i choose", "help me decide", "no idea")),
    ("motivated", ("excited", "ready", "let's go", "lets go", "motivated",
                   "committed", "determined", "pumped", "serious about")),
)

_VIEW_ROADMAP_HINTS = (
    "show my roadmap", "view my roadmap", "see my roadmap", "open my roadmap",
    "my roadmap", "where is my roadmap", "roadmap status", "show roadmap",
    "view roadmap", "check my roadmap",
)

_VIEW_TODAY_HINTS = (
    "today's task", "todays task", "today task", "today's tasks", "todays tasks",
    "what should i do today", "do today", "my tasks", "show my tasks",
    "view today", "plan for today", "what is my plan for today",
)

_URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+", re.IGNORECASE)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^\s\)]+)\)", re.IGNORECASE)


def detect_sentiment_offline(text):
    """Fast rule-based sentiment tag for coaching tone adaptation."""
    lowered = (text or "").lower()
    for mood, words in _SENTIMENT_RULES:
        if any(w in lowered for w in words):
            return mood
    return "neutral"


def needs_live_info_offline(text):
    """True when the user asks a technical, doc, comparison, news, or market question best grounded by Tavily."""
    raw = (text or "").strip()
    lowered = raw.lower()
    if _GREETING_ONLY_RE.match(lowered):
        return False
    if any(hint in lowered for hint in _NON_WEB_INTERNAL_HINTS):
        return False
    if len(lowered.split()) < 3:
        return False
    return any(sig in lowered for sig in _LIVE_INFO_SIGNALS)


def extract_urls(text):
    """Return any http(s) URLs present in a user chat message."""
    return _URL_RE.findall(text or "")


def looks_like_roadmap_conversion(text):
    """True when the user pastes a link/YouTube/doc text asking to turn it into a roadmap."""
    raw = (text or "").strip()
    lowered = raw.lower()
    urls = extract_urls(raw)
    convert_words = (
        "convert", "turn this", "make a roadmap from", "build a roadmap from",
        "from this link", "from this video", "from this url", "from this roadmap",
        "into a roadmap", "into hunar", "hunar roadmap", "use this link",
        "use this video", "this youtube", "import this",
    )
    if urls and any(w in lowered for w in convert_words + ("roadmap", "study plan", "learn this")):
        return True
    # Pasted multi-line outline (>= 4 lines with bullets/headings + roadmap ask)
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if len(lines) >= 4 and any(w in lowered for w in ("convert", "into roadmap", "into a roadmap", "my roadmap")):
        return True
    return False


def analyze_message(user, text, history=None, profile=None, has_roadmap=False, use_llm=False):
    """Understand user query sentiment, underlying need, and automation triggers.

    Defaults to zero-LLM fast path (<0.2ms) so chat stays responsive while still
    detecting sentiment, live web research triggers, and view actions.
    """
    raw = (text or "").strip()
    lowered = raw.lower()
    result = {
        "intent": "GENERAL",
        "sentiment": detect_sentiment_offline(raw),
        "underlying_need": "",
        "profile_updates": {},
        "needs_live_info": needs_live_info_offline(raw),
        "search_query": raw[:140] if needs_live_info_offline(raw) else "",
        "action": "answer",
    }
    if any(p in lowered for p in _VIEW_ROADMAP_HINTS) and not any(
        b in lowered for b in ("build", "create", "make a new", "new roadmap", "generate")
    ):
        result["intent"] = "VIEW_ROADMAP"
        result["action"] = "view_roadmap"
        return result
    if any(p in lowered for p in _VIEW_TODAY_HINTS):
        result["intent"] = "VIEW_TODAY"
        result["action"] = "view_today"
        return result

    if not use_llm:
        return result

    try:
        from .llm import ask_llm_with_source, llm_available

        if not llm_available():
            return result

        goal = (getattr(profile, "goal", "") or "unset") if profile else "unset"
        skills = ", ".join((getattr(profile, "skills", None) or [])[:8]) or "none"
        recent = (history or "")[-500:]
        system = (
            "You are Hunar's Chat Brain. Return ONLY valid JSON (no markdown) with keys:\n"
            '{"intent":"GENERAL|VIEW_ROADMAP|VIEW_TODAY|BUILD_ROADMAP|UPDATE_PROFILE|COACH",'
            '"sentiment":"neutral|confused|frustrated|anxious|motivated|overwhelmed",'
            '"underlying_need":"short 1-line read of what user really needs",'
            '"profile_updates":{"goal":"","level":"","skills":[],"daily_minutes":null,"about":""},'
            '"needs_live_info":true/false,'
            '"search_query":"concise web query if needs_live_info else empty",'
            '"action":"answer|coach|view_roadmap|view_today|build_roadmap|update_profile"}\n'
            "Rules:\n"
            "- Only populate profile_updates with facts the user EXPLICITLY stated in THIS message.\n"
            "- Set needs_live_info=true when official docs, technical references, "
            "tutorials, comparisons, recent tools/news, or job market/salary facts "
            "help give verified clickable links.\n"
            "- Set action=view_roadmap if user wants to see/check their existing roadmap.\n"
            "- Set action=view_today if user wants to see today's tasks.\n"
            "- Keep JSON compact."
        )
        prompt = (
            f"Profile: goal={goal}, skills={skills}, has_roadmap={has_roadmap}\n"
            f"Recent chat:\n{recent or '(none)'}\n"
            f"Current user message: {raw}"
        )
        reply, _p, _m, _l = ask_llm_with_source(
            prompt, system=system, role="general", temperature=0.1
        )
        if not reply:
            return result
        cleaned = reply.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", cleaned).strip()
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            parsed = json.loads(cleaned[start : end + 1])
            if isinstance(parsed, dict):
                for key in ("intent", "sentiment", "underlying_need", "search_query", "action"):
                    val = parsed.get(key)
                    if isinstance(val, str) and val.strip():
                        result[key] = val.strip()
                if isinstance(parsed.get("needs_live_info"), bool):
                    result["needs_live_info"] = parsed["needs_live_info"]
                if isinstance(parsed.get("profile_updates"), dict):
                    result["profile_updates"] = parsed["profile_updates"]
    except Exception:
        pass
    return result


def _clean_source_url(raw_url):
    """Validate and normalize an http(s) URL, stripping trailing punctuation."""
    candidate = str(raw_url or "").strip().rstrip(".,;:!?)]}>\"'")
    if not candidate:
        return None
    try:
        parsed = urlparse(candidate)
    except Exception:
        return None
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return None
    domain = parsed.netloc.lower()
    if domain.startswith("www."):
        domain = domain[4:]
    norm_path = (parsed.path or "").rstrip("/")
    norm_key = f"{domain}{norm_path.lower()}{'?' + parsed.query if parsed.query else ''}"
    return candidate, domain, norm_key


def live_web_context(query, max_results=4):
    """Fetch Tavily snippets for Chat Agent answers; returns (context_text, normalized_sources)."""
    if not (query or "").strip():
        return "", []
    try:
        from knowledge.tavily import quick_search

        hits = quick_search(query, max_results=max_results, time_range="year")
        if not hits:
            hits = quick_search(query, max_results=max_results)
        if not hits:
            return "", []
        lines = []
        sources = []
        seen = set()
        for h in hits:
            cleaned = _clean_source_url(h.get("url"))
            if not cleaned:
                continue
            url, domain, key = cleaned
            if key in seen:
                continue
            seen.add(key)
            title = (h.get("title") or "").strip() or domain
            snippet = (h.get("content") or "").strip()[:320]
            lines.append(f"[{len(sources) + 1}] {title} ({url}): {snippet}")
            sources.append({"title": title[:120], "url": url, "domain": domain})
        return "\n".join(lines), sources
    except Exception:
        return "", []


def extract_markdown_sources(reply_text, web_sources=None, max_items=6):
    """Merge verified web hits and Markdown/bare URLs in a reply into deduplicated clickable sources."""
    merged = []
    seen = set()

    def _add(title, raw_url):
        if len(merged) >= max_items:
            return
        cleaned = _clean_source_url(raw_url)
        if not cleaned:
            return
        url, domain, key = cleaned
        if key in seen:
            return
        seen.add(key)
        clean_title = (title or "").strip() or domain
        merged.append({
            "title": clean_title[:120],
            "url": url,
            "domain": domain,
        })

    for src in (web_sources or []):
        if isinstance(src, dict):
            _add(src.get("title"), src.get("url"))

    text = str(reply_text or "")
    for title, url in _MD_LINK_RE.findall(text):
        _add(title, url)
    for url in _URL_RE.findall(text):
        _add("", url)

    return merged


def build_chat_actions(user, intent, text="", roadmap=None):
    """Build clickable navigation action buttons for a chat reply.

    Returns a list of dicts: [{"label": str, "route": str}].
    """
    actions = []
    lowered = (text or "").lower()
    has_roadmap = roadmap is not None or _models.active_roadmap(user) is not None

    if roadmap is not None:
        actions.append({"label": "View Roadmap →", "route": "/roadmap"})
        actions.append({"label": "View Today's Tasks →", "route": "/today"})
        return actions

    if intent == "ROADMAP" and has_roadmap and any(
        w in lowered for w in ("show", "view", "see", "open", "my roadmap", "status", "built", "ready")
    ):
        actions.append({"label": "View Roadmap →", "route": "/roadmap"})
    elif any(p in lowered for p in _VIEW_ROADMAP_HINTS) and has_roadmap:
        actions.append({"label": "View Roadmap →", "route": "/roadmap"})

    if intent in ("TASKS", "PROGRESS") or any(p in lowered for p in _VIEW_TODAY_HINTS):
        if has_roadmap or tools.get_today_tasks(user.id):
            actions.append({"label": "View Today's Tasks →", "route": "/today"})
        if intent == "PROGRESS" and has_roadmap and not any(a["route"] == "/roadmap" for a in actions):
            actions.append({"label": "View Roadmap →", "route": "/roadmap"})

    return actions


def format_roadmap_brief(user, language="en"):
    """Concise summary of the user's active roadmap(s) for chat."""
    roadmaps = _models.active_roadmaps(user)
    if not roadmaps:
        if language == "ur":
            return "آپ کا ابھی کوئی روڈ میپ نہیں ہے۔ اپنا گول بتائیں اور میں آپ کے لیے ایک بنا دوں گا۔"
        return "You don't have a roadmap yet. Tell me your career goal and I will build a personalised one for you."
    primary = roadmaps[0]
    progress = tools.get_progress(user.id)
    percent = progress.get("roadmap_percent", 0)
    Milestone = _models.model("roadmaps", "Milestone")
    milestones = list(Milestone.objects.filter(roadmap=primary).order_by("order", "id"))
    next_mod = milestones[0].title if milestones else "Getting started"
    for m in milestones:
        if m.end_date and m.end_date >= _date.today():
            next_mod = m.title
            break
    if language == "ur":
        reply = (
            f"آپ کا روڈ میپ: **{primary.title}** ({primary.total_days} دن، {percent}% مکمل)۔ "
            f"موجودہ ماڈیول: {next_mod}۔"
        )
    else:
        reply = (
            f"Your roadmap: **{primary.title}** ({primary.total_days} days, {percent}% done). "
            f"Current focus: **{next_mod}**."
        )
        if len(roadmaps) > 1:
            others = ", ".join(r.title for r in roadmaps[1:4])
            reply += f"\nParallel active tracks: {others}."
    return reply


def compose_roadmap_brief(user, goal, days, daily_minutes, custom_notes="", conversation_hint=""):
    """Compose a concise, high-signal Roadmap Brief for the Roadmap Agent.

    Packs the user's goal, customizations, and profile facts (daily time,
    skills, level, weaknesses, about) into one structured brief string so
    the Roadmap Agent builds a roadmap tailored to the real person.
    """
    profile = _models.get_profile(user)
    settings_row = _models.get_settings(user)
    working_days = settings_row.working_days or ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
    skills = ", ".join(profile.skills or []) or "none listed"
    weaknesses = ", ".join(getattr(profile, "identified_weaknesses", None) or []) or "none noted"
    about = (getattr(profile, "about", "") or "").strip()
    parts = [
        f"Target Goal: {goal}",
        f"Duration: {days} days | Daily Budget: {daily_minutes} min/day | Working Days: {', '.join(working_days)}",
        f"Current Level: {profile.level or 'Beginner'}",
        f"Existing Skills: {skills}",
    ]
    if about:
        parts.append(f"Learner Background / About: {about}")
    if weaknesses != "none noted":
        parts.append(f"Weaknesses / Focus Areas: {weaknesses}")
    if (custom_notes or "").strip():
        parts.append(f"Custom Requirements / Skips: {custom_notes.strip()}")
    if (conversation_hint or "").strip():
        parts.append(f"Chat Context: {conversation_hint.strip()[:300]}")
    return "\n".join(parts)
