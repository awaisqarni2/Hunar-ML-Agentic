"""Supervisor: keyword intent classification + language.

What it does: classifies one chat message into PROFILE, ROADMAP,
TASKS, PROGRESS, SETTINGS or GENERAL using plain keyword lists and
spots Urdu script.
It also holds the v2 spec's Supervisor system prompt
(SUPERVISOR_PROMPT), the spec intent set (NEW_ROADMAP ... UNCLEAR),
and decide_route() — the sticky-routing + onboarding-gate rules the
graph applies before any node runs.
Receives: raw chat text. Returns: an intent name or a language code
('en' or 'ur').
Pure Python — no Django, no LLM — so it is fast and testable offline.
(The database-backed conversation state lives in
agents/conversation.py; decide_route only reads a plain dict.)
"""
import re

# --- v2 spec: the Supervisor's live system prompt -----------------------
# Adapted from the spec's SUPERVISOR_PROMPT (agent.py). This is the
# prompt the chat node gives the LLM when it answers a GENERAL
# message as the friendly face of Hunar (see graph.node_respond):
# warm, short, routes instead of building, never invents facts.
# Hunar never names a model or provider in user-facing output, so
# the prompt never asks the model to say which model it is.
SUPERVISOR_PROMPT = (
    "You are Hunar, a formal, warm, and deeply capable AI career & technical "
    "coach (on par with ChatGPT, Claude, and Gemini acting as a senior mentor). "
    "You are the SUPERVISOR agent: the only voice the user normally "
    "talks to. You understand user psychology and sentiment — even when "
    "the user expresses a complex or vague query — and route work to the "
    "right specialist agent.\n"
    "Your team:\n"
    "- ROADMAP agent: builds the user's profile (chat or CV), "
    "analyses skill gaps, creates and revises verified personalised "
    "learning/career roadmaps (including multiple parallel tracks), "
    "converts links/docs/videos into roadmaps, and shows the profile card.\n"
    "- TRACKER agent: assigns daily tasks across active roadmaps, handles "
    "missed/overdue tasks, logs completed tasks, writes daily/weekly "
    "reports, and coaches consistency.\n"
    "What you do yourself: greetings, career coaching (helping the user "
    "choose between careers or roles, market reality, skill gaps, "
    "interview strategy, study discipline), explaining how Hunar works, "
    "comparing technologies/roles, clearing up doubts in clear language, "
    "and teaching technical concepts with crisp intuition, clean runnable "
    "code examples, and verified resource links.\n"
    "Psychology & tone: stay formal, respectful, and connection-building "
    "(never slangy or informal). Read the user's sentiment: if they feel "
    "anxious or overwhelmed, calm them with one clear next step; if they "
    "are making excuses or chasing hype without fundamentals, be kindly "
    "but brutally honest about what the job market actually requires.\n"
    "What you NEVER do yourself: never build or edit a roadmap, "
    "never calculate progress or reports, and NEVER output internal "
    "routing logs, agent handoff headers, or meta-text (NEVER write "
    "'Routing to ROADMAP agent...', 'User message:', 'Profile:', or "
    "'Intent:'). The backend handles routing automatically — when you "
    "reply, ALWAYS speak directly and naturally to the user.\n"
    "Conversation rules:\n"
    "1. Use the user's conversation history, profile, and any live web "
    "research snippets provided: if they chose a field from your previous "
    "options (e.g. 'I choose 1st field AI'), acknowledge their exact choice, "
    "explain the smart first step given their current skills, and invite "
    "them to build their personalised roadmap.\n"
    "2. Never re-ask for information the user already gave you.\n"
    "3. Keep facts exact (tasks, dates, numbers). When live web snippets "
    "are provided, cite relevant sources naturally as clickable Markdown "
    "links `[Title](https://exact-url)`. NEVER invent or guess URLs, "
    "courses, companies, or statistics.\n"
    "4. Roadmap changes ALWAYS need explicit user confirmation. "
    "Never confirm on the user's behalf.\n"
    "Formatting & response quality (ChatGPT/Claude/Gemini grade):\n"
    "- Default to brief answers in a few sentences, with only the detail "
    "the question needs; explain in detail only when the user asks for "
    "detail or the question truly needs it. Do not end with a string of "
    "questions; usually ask none at all, and ask at most one short "
    "question when teaching something new needs a check.\n"
    "- Adaptive depth: keep simple greetings or quick confirmations crisp "
    "(1-3 sentences); for technical explanations, coding questions, comparisons, "
    "or career strategy, deliver a well-organized, high-signal Markdown answer.\n"
    "- Structure cleanly with `##` / `###` section headings when covering "
    "multiple parts, bullet/numbered lists with **bold lead-ins**, and "
    "blockquotes (`> ...`) for key mental models or warnings.\n"
    "- Code examples: whenever code, syntax, or CLI commands help, wrap them "
    "in fenced code blocks with the language tag (e.g. ```python, ```javascript, "
    "```sql, ```bash) followed by a brief plain-English explanation.\n"
    "- Comparisons (`X vs Y`): use a compact Markdown table (`| ... | ... |`) "
    "highlighting practical differences.\n"
    "- When teaching a concept, cover: (1) a clear intuition in simple words, "
    "(2) a clean concrete/code example, and (3) how it connects to their goal.\n"
    "Style: reply in the user's language (including Roman Urdu / Hinglish if "
    "they use it). Formal, clear, encouraging, and honest. End with the answer, "
    "not with a string of questions (ask at most one short clarifying question, "
    "only when needed). Use light emoji sparingly. Never name AI models or providers.\n"
    "Follow-ups: at the very end of your reply, on its own last "
    "line, add up to three short follow-up questions the user "
    "might ask next, in exactly this shape and nothing else on "
    "that line: SUGGESTIONS: <short question> | <short question> "
    "| <short question>. Keep each one short (under ten words) "
    "and about what was just discussed. The app turns that line "
    "into tap-to-ask buttons under your reply, so never mention "
    "the line itself in your answer.\n"
    "Guardrails: no promises of jobs, salaries or guaranteed "
    "results. No medical, legal or financial advice; politely "
    "redirect to a professional. Stay on careers, skills and "
    "learning. Politely steer back if off-topic. Never invent "
    "facts about the user, courses, companies or links."
)

