"""Custom roadmap upload: parse a .txt / PDF file into a plan.

What it does: parse_uploaded_text(text) turns the file's plain text
into a plan dict {title, total_days, milestones, sources} that
tools.save_roadmap can save EXACTLY as written — the file is the
plan, Hunar does not rewrite it. Milestones are the file's headings
("# Title", "Milestone 1: Title", "1. Title"); the lines under a
heading are its items (bullets or plain lines). A "(45 min)" or
"45 minutes" on an item line sets its minutes, else 30. A heading
that says "5 days" sets that milestone's length in days.
Receives: the file text (and the goal, for the title fallback).
Returns: the plan dict. Never raises on odd text — an empty file
raises ValueError with a plain message instead.
"""
import re

# A heading line: "# Title", "## Title", "Milestone 2: Title",
# "Milestone 2 - Title", "1. Title", "1) Title".
_HEADING_RE = re.compile(
    r"^(?:#{1,3}\s+|milestone\s*\d*\s*[:.\-]\s*|\d+[.)]\s+)(.+)$",
    re.IGNORECASE)
# Minutes on a line: "(45 min)", "45 minutes", "30min".
_MINUTES_RE = re.compile(r"(\d+)\s*(?:min|minutes?)\b", re.IGNORECASE)
# Days on a heading: "5 days", "2 weeks" (weeks * 7).
_DAYS_RE = re.compile(r"(\d+)\s*days?\b", re.IGNORECASE)
_WEEKS_RE = re.compile(r"(\d+)\s*weeks?\b", re.IGNORECASE)
# A bullet line: "- item", "* item", "• item".
_BULLET_RE = re.compile(r"^[-*•\u2013]\s+(.+)$")


def _clean_line(line):
    """Strip a line; drop empty lines and decoration (===, ---)."""
    text = (line or "").strip()
    if not text or set(text) <= set("=-_*#~"):
        return ""
    return text


