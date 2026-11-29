"""Profile intake: read and update the user's profile from chat.

What it does: pulls goal / level / skills / name out of plain chat
text, merges them into Profile without ever overwriting a field the
user hand-edited (Profile.edited_fields), and asks the next missing
onboarding question when the profile is still incomplete.

This used to live in agents/portfolio.py (the old Portfolio agent).
The Portfolio agent is removed in the v2 3-agent spec: profile
building now belongs to the ROADMAP agent (spec section 4 — "also
owns the portfolio features"), so this helper lives here and the
roadmap node calls it. Nothing about the behaviour changed, only
the owner: the Roadmap agent now asks the onboarding questions
and offers to build the roadmap when the profile is complete.
Receives: a user (or user id) + chat text. Returns: a reply string.
"""
import re

from . import _models

# Words we recognise as skills when the user lists them in chat.
_KNOWN_SKILLS = (
    "python", "javascript", "html", "css", "react", "django", "sql",
    "excel", "figma", "git", "linux", "java", "typescript", "node",
    "pandas", "tableau", "power bi", "docker", "kubernetes", "aws",
    "photoshop", "ui design", "ux design", "data analysis",
)

# Role words we recognise as a career goal. Longer phrases first:
# "cyber security engineer" must be checked before "cyber security",
# or the shorter one would win and the goal would lose "engineer".
_KNOWN_GOALS = (
    "frontend developer", "front-end developer", "backend developer",
    "back-end developer", "full stack developer", "full-stack developer",
    "data analyst", "ui/ux designer", "ui designer", "ux designer",
    "devops engineer", "cloud architect", "web developer",
    "software developer", "software engineer", "data scientist",
    "mobile developer", "ai engineer", "ml engineer",
    "machine learning engineer", "cyber security engineer",
    "cybersecurity engineer", "cyber security", "cybersecurity",
)

_GOAL_ACRONYMS = {
    "ai": "AI", "ml": "ML", "ui": "UI", "ux": "UX", "ui/ux": "UI/UX",
    "devops": "DevOps", "sql": "SQL", "aws": "AWS",
}


def _format_goal_title(raw):
    words = []
    for tok in (raw or "").strip().split():
        low = tok.lower()
        if low in _GOAL_ACRONYMS:
            words.append(_GOAL_ACRONYMS[low])
        elif "-" in tok:
            words.append("-".join(_GOAL_ACRONYMS.get(p.lower(), p.capitalize()) for p in tok.split("-")))
        else:
            words.append(tok.capitalize())
    return " ".join(words)

# Onboarding order: ask for the first missing field in this list.
# Only ONE question per turn (spec: max 2-3 questions, never a form).
_ONBOARDING_FIELDS = ("full_name", "goal", "level", "skills")

_QUESTIONS_EN = {
    "full_name": "What is your full name?",
    "goal": "What is your career goal? For example: Frontend Developer, "
             "Data Analyst, or UI/UX Designer.",
    "level": "What is your current level — Beginner, Intermediate, "
             "or Advanced?",
    "skills": "What skills do you already have? For example: Python, "
              "HTML, Excel.",
}
_QUESTIONS_UR = {
    "full_name": "آپ کا پورا نام کیا ہے؟",
    "goal": "آپ کا کیریئر گول کیا ہے؟ مثلاً: Frontend Developer، "
            "Data Analyst، یا UI/UX Designer۔",
    "level": "آپ کا لیول کیا ہے — Beginner، Intermediate، یا Advanced؟",
    "skills": "آپ کے پاس پہلے سے کون سی سکلز ہیں؟ مثلاً: "
              "Python، HTML، Excel۔",
}


def extract_profile_fields(text):
    """Pull profile fields out of plain chat text.

    Receives: raw chat text. Returns: a dict with any of full_name,
    goal, level, skills that were found (missing keys were not found).
    """
    lowered = (text or "").lower()
    found = {}

    name = re.search(r"my name is ([A-Za-z][A-Za-z .'-]{1,60})", text or "",
                     re.IGNORECASE)
    if name:
        found["full_name"] = name.group(1).strip().title()

    for goal in _KNOWN_GOALS:
        if goal in lowered:
            found["goal"] = _format_goal_title(goal)
            break
    if "goal" not in found:
        # Handle short natural choices like "i choose 1st field ai" / "i pick ai/ml".
        if re.search(r"\b(?:choose|pick|select|go with)\b.*\b(?:ai/ml|ai)\b", lowered):
            found["goal"] = "AI Engineer"
    if "goal is" in lowered and "goal" not in found:
        tail = re.search(r"goal is (?:to be(?:come)? a |an |a )?(.+)",
                         text or "", re.IGNORECASE)
        if tail:
            found["goal"] = _format_goal_title(tail.group(1).strip().rstrip("."))

    for level in ("beginner", "intermediate", "advanced"):
        if level in lowered:
            found["level"] = level.title()
            break

    skills = [skill for skill in _KNOWN_SKILLS if skill in lowered]
    if skills:
        found["skills"] = [skill.title() for skill in skills]
    return found