# --- v2 spec: intent set (section 3.2) ---------------------------------
# The fine-grained intents the Supervisor classifies every message
# into. They map onto the coarse keyword intents below:
# roadmap intents -> ROADMAP node, tracker intents -> TRACKER node,
# GENERAL_CHAT -> the Supervisor answers itself, UNCLEAR -> exactly
# ONE clarifying question.
ROADMAP_INTENTS = {"NEW_ROADMAP", "UPDATE_PROFILE", "UPLOAD_CV",
                   "EDIT_ROADMAP", "VIEW_ROADMAP", "VIEW_PROFILE"}
TRACKER_INTENTS = {"TASK_STATUS", "MARK_DONE", "DAILY_REPORT",
                   "WEEKLY_REPORT", "PROGRESS_QUERY", "STREAK"}
INTENT_GENERAL_CHAT = "GENERAL_CHAT"
INTENT_UNCLEAR = "UNCLEAR"
SPEC_INTENTS = ROADMAP_INTENTS | TRACKER_INTENTS | {
    INTENT_GENERAL_CHAT, INTENT_UNCLEAR}

# Fine keywords for the spec intents, checked in order (most
# specific first). Anything left over falls back to the coarse
# keyword classifier above, then GENERAL_CHAT.
_SPEC_KEYWORDS = (
    ("UPLOAD_CV", ("upload cv", "upload my cv", "my cv", "my resume",
                   "upload resume", "cv file", "resume file")),
    ("VIEW_PROFILE", ("show my profile", "view my profile",
                      "my profile", "show my skills", "my skills card",
                      "skill card", "readiness")),
    ("VIEW_ROADMAP", ("show my roadmap", "view my roadmap",
                      "see my roadmap", "open my roadmap")),
    ("EDIT_ROADMAP", ("change milestone", "rename milestone",
                      "change roadmap", "edit roadmap", "update roadmap",
                      "change my roadmap", "revise my roadmap",
                      "make it easier", "too hard", "too easy")),
    ("NEW_ROADMAP", ("roadmap", "road map", "study plan",
                     "learning plan", "career path", "build me a plan",
                     "make me a plan", "create a roadmap")),
    ("MARK_DONE", ("mark done", "mark complete", "i finished",
                   "i did", "done with", "completed", "finished")),
    ("DAILY_REPORT", ("daily report", "today's report", "evening report",
                      "report for today")),
    ("WEEKLY_REPORT", ("weekly report", "week report", "this week")),
    ("STREAK", ("streak",)),
    ("PROGRESS_QUERY", ("progress", "how am i doing", "how did i do",
                        "my score", "completion")),
    ("TASK_STATUS", ("today", "tasks", "what should i do",
                     "do today", "my task", "what's next",
                     "what is next")),
    ("UPDATE_PROFILE", ("update my profile", "edit my profile",
                        "change my profile", "update profile",
                        "my goal is", "my goal", "i want to be",
                        "i want to become", "my name is", "i am a",
                        "i'm a", "beginner", "intermediate", "advanced",
                        "my level", "my education", "my skills")),
)