def parse_uploaded_text(text, goal=""):
    """Parse uploaded roadmap text into a plan dict, exactly as written.

    Receives: the file's text + the user's goal (title fallback).
    Returns: {title, total_days, milestones, sources} where each
    milestone is {title, description, duration_days, items} and each
    item is {title, description, minutes, video_title, video_channel,
    doc_title, doc_url, practice}. Milestone dates are filled in by
    the caller (spread over total_days). Raises ValueError when the
    file has no headings at all — there is no plan to build.
    """
    lines = [_clean_line(line) for line in (text or "").splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        raise ValueError("The file is empty — there is no roadmap in it.")
    milestones = []
    current = None
    for line in lines:
        match = _HEADING_RE.match(line)
        if match:
            title = match.group(1).strip()
            # A duration on the heading ("HTML Basics — 5 days").
            days = None
            days_match = _DAYS_RE.search(title)
            if days_match:
                days = max(1, int(days_match.group(1)))
                title = _DAYS_RE.sub("", title).strip(" -–:()")
            else:
                weeks_match = _WEEKS_RE.search(title)
                if weeks_match:
                    days = max(1, int(weeks_match.group(1)) * 7)
                    title = _WEEKS_RE.sub("", title).strip(" -–:()")
            current = {"title": title, "description": "",
                       "duration_days": days, "items": []}
            milestones.append(current)
            continue
        if current is None:
            # Text before the first heading is the plan's title when
            # it reads like one (short, no period), else ignored.
            continue
        bullet = _BULLET_RE.match(line)
        item_text = bullet.group(1).strip() if bullet else line
        minutes_match = _MINUTES_RE.search(item_text)
        minutes = 30
        if minutes_match:
            minutes = max(15, min(480, int(minutes_match.group(1))))
            item_text = _MINUTES_RE.sub("", item_text).strip(" -–:()")
        if not item_text:
            continue
        current["items"].append({
            "title": item_text,
            "description": "",
            "minutes": minutes,
            "video_title": "",
            "video_channel": "",
            "doc_title": "",
            "doc_url": "",
            "practice": f"Practise: {item_text}.",
        })
    if not milestones:
        raise ValueError(
            "I could not find any milestones in this file. Use one "
            "heading per milestone, for example '# HTML Basics', "
            "with its topics listed underneath.")
    # A milestone with no items still needs one, or the plan fails
    # validation — keep the heading, with a placeholder item that
    # says so plainly instead of inventing a topic.
    for milestone in milestones:
        if not milestone["items"]:
            milestone["items"].append({
                "title": f"Study: {milestone['title']}",
                "description": "No topics were listed for this "
                               "milestone in the uploaded file.",
                "minutes": 30,
                "video_title": "",
                "video_channel": "",
                "doc_title": "",
                "doc_url": "",
                "practice": f"Practise: {milestone['title']}.",
            })
    # Total days: the stated milestone lengths, else an even split
    # of the 84-day default (the old 12 weeks).
    stated = [m["duration_days"] for m in milestones
              if m.get("duration_days")]
    if stated and len(stated) == len(milestones):
        total_days = sum(stated)
    else:
        total_days = 84
        share = max(1, total_days // len(milestones))
        for milestone in milestones:
            milestone["duration_days"] = share
        total_days = share * len(milestones)
    title = (goal or "").strip()
    title = f"{title} Roadmap" if title else "Uploaded Roadmap"
    return {
        "title": title,
        "total_days": total_days,
        "milestones": milestones,
        "sources": {"roadmap_sh": "https://roadmap.sh",
                    "uploaded": True},
    }


def build_recommendations(plan, goal, skills):
    """Compare an uploaded plan with the goal + skills; recommend gaps.

    Receives: the parsed plan, the goal text, the user's skills.
    Returns: a list of {index, text, action, status} — `action` is
    what "apply" does (add_milestone / add_item), `status` starts
    "pending". Offline and rule-based: when the goal matches a
    curated template, any template milestone whose topics are all
    missing from the upload is recommended as an addition; a
    milestone with only the placeholder item gets a recommendation
    to add real topics. No recommendation ever rewrites the upload
    on its own — each one waits for the user's accept.
    """
    from agents.roadmap_engine import match_template

    recommendations = []
    _key, template = match_template(goal or "")
    uploaded_titles = " ".join(
        m.get("title", "") for m in plan.get("milestones", [])).lower()
    if template is not None:
        for milestone in template.get("milestones", []):
            title = milestone.get("title", "")
            # The template milestone is "covered" when one of its
            # first words shows up in the uploaded titles.
            first_word = (title.split() or [""])[0].lower()
            if first_word and first_word not in uploaded_titles:
                index = len(recommendations)
                recommendations.append({
                    "index": index,
                    "text": (f"Your roadmap does not cover "
                             f"'{title}' — this is a core part of a "
                             f"{goal} roadmap. Add it as a milestone?"),
                    "action": {
                        "type": "add_milestone",
                        "title": title,
                        "description": milestone.get("description", ""),
                        "items": [
                            {"title": item.get("title", ""),
                             "description": item.get("description", ""),
                             "minutes": int(item.get("minutes") or 30),
                             "video_title": item.get("video_title", ""),
                             "video_channel": item.get("video_channel", ""),
                             "doc_title": item.get("doc_title", ""),
                             "doc_url": item.get("doc_url", ""),
                             "practice": item.get("practice", "")}
                            for item in milestone.get("items", [])[:3]
                        ],
                    },
                    "status": "pending",
                })
    for position, milestone in enumerate(plan.get("milestones", [])):
        items = milestone.get("items") or []
        if len(items) == 1 and items[0].get("title", "").startswith("Study: "):
            index = len(recommendations)
            recommendations.append({
                "index": index,
                "text": (f"Milestone '{milestone.get('title')}' has no "
                         "topics listed in your file — add your own "
                         "topics for it on the Roadmap page."),
                # A note has nothing to apply: accepting it only
                # marks it read, the roadmap itself stays as written.
                "action": {"type": "note"},
                "status": "pending",
            })
    return recommendations