def next_missing_field(profile):
    """Return the first onboarding field still missing, or None.

    Receives: a Profile row. Returns: a field name, or None when the
    profile has a name, goal, level and at least one skill.
    """
    if not (profile.full_name or "").strip():
        return "full_name"
    if not (profile.goal or "").strip():
        return "goal"
    if not (profile.level or "").strip():
        return "level"
    if not (profile.skills or []):
        return "skills"
    return None


def missing_required_fields(profile):
    """The onboarding fields still missing, in ask order.

    Receives: a Profile row. Returns: a list of field names (empty
    when the profile is complete). The Roadmap agent asks at most
    2-3 of these per turn — never the whole list at once.
    """
    missing = []
    if not (profile.full_name or "").strip():
        missing.append("full_name")
    if not (profile.goal or "").strip():
        missing.append("goal")
    if not (profile.level or "").strip():
        missing.append("level")
    if not (profile.skills or []):
        missing.append("skills")
    return missing


def merge_profile(user_id, fields, force_keys=None):
    """Merge extracted fields into Profile, keeping hand-edited non-empty fields.

    Receives: a user id, a dict of fields, and optional `force_keys` (set of
    field names the user explicitly stated in chat to update). An empty field
    is NEVER blocked by `edited_fields`, so a blank goal/name can never cause
    an infinite "Got it, saved. What is your career goal?" loop.
    """
    User = _models.get_user_model()
    user = User.objects.get(id=user_id)
    profile = _models.get_profile(user)
    edited = set(profile.edited_fields or [])
    forced = set(force_keys or ())
    changed = False
    for key, value in (fields or {}).items():
        current = getattr(profile, key, None)
        is_empty = (not current) if not isinstance(current, str) else (not current.strip())
        if key in edited and not is_empty and key not in forced:
            continue  # hand-edited non-empty value: keep unless explicitly updated
        if key == "skills" and isinstance(value, list):
            merged = list(profile.skills or [])
            for skill in value:
                if skill not in merged:
                    merged.append(skill)
            if merged != (profile.skills or []):
                profile.skills = merged
                changed = True
            continue
        if value and current != value:
            setattr(profile, key, value)
            changed = True
    if changed:
        profile.save()
    return profile


def handle_profile(user, text, language="en"):
    """Handle a PROFILE message: save what we learned, ask what's next.

    Receives: a User, chat text, language code. Returns: a reply string
    in the user's language (simple Urdu when language is 'ur').
    """
    questions = _QUESTIONS_UR if language == "ur" else _QUESTIONS_EN
    fields = extract_profile_fields(text)
    # Explicit user answers in handle_profile should always update the
    # mentioned fields (e.g. "AI Engineer", "i told you AI Engineer").
    profile = merge_profile(user.id, fields, force_keys=set(fields.keys()))
    missing = next_missing_field(profile)
    if missing is None:
        if fields:
            if language == "ur":
                return (
                    "شکریہ! آپ کی پروفائل اپ ڈیٹ ہو گئی — گول: "
                    f"{profile.goal}، لیول: {profile.level}۔ "
                    "کیا میں اب آپ کا روڈ میپ بنا دوں؟"
                )
            return (
                "Thanks! Your profile is updated — goal: "
                f"{profile.goal}, level: {profile.level}. "
                "Shall I build your roadmap now?"
            )
        # User asked "update my profile" with no new values yet: show current
        # profile clearly and ask what they want to change.
        skills_str = ", ".join(profile.skills or []) or "none listed"
        return (
            f"Sure — here's your current profile: Goal: {profile.goal}, "
            f"Level: {profile.level}, Skills: {skills_str}. "
            "Tell me what you'd like to update (for example: 'my goal is AI Engineer' or 'add Python, SQL')."
        )
    saved = ""
    if fields:
        if language == "ur":
            saved = "مل گیا، سیو کر لیا۔ "
        else:
            saved = "Got it, saved. "
    return saved + questions[missing]