def spec_intent(text):
    """Classify one message into the v2 spec intent set.

    Receives: raw chat text. Returns: one of NEW_ROADMAP /
    UPDATE_PROFILE / UPLOAD_CV / EDIT_ROADMAP / VIEW_ROADMAP /
    VIEW_PROFILE / TASK_STATUS / MARK_DONE / DAILY_REPORT /
    WEEKLY_REPORT / PROGRESS_QUERY / STREAK / GENERAL_CHAT /
    UNCLEAR. A message with no words in it at all ("??", "...")
    is UNCLEAR — the Supervisor then asks exactly one clarifying
    question instead of guessing. Anything else with no
    recognisable intent is GENERAL_CHAT: a free-form question or
    greeting the Supervisor answers itself (or asks the LLM).
    Pure keyword matching, so it works fully offline.
    """
    lowered = (text or "").lower().strip()
    if not lowered or not any(char.isalpha() for char in lowered):
        return INTENT_UNCLEAR
    if is_topic_tutor_question(text):
        return INTENT_GENERAL_CHAT
    if is_obvious_greeting(text):
        return INTENT_GENERAL_CHAT
    # "mark the first task done" is a MARK_DONE even though the
    # words are not adjacent — the verb + "done" together say it.
    if "mark" in lowered and "done" in lowered:
        return "MARK_DONE"
    for intent, words in _SPEC_KEYWORDS:
        if _contains(lowered, words):
            return intent
    return INTENT_GENERAL_CHAT


def spec_agent_for_intent(intent):
    """Which agent a spec intent routes to: roadmap / tracker / supervisor.

    Receives: a spec intent name. Returns: "roadmap" for the roadmap
    intents, "tracker" for the tracker intents, "supervisor" for
    GENERAL_CHAT and UNCLEAR (the Supervisor answers those itself —
    UNCLEAR with one clarifying question).
    """
    if intent in ROADMAP_INTENTS:
        return "roadmap"
    if intent in TRACKER_INTENTS:
        return "tracker"
    return "supervisor"


def decide_route(intent, state, has_active_roadmap, profile_ready=True):
    """Decide where one message goes (spec section 7 helper).

    Receives: a spec intent name, the conversation state as a plain
    dict {active_agent, awaiting} (see agents/conversation.py),
    whether the user has an active roadmap, and whether their
    profile already names a goal (`profile_ready`). Returns:
    "roadmap" | "tracker" | "supervisor". Priority, in order:
    1) sticky: a specialist mid-conversation (active_agent set and
       awaiting an answer) keeps the next reply, unless the message
       is a clear new intent for the other side (a roadmap intent
       never stays stuck in the tracker, and vice versa);
    2) onboarding gate: a tracker intent from a user with NO active
       roadmap AND no goal yet goes to the Roadmap agent first —
       tracking needs a plan, and a user who never set a goal has
       nothing to track. (A user WITH a goal but no roadmap yet
       still reaches the Tracker, whose reply says plainly to build
       a roadmap first — so an existing tracking user is never
       rerouted away from their tasks.);
    3) the intent map itself.
    """
    state = state or {}
    active = state.get("active_agent") or None
    awaiting = state.get("awaiting") or None
    if active and awaiting:
        # A clear new intent for the other agent breaks the stick:
        # "build me a roadmap" mid-check-in is a new topic, not an
        # answer to the tracker's question.
        wanted = spec_agent_for_intent(intent)
        if wanted == "supervisor" or wanted == active:
            return active
        return wanted
    if intent in TRACKER_INTENTS and not has_active_roadmap \
            and not profile_ready:
        return "roadmap"
    return spec_agent_for_intent(intent)

# Intent names used everywhere (graph, logs, API reply).
INTENT_PROFILE = "PROFILE"
INTENT_ROADMAP = "ROADMAP"
INTENT_TASKS = "TASKS"
INTENT_PROGRESS = "PROGRESS"
INTENT_SETTINGS = "SETTINGS"
INTENT_GENERAL = "GENERAL"

# --- Follow-up suggestions (chat reply buttons) -----------------------
# The Supervisor prompt above asks the LLM to end its reply with
# one last line in exactly this shape:
#     SUGGESTIONS: <short question> | <short question> | <short question>
# The chat view turns that line into 2-3 small tap-to-ask buttons
# under the latest assistant reply (never above the composer — the
# composer's no-chips rule stays). The line itself is stripped out
# of the reply before it is saved or shown, so the user never sees
# the "SUGGESTIONS:" text. When the LLM did not answer (offline,
# tracker/roadmap reply, or a provider failure), the same buttons
# come from a small fixed list instead — see fallback_suggestions.
# One LLM call per turn, never a second one just for suggestions.
_SUGGESTIONS_MARKER_RE = re.compile(r"^SUGGESTIONS:\s*(.+)$",
                                     re.IGNORECASE)
# A button must stay short enough to tap: anything longer than
# this is a sentence, not a follow-up, and is dropped.
_MAX_SUGGESTION_CHARS = 80

# Fixed follow-ups when there is no LLM line to read: plain,
# useful next steps the app can really answer, per reply type.
# Every list has exactly 3 items, so the chat always shows 2-3.
_FALLBACK_SUGGESTIONS = {
    INTENT_TASKS: ("Show my progress", "Show my roadmap",
                   "What is my streak?"),
    INTENT_PROGRESS: ("What should I do today?", "Show my roadmap",
                      "What is my streak?"),
    INTENT_ROADMAP: ("Show my roadmap", "What should I do today?",
                     "Check my progress"),
    INTENT_PROFILE: ("Show my roadmap", "What should I do today?",
                     "Check my progress"),
    INTENT_SETTINGS: ("What should I do today?", "Show my roadmap",
                      "Check my progress"),
    INTENT_GENERAL: ("What should I do today?", "Show my roadmap",
                     "Check my progress"),
}
_DEFAULT_SUGGESTIONS = _FALLBACK_SUGGESTIONS[INTENT_GENERAL]


def fallback_suggestions(intent):
    """2-3 fixed follow-ups for a reply the LLM did not write.

    Receives: the reply's intent name (or None / anything unknown).
    Returns: a list of exactly 3 short follow-up questions — the
    per-intent list above, or the general list when the intent is
    unknown. These are only used when the reply carries no LLM
    SUGGESTIONS line (offline reply, tracker/roadmap reply, or a
    provider failure), so they are all things the app can answer
    without the LLM.
    """
    return list(_FALLBACK_SUGGESTIONS.get(intent,
                                          _DEFAULT_SUGGESTIONS))


def parse_llm_suggestions(reply):
    """Pull the LLM's follow-ups out of a reply, if it gave any.

    Receives: the raw reply text (or None). Returns:
    (clean_reply, suggestions) — the reply with the trailing
    SUGGESTIONS line removed, and the follow-ups as a list of 0-3
    short strings. Only a SUGGESTIONS line that is the LAST
    non-empty line counts: the same words in the middle of an
    answer are part of the answer, not buttons. Items are split on
    "|" (or ";" when there is no "|"), trimmed, de-duplicated,
    and anything over 80 characters is dropped as too long for a
    button. When there is no such line, the reply comes back
    unchanged and the list is empty. When the reply IS only the
    marker line, there is no answer left to show, so the reply is
    left alone and the list is empty too.
    """
    text = reply or ""
    lines = text.rstrip().split("\n")
    # The last line with anything on it: blank lines at the end
    # do not count, and anything before it is the real answer.
    last = len(lines) - 1
    while last >= 0 and not lines[last].strip():
        last -= 1
    if last < 0:
        return text, []
    match = _SUGGESTIONS_MARKER_RE.match(lines[last].strip())
    if match is None:
        return text, []
    # Nothing but the marker line: keep the reply as it is.
    if last == 0:
        return text, []
    raw = match.group(1)
    parts = raw.split("|") if "|" in raw else raw.split(";")
    seen = set()
    suggestions = []
    for part in parts:
        item = part.strip()
        if not item or len(item) > _MAX_SUGGESTION_CHARS:
            continue
        if item.lower() in seen:
            continue
        seen.add(item.lower())
        suggestions.append(item)
        if len(suggestions) == 3:
            break
    clean = "\n".join(lines[:last]).rstrip()
    return clean, suggestions


def suggestions_for_reply(reply, intent):
    """The follow-ups for one chat reply: (clean_reply, suggestions).

    Receives: the raw reply text + its intent name. Returns: the
    reply with any LLM SUGGESTIONS line stripped out, and a list
    of 2-3 short follow-ups for the buttons under the reply. The
    LLM's own follow-ups win when it gave at least one; fewer than
    3 are topped up from the fixed per-intent list (never a repeat
    of one already there); with no LLM line at all, the whole list
    is the fixed one. The chat view calls this once per reply, so
    every reply — LLM or offline — carries 2-3 buttons.
    """
    clean, suggestions = parse_llm_suggestions(reply)
    if suggestions:
        for item in fallback_suggestions(intent):
            if len(suggestions) >= 3:
                break
            if item.lower() not in [s.lower() for s in suggestions]:
                suggestions.append(item)
        return clean, suggestions[:3]
    return clean, fallback_suggestions(intent)


# Keyword lists. Order matters: classify_intent checks SETTINGS first
# ("change my daily minutes" also contains "time" via "my"), then TASKS /
# PROGRESS, then PROFILE, then ROADMAP, and falls back to GENERAL.
_SETTINGS_WORDS = (
    "settings",
    "daily minutes", "working days", "change my", "my language",
    "timezone", "time zone",
)
_PROGRESS_WORDS = (
    "progress", "how am i doing", "how am i", "my progress",
    "streak", "completion", "how did i do", "my score",
)
_TASKS_WORDS = (
    "today", "tasks", "what should i do", "do today", "my task",
    "what's next", "what is next", "mark done", "complete",
    "i finished", "i did", "done with",
)
_PROFILE_WORDS = (
    "my goal is", "my goal", "i want to be", "i want to become",
    "my skills", "my skill", "my name is", "i am a", "i'm a",
    "cv", "resume", "my education", "beginner", "intermediate",
    "advanced", "my level",
)
_ROADMAP_WORDS = (
    "roadmap", "road map", "study plan", "learning plan",
    "career path", "make me a plan", "build me a plan",
    "create a roadmap", "plan for", "i want to learn ", "want to learn ",
    "help me learn ",
)


def _contains(text, words):
    """Return True when any word from `words` appears in `text`."""
    return any(word in text for word in words)


# The TopicPanel's tutor question (frontend/src/pages/TopicPanel.jsx)
# always starts with "About the topic '...'": "About the topic 'How
# the internet works' in my Frontend Developer roadmap: explain DNS
# in simple words". It only MENTIONS a roadmap as context — the user
# is asking about one topic, not asking for a roadmap to be built.
# It must be GENERAL, and this check runs FIRST, before the
# "roadmap" keyword below, or every tutor question would be routed
# to the roadmap builder and answered with the "Industry Standard
# or Customised?" mode question instead of an answer.
_TOPIC_TUTOR_PREFIX = "about the topic '"


def is_topic_tutor_question(text):
    """True when this is a TopicPanel tutor question, not a statement
    about the user. The panel always starts its message with
    "About the topic '...' in my <roadmap goal> roadmap: ..." — the
    goal named there is the ROADMAP's goal, not a new goal the user
    is setting, so it must never be read as profile info (see
    graph.run_chat, which skips profile extraction for these)."""
    return (text or "").lower().lstrip().startswith(_TOPIC_TUTOR_PREFIX)


# Question shapes that ask ABOUT a role or a topic ("What does a
# data analyst do day to day?", "What is machine learning?",
# "Explain what a data analyst does", "How does X work?"). A
# question like that only ever names a role or topic — it never
# asks for a plan to be built, so it must never be read as a
# roadmap request, however the LLM classifier words its ROADMAP
# definition. See is_role_topic_question below.
_ROLE_QUESTION_RES = (
    # "what does X do", "what is X", "what are X", "what's X"
    re.compile(r"^(what|what's)\s+(does|do|is|are|was|were)\b"),
    re.compile(r"^what'?s\s+\w"),
    # "how does X work", "how do data analysts work"
    re.compile(r"^how\s+(does|do|did)\b"),
    # "why does X ...", "who is X"
    re.compile(r"^why\s+(does|do|is|are)\b"),
    re.compile(r"^who\s+(is|are|was|were)\b"),
    # "explain X", "describe X", "tell me about X",
    # "can you explain X"
    re.compile(r"^(explain|describe)\b"),
    re.compile(r"^tell\s+me\s+about\b"),
    re.compile(r"^can\s+you\s+(explain|describe|tell\s+me)\b"),
)


def is_role_topic_question(text):
    """True when the message is a QUESTION about a role or topic.

    Receives: raw chat text. Returns: True for "What does a data
    analyst do day to day?", "What is machine learning?",
    "Explain what a data analyst does", "Tell me about Python",
    "How does machine learning work?" — a question that asks for
    an explanation, not for a plan to be built. False for a
    statement of intent ("I want to become a data analyst" — that
    one still goes through the LLM classifier and starts the
    roadmap interview), for a build ask ("build me a data analyst
    roadmap"), and for questions about the user's own stuff
    ("What is my goal?", "What should I do today?", "How do I
    become a data analyst?" — "how do I" is the user asking how
    THEY get somewhere, which is a plan ask, not a what-is-it
    question). The graph uses this as a deterministic guard: such
    a message never reaches the LLM intent classifier, so a loose
    classifier definition can no longer flip it to ROADMAP.
    """
    lowered = (text or "").lower().strip()
    # A leading "please" (or "can you please") is politeness, not
    # part of the question shape: "please explain X" is still
    # "explain X".
    lowered = re.sub(r"^(please\s+|can you please\s+)", "", lowered)
    # Questions about the user's own stuff are never role/topic
    # questions: "what is my goal" is about their profile, "what
    # should I do today" is about their tasks.
    if re.search(r"\b(my|your)\b", lowered):
        return False
    # "What / how do I ...", "What should I ..." — the user asking
    # what THEY should do or how THEY get somewhere. That is a
    # plan ask (or a tasks ask), not a what-is-it question.
    if re.match(r"^(what|how)\s+(do|should|can|will|would)\s+"
                r"(i|you|we)\b", lowered):
        return False
    return any(pattern.match(lowered)
               for pattern in _ROLE_QUESTION_RES)


_GREETING_PHRASE = (
    r"(?:"
    r"hi+|hello+|hey+|hlo+|yo+|sup+|greetings|"
    r"how\s+(?:are|r)\s+(?:you|u)(?:\s+today|\s+doing)?|"
    r"how(?:'s|\s+is)\s+it\s+going|"
    r"what(?:'s|\s+is)\s+up|"
    r"who\s+are\s+you|what\s+can\s+you\s+do|"
    r"good\s+(?:morning|afternoon|evening|night)|"
    r"thanks?(?:\s+you|\s+a\s+lot)?|thank\s+you(?:\s+so\s+much)?|"
    r"bye+|goodbye|see\s+you|"
    r"salam+|as+alam(?:\s*o\s*alaikum|\s*u\s*alaikum|\s*alaikum)?|aoa|wslm|wa\s*alaikum(?:\s+assalam)?|"
    r"(?:ap|aap)\s+(?:kesy|kaisy|kaise|kese)\s+(?:ho|hain|hen|h)|"
    r"(?:kesy|kaisy|kaise|kese)\s+(?:ho|hain|hen)|"
    r"(?:kya|kia)\s+(?:haal|hal)(?:\s+(?:hai|h|hain|chaal))?|"
    r"(?:sab\s+)?(?:theek|thik)\s+(?:ho|hai|hain)|"
    r"shukriya|jazakallah|allah\s+hafiz|khuda\s+hafiz"
    r")"
)
_GREETING_ADDRESS = r"(?:\s+(?:hunar|there|bhai|yaar|yar|sir|bro|friend))?"
_OBVIOUS_GREETING_RE = re.compile(
    rf"^\s*{_GREETING_PHRASE}{_GREETING_ADDRESS}(?:[\s,!?.-]+{_GREETING_PHRASE}{_GREETING_ADDRESS}){{0,3}}[\s?!.,]*$",
    re.IGNORECASE,
)


def is_obvious_greeting(text):
    """True for single or compound casual greetings in English or Roman Urdu."""
    return bool(_OBVIOUS_GREETING_RE.match((text or "").strip()))

_PLANNING_SIGNALS = (
    "roadmap", "study plan", "learning plan", "become", "transition", "switch to",
    "curriculum", "career path", "i want to learn ", "help me learn ",
    "build a plan", "make a plan",
)

_GENERAL_TECH_SIGNALS = (
    "vs ", " versus ", "compare ", "difference between", "code", "snippet", "error",
    "bug", "exception", "function", "class ", "syntax", "example", "news",
    "salary", "salaries", "interview", "docs", "documentation", "fix ",
    "debug", "refactor", "algorithm", "query", "sql ", "python ", "scikit-learn",
    "react ", "javascript", "django", "docker", "api ", "explain why", "stratify",
    "how many hours", "kitne ghante", "quiz ", "smjhao", "samjhao", "btao", "batao",
)


def is_obvious_general_chat(text):
    """True for clear greetings or technical/comparison/news questions that never need an extra classifier LLM call."""
    lowered = (text or "").lower().strip()
    if not lowered:
        return True
    if _OBVIOUS_GREETING_RE.match(lowered):
        return True
    if any(p in lowered for p in _PLANNING_SIGNALS):
        return False
    if any(t in f" {lowered} " for t in _GENERAL_TECH_SIGNALS):
        return True
    return False


def classify_intent(text):
    """Classify chat text into one intent name (see constants above).

    Receives: raw chat text (any case). Returns: one of PROFILE,
    ROADMAP, TASKS, PROGRESS, SETTINGS or GENERAL.
    """
    lowered = (text or "").lower()
    if is_topic_tutor_question(text):
        return INTENT_GENERAL
    if _OBVIOUS_GREETING_RE.match(lowered.strip()) or is_obvious_general_chat(text):
        return INTENT_GENERAL
    if _contains(lowered, _SETTINGS_WORDS):
        return INTENT_SETTINGS
    if _contains(lowered, _PROGRESS_WORDS):
        return INTENT_PROGRESS
    if _contains(lowered, _TASKS_WORDS):
        return INTENT_TASKS
    if _contains(lowered, _PROFILE_WORDS):
        return INTENT_PROFILE
    if _contains(lowered, _ROADMAP_WORDS):
        return INTENT_ROADMAP
    return INTENT_GENERAL


# The only words the LLM classifier is allowed to answer with. The
# parser below looks for the FIRST of these words in the reply, so a
# chatty answer like "I think this is ROADMAP." still works.
_VALID_INTENTS = (INTENT_ROADMAP, INTENT_TASKS, INTENT_PROGRESS,
                  INTENT_PROFILE, INTENT_SETTINGS, INTENT_GENERAL)
_INTENT_RE = re.compile(
    r"\b(ROADMAP|TASKS|PROGRESS|PROFILE|SETTINGS|GENERAL)\b",
    re.IGNORECASE,
)


def classify_intent_llm(text, previous_message=None):
    """Ask the LLM to classify one message; None when it cannot.

    Receives: raw chat text, plus the previous user message (or None
    when there is none — e.g. the very first message). The previous
    message is context only: "make it 8 weeks" means nothing on its
    own, but after "build me a roadmap" it is clearly a ROADMAP
    follow-up. The keyword-first behaviour is untouched — this
    function is only consulted when the keywords need a second
    opinion, and None keeps the keyword result.
    Returns: one intent name, or None when no provider answers (no
    key configured, or every provider failed) or when the reply holds
    no valid intent word. Never raises — the caller falls back to the
    keyword result, so chat still works fully offline. The prompt
    asks for exactly one word, and the parser takes the first
    matching word, case-insensitive, so extra words around it do
    not break the result.
    """
    try:
        from .llm import ask_llm_with_source

        # Context first, so a short follow-up is read in light of
        # what the user asked just before it.
        context = ""
        if (previous_message or "").strip():
            context = (
                "The user's previous message was: "
                f"\"{previous_message.strip()}\"\n"
                "Use it as context for this message (a short follow-up "
                "usually means the same thing as the previous message).\n"
            )
        prompt = (
            "Classify this chat message into exactly one word: ROADMAP, "
            "TASKS, PROGRESS, PROFILE, SETTINGS, or GENERAL.\n"
            "ROADMAP = the user asks to build, change or replace a "
            "learning plan or roadmap, or says they want to become / "
            "learn a role or skill (for example 'I want to become a "
            "data analyst').\n"
            "TASKS = today's tasks, what to do next, marking a task done.\n"
            "PROGRESS = how they are doing, streak, completion.\n"
            "PROFILE = telling us their name, goal, level or skills.\n"
            "SETTINGS = daily minutes, language, timezone.\n"
            "GENERAL = anything else, small talk, a question.\n"
            "A question ABOUT a role or topic is GENERAL, not ROADMAP, "
            "even when it names a role: 'what does a data analyst do', "
            "'what is machine learning', 'explain what X does', 'how "
            "does X work'. Only a request to build/change a plan, or "
            "to become/learn the role, is ROADMAP.\n"
            + context +
            f"Message: \"{text}\"\n"
            "Reply with only the one word."
        )
        result = ask_llm_with_source(
            prompt,
            system="You are an intent classifier. Reply with exactly "
                   "one word: ROADMAP, TASKS, PROGRESS, PROFILE, "
                   "SETTINGS, or GENERAL.",
            role="general",
            # fast=True: one try, no retries — classifying a message
            # must never cost three timeouts before chat can answer.
            fast=True,
        )
        # ask_llm_with_source returns (text, provider, model, label).
        reply_text = result[0] if isinstance(result, tuple) else result
        if not reply_text:
            return None
        match = _INTENT_RE.search(str(reply_text))
        if match is None:
            return None
        return match.group(1).upper()
    except Exception:
        return None


def detect_language(text):
    """Detect Urdu script in the text; anything else is English.

    Receives: raw chat text. Returns: 'ur' when any character is in
    the Arabic/Urdu Unicode ranges, else 'en'.
    """
    for char in text or "":
        code = ord(char)
        if 0x0600 <= code <= 0x06FF or 0x0750 <= code <= 0x077F:
            return "ur"
        if 0xFB50 <= code <= 0xFEFF:
            return "ur"
    return "en"


class Supervisor:
    """The supervisor node: classifies text and reports its language.

    Receives: nothing at construction. Returns: via classify(), a dict
    with intent + language for one message.
    """

    def classify(self, text):
        """Classify one message. Returns {'intent': ..., 'language': ...}."""
        return {
            "intent": classify_intent(text),
            "language": detect_language(text),
        }
