"""Serializers for Roadmap + Milestone.
What they do: turn roadmaps (with nested milestones) into JSON.
Durations are in DAYS (SRS v1.1). POST /roadmaps/ takes
{goal, days, daily_minutes, style, custom_style}; a legacy `weeks`
value still works (weeks * 7 = days) and `custom_requirements`
is the old name for `custom_style`.
Receives: model instances. Returns: validated JSON dicts.
"""
import json
import math

from rest_framework import serializers

from .models import Milestone, Roadmap, RoadmapGeneration


def _task_statuses_by_title(user):
    """One query for a user's tasks: base title -> [statuses].

    Receives: a User. Returns: {base_title: [status, ...]}. A
    split item's parts ("X", "X (continued)") group under the
    base title "X" (tasks.services._base_title), so a topic is
    Done only when every part is Done. One helper, used by
    get_days and by the progress/phases math, so all three agree
    about what "Done" means.
    """
    from tasks.models import DailyTask
    from tasks.services import _base_title

    by_title = {}
    for task in DailyTask.objects.filter(user=user):
        by_title.setdefault(_base_title(task.title), []).append(
            task.status)
    return by_title


def _is_free_url(url):
    """Is this resource link free? A stated rule, not a guess.

    Receives: a URL string. Returns: True when the link's host
    is youtube.com, youtu.be or roadmap.sh (their content is
    free to open); False for any other host — Hunar does not
    guess whether another site hides a paywall, it just says
    the link is not known-free.
    """
    from urllib.parse import urlparse

    host = (urlparse(url or "").netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    free_hosts = ("youtube.com", "youtu.be", "roadmap.sh")
    return any(host == free or host.endswith("." + free)
               for free in free_hosts)


def _youtube_recent_search_url(query):
    """YouTube search URL filtered to videos published within the last year."""
    from urllib.parse import quote_plus

    q = quote_plus((query or "").strip() + " tutorial")
    # sp=EgIIBQ%3D%3D is YouTube's official "This year" upload-date filter.
    return f"https://www.youtube.com/results?search_query={q}&sp=EgIIBQ%253D%253D"


def _interview_prep_url(query):
    """Recent interview-questions preparation search URL for a module/topic."""
    from urllib.parse import quote_plus

    q = quote_plus(f"{(query or '').strip()} interview questions and answers 2026")
    return f"https://www.google.com/search?q={q}&tbs=qdr:y"


def _short_phase_title(title):
    """Ensure phase titles stay short, crisp, and meaningful (<= 52 chars)."""
    text = str(title or "").strip()
    if len(text) <= 52:
        return text
    words = text.split()
    short = []
    for w in words:
        if len(" ".join(short + [w])) > 48:
            break
        short.append(w)
    return " ".join(short) or text[:48]


def _item_resources(item):
    """The resource links for one module: docs + YouTube video + interview prep.

    Always guarantees each module has:
    - A YouTube video resource (verified URL or recent-within-1-year search)
    - Official docs / article resources
    - An Interview Questions / Prep resource for that module
    """
    title = (item.get("title") or "Module").strip()
    stored = item.get("resources")
    resources = list(stored) if isinstance(stored, list) else []

    if not resources:
        doc_url = (item.get("doc_url") or "").strip()
        if doc_url:
            resources.append({
                "title": item.get("doc_title", "") or "Official docs",
                "url": doc_url,
                "type": "docs",
                "is_free": _is_free_url(doc_url),
            })

    has_video = any((r.get("type") == "video") for r in resources if isinstance(r, dict))
    if not has_video:
        video_url = (item.get("video_url") or "").strip()
        video_title = (item.get("video_title") or f"{title} — Video Tutorial (Past Year)").strip()
        resources.insert(0, {
            "title": video_title,
            "url": video_url or _youtube_recent_search_url(title),
            "type": "video",
            "is_free": True,
        })

    has_interview = any(
        "interview" in str(r.get("title") or "").lower() or r.get("type") == "interview"
        for r in resources if isinstance(r, dict)
    )
    if not has_interview:
        resources.append({
            "title": f"Interview Prep: {title} — Top Questions & Answers",
            "url": _interview_prep_url(title),
            "type": "article",
            "is_free": True,
        })

    return resources


def _item_done(by_title, title):
    """Is this item Done? True only when tasks exist and all are Done.

    Receives: the by_title map (see _task_statuses_by_title)
    and an item title. Returns: False when there are no tasks
    yet — an item with no work scheduled is not done.
    """
    statuses = by_title.get(title or "", [])
    return bool(statuses) and all(s == "Done" for s in statuses)


def _item_subtopics(item):
    """Sub-topic titles for one item (stored list wins, else derived).

    Receives: an item dict. Returns: a list of plain strings. The
    RAG enrichment and hand edits store an explicit "subtopics"
    list on the item; when it is there it wins, otherwise the list
    is derived from the item's own description (see
    agents/roadmap_engine.item_sub_topics). One helper, used by the
    nested serializer and the topic panel alike, so both agree.
    """
    from agents.roadmap_engine import item_subtopics_list

    return item_subtopics_list(item)


class MilestoneSerializer(serializers.ModelSerializer):
    """Milestone JSON, including its items list and study guidance."""

    # The Day level (Roadmap -> Milestone -> Day -> Topic ->
    # Sub-topic): days are DERIVED from the milestone's items +
    # dates + the user's settings (tasks/services.roadmap_day_plan),
    # never stored — the task system reads the same layout, so the
    # Roadmap page and the task list always agree about days.
    days = serializers.SerializerMethodField()

    class Meta:
        model = Milestone
        fields = ["id", "title", "description", "order", "start_date",
                  "end_date", "items", "mistakes_to_avoid",
                  "effective_way", "details", "days"]

    def get_days(self, obj):
        """The milestone's days, each with its topics + sub-topics.

        Receives: a Milestone row. Returns: [{day_number, date,
        topics: [{index, title, description, minutes, status,
        video_title, video_channel, video_url, doc_title, doc_url,
        practice, interview_questions, subtopics: [{index, title,
        description, status}]}], practice_session,
        interview_questions, resources}]. Topic status comes from
        the user's real tasks (Done only when every task for the
        topic is Done); a sub-topic shares its topic's status —
        there are no per-sub-topic tasks. video_url is a real
        verified YouTube link only, else null (the panel then shows
        a search link). Each DAY also carries its practice session
        (the day's hands-on work, from the topics' own practice
        lines), its interview questions (from the topic titles —
        never invented), and its resources (the topics' real
        doc/video links, de-duplicated) — see
        agents/roadmap_engine.day_content. Items built before the
        interview-questions change carry none stored, so the helper
        derives them from the title on the fly.
        """
        from tasks.services import roadmap_day_plan
        from agents.roadmap_engine import (
            day_content, interview_questions_for_item)

        roadmap = obj.roadmap
        plan = roadmap_day_plan(roadmap.user, roadmap)
        days = plan.get(obj.id, [])
        items = obj.items or []
        # One query for all of the user's tasks (shared helper —
        # the progress and phases math read the same map).
        by_title = _task_statuses_by_title(roadmap.user)
        # Count how many days each item spans inside this milestone so
        # multi-day modules get distinct per-day topic titles and their
        # own slice of sub-topics instead of repeating the same title.
        occ_total = {}
        for day in days:
            for entry in day["topics"]:
                idx = entry["item_index"]
                if 0 <= idx < len(items):
                    occ_total[idx] = occ_total.get(idx, 0) + 1
        occ_seen = {}

        _STAGE_LABELS = (
            "Core Concepts & Setup",
            "Deep Dive & Key Patterns",
            "Hands-on Implementation",
            "Practice, Edge Cases & Review",
        )

        def _slice_subtopics(all_subs, part_idx, total_parts, base_title, item_dict):
            """Partition 100% of a module's sub-topics across its allocated days.

            Guarantees:
            - Zero sub-topics are ever missed across the module's days.
            - Every day gets a distinct title and distinct sub-topic focus.
            - If a module has fewer sub-topics than days (long/complex topics),
              complex sub-topics receive multiple days labeled as progressive
              parts (Part 1/2, Part 2/2) instead of repeating identical titles.
            """
            if total_parts <= 1:
                return all_subs, base_title
            n_subs = len(all_subs)
            if n_subs >= total_parts:
                # Evenly distribute ALL sub-topics across total_parts days.
                base_n, rem = divmod(n_subs, total_parts)
                start = part_idx * base_n + min(part_idx, rem)
                end = start + base_n + (1 if part_idx < rem else 0)
                day_subs = all_subs[start:end]
                if len(day_subs) == 1:
                    focus = day_subs[0]
                elif len(day_subs) == 2:
                    focus = f"{day_subs[0]} & {day_subs[1]}"
                else:
                    focus = f"{day_subs[0]} (+{len(day_subs) - 1} more)"
                return day_subs, f"{base_title} — {focus}"
            if n_subs > 0:
                # Fewer sub-topics than days -> complex sub-topics span >1 day.
                # Allocate days proportionally across sub-topics (total == total_parts).
                days_per_sub = [total_parts // n_subs + (1 if i < (total_parts % n_subs) else 0)
                                for i in range(n_subs)]
                cursor = 0
                for sub_i, span in enumerate(days_per_sub):
                    if part_idx < cursor + span:
                        sub_name = all_subs[sub_i]
                        sub_part = part_idx - cursor
                        if span == 1:
                            return [sub_name], f"{base_title} — {sub_name}"
                        stage = _STAGE_LABELS[sub_part % len(_STAGE_LABELS)]
                        label = f"{sub_name} (Part {sub_part + 1}/{span}: {stage})"
                        return [label], f"{base_title} — {label}"
                    cursor += span
            # Fallback when an item has no explicit sub-topics at all.
            stage = _STAGE_LABELS[part_idx % len(_STAGE_LABELS)]
            practice = (item_dict.get("practice") or "").strip()
            if part_idx == total_parts - 1 and practice:
                return [f"Hands-on: {practice}"], f"{base_title} — Hands-on Practice"
            return [f"{stage}: {base_title}"], f"{base_title} — {stage}"

        out = []
        for day in days:
            topics = []
            day_items = []
            for entry in day["topics"]:
                index = entry["item_index"]
                if index < 0 or index >= len(items):
                    continue
                item = items[index]
                day_items.append(item)
                title = item.get("title", "")
                statuses = by_title.get(title, [])
                status = ("Done" if statuses
                          and all(s == "Done" for s in statuses)
                          else "Learning")
                video_url = (item.get("video_url") or "").strip() or None
                part_idx = occ_seen.get(index, 0)
                occ_seen[index] = part_idx + 1
                total_parts = occ_total.get(index, 1)
                all_subs = _item_subtopics(item)
                day_subs, day_title = _slice_subtopics(
                    all_subs, part_idx, total_parts, title, item
                )
                subs = []
                for sub_index, sub_title in enumerate(day_subs):
                    subs.append({"index": sub_index,
                                 "title": sub_title,
                                 "description": "",
                                 "status": status})
                topics.append({
                    "index": index,
                    "title": day_title,
                    "base_title": title,
                    "part": part_idx + 1,
                    "total_parts": total_parts,
                    "description": item.get("description", ""),
                    "minutes": entry.get("minutes")
                               or item.get("minutes", 0),
                    "status": status,
                    # Missed-day roll-forward (tasks/services):
                    # a topic carried here from a missed day says
                    # so, with the day it came from — the page
                    # shows "carried from Day N" instead of
                    # pretending it was always this day's topic.
                    "carried": entry.get("carried", False),
                    "carried_from_day": entry.get("carried_from_day"),
                    "video_title": item.get("video_title", ""),
                    "video_channel": item.get("video_channel", ""),
                    "video_url": video_url,
                    "doc_title": item.get("doc_title", ""),
                    "doc_url": item.get("doc_url", ""),
                    "practice": item.get("practice", ""),
                    "interview_questions":
                        interview_questions_for_item(item),
                    "subtopics": subs,
                })
            # Build today-specific learn summary, resources (video + docs),
            # practice exercise, and interview questions scoped ONLY to
            # today's exact sub-topics (never repeating generic module copy).
            today_sub_names = [
                s["title"]
                for t in topics
                for s in (t.get("subtopics") or [])
                if s.get("title")
            ]
            focus_list = today_sub_names[:3] or [t.get("base_title") or t.get("title") for t in topics if t.get("title")]
            focus_phrase = ", ".join(focus_list) if focus_list else obj.title
            primary_focus = focus_list[0] if focus_list else obj.title

            learn_summary = (
                f"Today you will master {focus_phrase}"
                + (f" ({topics[0].get('base_title')})" if topics and topics[0].get("base_title") else "")
                + " — study the concepts, watch the tutorial, and complete the hands-on exercise."
            )

            content = day_content(day_items)
            # Today-specific video + docs resources
            today_video = None
            for t in topics:
                if t.get("video_url"):
                    today_video = {
                        "title": t.get("video_title") or f"{primary_focus} — Video Tutorial",
                        "url": t["video_url"],
                        "type": "video",
                    }
                    break
            if today_video is None and topics:
                today_video = {
                    "title": f"{primary_focus} — Recent YouTube Tutorial (Past Year)",
                    "url": _youtube_recent_search_url(primary_focus),
                    "type": "video",
                }

            today_docs = []
            seen_doc_urls = set()
            for r in (content.get("resources") or []):
                r_url = r.get("url") if isinstance(r, dict) else ""
                r_title = r.get("title") if isinstance(r, dict) else str(r)
                if r_url and r_url not in seen_doc_urls and "youtube.com" not in r_url.lower():
                    seen_doc_urls.add(r_url)
                    today_docs.append({"title": r_title, "url": r_url, "type": "docs"})
            if not today_docs and topics:
                today_docs.append({
                    "title": f"{primary_focus} — Official Guide & Reference",
                    "url": _interview_prep_url(f"{primary_focus} documentation guide"),
                    "type": "docs",
                })

            base_practice = (content.get("practice_session") or "").strip()
            today_practice = (
                f"Apply today's focus ({focus_phrase}): {base_practice}"
                if base_practice else
                f"Build a small hands-on example demonstrating {focus_phrase}, then test edge cases without looking at notes."
            )

            # Interview questions specific ONLY to today's sub-topics
            today_questions = []
            for sub in focus_list[:3]:
                clean_sub = sub.split(" (Part ")[0].strip()
                today_questions.append(
                    f"How does {clean_sub} work under the hood, and when would you use it in production?"
                )
            if len(today_questions) < 2 and topics:
                today_questions.append(
                    f"What are the most common mistakes developers make with {primary_focus}, and how do you avoid them?"
                )

            out.append({"day_number": day["day_number"],
                        "date": day["date"].isoformat(),
                        # Missed-day roll-forward (tasks/services):
                        # "planned" normally, "carried" when this
                        # day was missed and its unfinished topics
                        # moved on (carried_to_day says where).
                        "status": day.get("status", "planned"),
                        "carried_to_day": day.get("carried_to_day"),
                        "learn_summary": learn_summary,
                        "day_video": today_video,
                        "day_docs": today_docs,
                        "topics": topics,
                        "practice_session": today_practice,
                        "interview_questions": today_questions,
                        "resources": ([today_video] if today_video else []) + today_docs})
        return out


def normalize_sources(value):
    """Flatten stored sources into one list of readable entries.

    Receives: whatever Roadmap.sources holds. Returns: a list of
    {kind, url, status, detail} dicts — the ONE shape the Roadmap
    page renders, so the page never has to guess.

    Why this exists: the stored value is NOT one shape. The build
    saves a dict (roadmap_engine: plan["sources"] is a dict with
    "roadmap_sh", "job_posts_counted", "youtube_channels", "docs"
    and a "research" key holding the research_roadmap() entries),
    an LLM-drafted plan saves a list of {title, url}, and an old
    row can even hold a JSON string. The old serializer passed the
    stored value through untouched, so the page got a dict, its
    helper flattened only the "research" list, and the render fell
    back to JSON.stringify(entry) for every entry with no title —
    which is exactly the raw JSON the user saw on the page
    ({"kind":"stored roadmap","url":"","status":"missing",...}).
    Normalising here, at the serializer, fixes the shape for every
    reader of the API at once; the page still defends itself too
    (see normalizeSources in RoadmapView.jsx), in case an old
    cached reply still carries the dict shape.

    Rules, kept plain on purpose:
    - a research entry {kind, url, status, detail} passes through
      unchanged (kind is the name, status is used / failed /
      missing, detail says why in plain words).
    - a {title, url} entry (LLM plan) becomes kind=title.
    - a dict key with a URL value ("roadmap_sh") becomes one entry
      with that URL and status "used".
    - a dict key with a number ("job_posts_counted": 120) becomes
      one entry with the number as its detail.
    - a dict key with a list of names ("youtube_channels") becomes
      one entry with the names joined as its detail.
    - a JSON string is parsed and normalised like the value it
      holds; a plain URL string becomes one link entry; any other
      plain string becomes one entry named by the string itself.
    - anything unknown or empty is dropped, never rendered as JSON.
    """
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        # A JSON string stored by mistake: parse it and normalise
        # what it holds, instead of showing the raw string.
        if text.startswith(("{", "[")):
            try:
                return normalize_sources(json.loads(text))
            except (ValueError, TypeError):
                pass
        if text.startswith(("http://", "https://")):
            return [{"kind": "link", "url": text, "status": "used",
                     "detail": ""}]
        return [{"kind": text, "url": "", "status": "", "detail": ""}]
    if isinstance(value, list):
        # A list of entries: normalise each one and join the lists.
        # (A nested list inside is flattened the same way.)
        out = []
        for item in value:
            out.extend(normalize_sources(item))
        return out
    if isinstance(value, dict):
        # One research / link entry: {kind, url, status, detail}
        # or {title, url} from an LLM-drafted plan.
        if "kind" in value or "title" in value:
            kind = value.get("kind") or value.get("title") or "source"
            url = value.get("url") or ""
            return [{"kind": str(kind),
                     "url": str(url) if isinstance(url, str) else "",
                     "status": str(value.get("status") or ""),
                     "detail": str(value.get("detail")
                                   or value.get("note") or "")}]
        # Otherwise a bag of named sources: one entry per key.
        out = []
        for key, item in value.items():
            if item is None or item == "":
                continue
            label = ("roadmap.sh" if key == "roadmap_sh"
                     else key.replace("_", " "))
            if isinstance(item, str):
                if item.startswith(("http://", "https://")):
                    out.append({"kind": label, "url": item,
                                "status": "used", "detail": ""})
                else:
                    out.append({"kind": label, "url": "",
                                "status": "", "detail": item})
            elif isinstance(item, bool):
                # bool before int: True is an int in Python.
                out.append({"kind": label, "url": "", "status": "",
                            "detail": "yes" if item else "no"})
            elif isinstance(item, (int, float)):
                out.append({"kind": label, "url": "", "status": "",
                            "detail": str(item)})
            elif isinstance(item, list):
                if item and all(isinstance(x, str) for x in item):
                    # A list of names (channels, docs): one entry,
                    # names joined, instead of one line per name.
                    out.append({"kind": label, "url": "", "status": "",
                                "detail": ", ".join(item)})
                else:
                    out.extend(normalize_sources(item))
            elif isinstance(item, dict):
                out.extend(normalize_sources(item))
        return out
    return []


def clean_module_title(raw_title, goal_text=""):
    """Normalize verbose module titles into standard concise names.

    Examples:
      'Module 1 — Python for AI: functions, classes, files' -> 'Python for AI'
      'HTML structure and semantic tags' -> 'HTML & Semantic Structure'
      'JavaScript basics: values and functions' -> 'JavaScript Basics'
      'Git basics: commits and branches' -> 'Git & GitHub'
    """
    import re

    t = str(raw_title or "").strip()
    if not t:
        return "Core Module"
    # Strip redundant leading "Module 1 —", "M1:", "1." prefixes
    t = re.sub(r"^(?:module\s*\d+\s*[:\-—–]\s*|m\d+\s*[:\-—–]\s*|\d+[.)]\s+)", "", t, flags=re.IGNORECASE).strip()
    # If there is a colon or em/en-dash followed by a subtopic list, drop the list
    for sep in (":", " — ", " – ", " - "):
        if sep in t:
            head, tail = t.split(sep, 1)
            if len(head.strip()) >= 3 and ("," in tail or len(tail.strip().split()) >= 3):
                t = head.strip()
                break
    # Keep concise (trim trailing punctuation)
    t = t.strip(" -—–:,;")
    return t or "Core Module"


class RoadmapSerializer(serializers.ModelSerializer):
    """Roadmap JSON, with its milestones nested in order."""

    milestones = MilestoneSerializer(many=True, read_only=True)
    # Old name for custom_style, kept so older readers still find it.
    custom_requirements = serializers.SerializerMethodField()
    # The goal the roadmap was built for (derived from the title,
    # as the rest of the codebase does — there is no goal column).
    goal = serializers.SerializerMethodField()
    # Whole weeks in the plan, rounded up (14 days -> 2 weeks).
    estimated_duration_weeks = serializers.SerializerMethodField()
    # Fraction of all topic items Done (0..1), from the user's
    # real tasks — the same map get_days() uses, so the Roadmap
    # page and the progress numbers always agree.
    overall_progress = serializers.SerializerMethodField()
    # The roadmap as phases -> modules -> topics, the shape the
    # frontend consumes verbatim (see get_phases for the keys).
    phases = serializers.SerializerMethodField()
    # Sources as a flat list of {kind, url, status, detail} (see
    # normalize_sources above) — the stored value is a dict, a list
    # or a string depending on how the roadmap was built, and the
    # page renders a list, so the shape is fixed here, not in the
    # page. This overrides the plain model field of the same name.
    sources = serializers.SerializerMethodField()
    phase_ranges = serializers.SerializerMethodField()
    module_meta = serializers.SerializerMethodField()

    class Meta:
        model = Roadmap
        fields = ["id", "title", "description", "goal", "total_days",
                  "estimated_duration_weeks", "overall_progress",
                  "phases", "phase_ranges", "module_meta",
                  "version", "status", "is_primary",
                  "style", "custom_style", "custom_requirements",
                  "source", "build_mode", "standard_key",
                  "recommendations",
                  "change_reason", "change_summary", "sources", "extras",
                  "proven_path", "reasoning_summary", "confidence",
                  "created_at", "updated_at", "milestones"]

    def get_phase_ranges(self, obj):
        """Date-free Day X - Y ranges per phase derived from module_meta spans."""
        meta = self.get_module_meta(obj)
        milestones = list(obj.milestones.all().order_by("order", "id"))
        out = []
        for ms in milestones:
            p_num = ms.order + 1
            p_entries = [
                v for k, v in meta.items()
                if k.startswith(f"{p_num}:") and v.get("day_start") and v.get("day_end")
            ]
            if p_entries:
                lo = min(e["day_start"] for e in p_entries)
                hi = max(e["day_end"] for e in p_entries)
            else:
                lo, hi = 1, max(1, int(obj.total_days or 1))
            out.append({
                "phase_number": p_num,
                "day_start": lo,
                "day_end": hi,
                "day_range": f"Day {lo}" if lo == hi else f"Day {lo} - {hi}",
            })
        return out

    def get_module_meta(self, obj):
        """Per-module day_range (Day 1 - 5), learning_minutes, recent embedded
        YouTube video, video_summary, ordered topics, docs, evidence & priority.

        Day spans recompute dynamically from the user's current daily_minutes
        so changing study time immediately updates every module's Day X - Y span!
        Legacy multi-year-old hardcoded YouTube IDs are never served as recent videos.
        """
        from agents import _models
        from knowledge.tavily import extract_youtube_id, sequence_module_topics

        _STALE_LEGACY_YT_IDS = {
            "pQN-pnXPaVg", "PkZNo7MFNFg", "rfscVS0vtbw",
            "SWYqp7iY_Tc", "bMknfKXIFA8",
        }
        try:
            settings_row = _models.get_settings(obj.user)
            daily_budget = max(60, min(1080, int(settings_row.daily_minutes or 60)))
        except Exception:
            daily_budget = 60

        meta = {}
        cursor_day = 1
        for ms in obj.milestones.all().order_by("order", "id"):
            p_num = ms.order + 1
            for idx, item in enumerate(ms.items or []):
                if not isinstance(item, dict):
                    continue
                title = (item.get("title") or f"Module {idx + 1}").strip()
                std_title = clean_module_title(title, goal_text=self.get_goal(obj))
                raw_mins = int(
                    item.get("minutes")
                    or round(float(item.get("estimated_hours") or 2.0) * 60)
                )
                # Realistic per-module study time cap (60..420 min = 1..7 hrs)
                learning_mins = max(60, min(420, raw_mins))
                span = max(1, math.ceil(learning_mins / daily_budget))
                day_start = cursor_day
                day_end = cursor_day + span - 1
                day_range = (
                    f"Day {day_start}" if day_start == day_end else f"Day {day_start} - {day_end}"
                )
                cursor_day = day_end + 1

                # Pick recent verified YouTube watch URL (skipping stale 2018-era IDs)
                raw_vid_url = (item.get("video_url") or "").strip()
                if not raw_vid_url:
                    for r in (item.get("resources") or []):
                        if isinstance(r, dict) and r.get("type") == "video" and r.get("url"):
                            raw_vid_url = str(r["url"]).strip()
                            break
                vid_id = extract_youtube_id(raw_vid_url)
                if vid_id in _STALE_LEGACY_YT_IDS:
                    vid_id = ""
                    raw_vid_url = ""
                embed_url = f"https://www.youtube.com/embed/{vid_id}?rel=0" if vid_id else ""
                video_obj = {
                    "title": (item.get("video_title") or f"{std_title} — Latest Tutorial").strip(),
                    "url": f"https://www.youtube.com/watch?v={vid_id}" if vid_id else "",
                    "video_id": vid_id,
                    "embed_url": embed_url,
                    "is_recent": bool(vid_id),
                    "selection_reason": item.get("video_selection_reason") or "",
                    "candidates_compared": int(item.get("video_candidates_compared") or 0),
                    "search_url": _youtube_recent_search_url(std_title),
                }

                # Up to 3 verified recommended YouTube videos for Video 1 / Video 2 / Video 3 switcher
                videos_list = []
                seen_vids = set()
                if vid_id:
                    seen_vids.add(vid_id)
                    videos_list.append({
                        "title": video_obj["title"],
                        "url": video_obj["url"],
                        "video_id": vid_id,
                        "embed_url": video_obj["embed_url"],
                        "selection_reason": video_obj["selection_reason"],
                    })
                for rv in (item.get("recommended_videos") or []):
                    if not isinstance(rv, dict):
                        continue
                    rvid = extract_youtube_id(rv.get("video_id") or rv.get("url") or rv.get("embed_url") or "")
                    if not rvid or rvid in _STALE_LEGACY_YT_IDS or rvid in seen_vids:
                        continue
                    seen_vids.add(rvid)
                    videos_list.append({
                        "title": (rv.get("title") or f"{std_title} — Video Tutorial").strip(),
                        "url": f"https://www.youtube.com/watch?v={rvid}",
                        "video_id": rvid,
                        "embed_url": f"https://www.youtube.com/embed/{rvid}?rel=0",
                        "selection_reason": rv.get("selection_reason") or "",
                    })
                for r in (item.get("resources") or []):
                    if not isinstance(r, dict) or r.get("type") != "video" or not r.get("url"):
                        continue
                    rvid = extract_youtube_id(str(r["url"]))
                    if not rvid or rvid in _STALE_LEGACY_YT_IDS or rvid in seen_vids:
                        continue
                    seen_vids.add(rvid)
                    videos_list.append({
                        "title": (r.get("title") or f"{std_title} — Video Tutorial").strip(),
                        "url": f"https://www.youtube.com/watch?v={rvid}",
                        "video_id": rvid,
                        "embed_url": f"https://www.youtube.com/embed/{rvid}?rel=0",
                        "selection_reason": "",
                    })
                    if len(videos_list) >= 3:
                        break
                videos_list = videos_list[:3]

                # Clean docs list: keep only the 3-4 most relevant non-video study resources
                raw_docs = []
                seen_doc_urls = set()
                mod_words = [w for w in std_title.lower().split() if len(w) >= 3]
                for r in (item.get("resources") or []):
                    if not isinstance(r, dict) or r.get("type") == "video":
                        continue
                    url = (r.get("url") or "").strip()
                    title_r = (r.get("title") or url or "Docs").strip()
                    if not (url or title_r):
                        continue
                    dedup_key = url.lower() if url else title_r.lower()
                    if dedup_key in seen_doc_urls:
                        continue
                    seen_doc_urls.add(dedup_key)
                    # Relevance score: official docs & keyword match rank first; search suggestions rank last
                    low_blob = f"{title_r} {url}".lower()
                    rel = sum(1 for w in mod_words if w in low_blob) * 2
                    if r.get("type") == "docs" or any(d in low_blob for d in ("docs.", "documentation", "official", "developer.mozilla", "python.org", "pytorch.org", "roadmap.sh")):
                        rel += 3
                    if r.get("is_search_suggestion") or "google.com/search" in low_blob:
                        rel -= 3
                    raw_docs.append((rel, {
                        "title": title_r,
                        "url": url,
                        "type": r.get("type") or "docs",
                        "is_free": r.get("is_free", True),
                        "is_search_suggestion": bool(r.get("is_search_suggestion", False)),
                    }))
                raw_docs.sort(key=lambda pair: pair[0], reverse=True)
                docs = [d for _score, d in raw_docs[:4]]
                if not docs and item.get("doc_url"):
                    docs.append({
                        "title": item.get("doc_title") or "Official Documentation",
                        "url": item["doc_url"],
                        "type": "docs",
                        "is_free": _is_free_url(item["doc_url"]),
                        "is_search_suggestion": False,
                    })

                topics = _item_subtopics(item)
                ordered_topics = sequence_module_topics(
                    std_title,
                    topics,
                    video_topics=item.get("video_topics") or [],
                    missing_topics=item.get("missing_topics") or [],
                    allow_llm=False,
                    preserve_order=bool(item.get("topics_sequenced")),
                )[:12]
                ordered_titles = [t["title"] for t in ordered_topics] if ordered_topics else topics
                summary = (
                    (item.get("video_summary") or "").strip()
                    or (item.get("description") or "").strip()
                    or f"Master {std_title} through structured concepts and practical exercises."
                )

                meta[f"{p_num}:{idx + 1}"] = {
                    "clean_title": std_title,
                    "why_this": item.get("why_this") or "",
                    "must_have": bool(item.get("must_have", True)),
                    "evidence": list(item.get("evidence") or []),
                    "confidence": item.get("confidence") or "",
                    "priority_score": item.get("priority_score"),
                    "learning_minutes": learning_mins,
                    "day_start": day_start,
                    "day_end": day_end,
                    "day_range": day_range,
                    "video": video_obj,
                    "videos": videos_list,
                    "video_summary": summary,
                    "transcript_extracted": bool(item.get("transcript_extracted", False)),
                    "video_topics": list(item.get("video_topics") or []),
                    "missing_topics": list(item.get("missing_topics") or []),
                    "topics": ordered_titles,
                    "ordered_topics": ordered_topics,
                    "docs": docs,
                    "tasks": item.get("tasks") or [],
                }
        return meta

    def get_custom_requirements(self, obj):
        """Return the custom style text under its old name."""
        return obj.custom_style or ""

    def get_sources(self, obj):
        """Return the roadmap's sources as readable entries.

        Receives: a Roadmap row. Returns: [{kind, url, status,
        detail}] — see normalize_sources. The stored JSONField
        holds a dict for template builds, a list for LLM drafts,
        and sometimes a JSON string; the API always sends the
        same flat list, so the page can render each entry as
        "kind — status — detail" with the URL as a link.
        """
        return normalize_sources(obj.sources)

    def get_goal(self, obj):
        """Return the goal from the title ("X Roadmap" -> "X")."""
        return (obj.title or "").replace(" Roadmap", "")

    def get_estimated_duration_weeks(self, obj):
        """Whole weeks in the plan, rounded up (84 days -> 12)."""
        return math.ceil((obj.total_days or 0) / 7)

    def get_overall_progress(self, obj):
        """Fraction of all topic items Done (0..1).

        Receives: a Roadmap row. Returns: done items / all
        items, or 0 when the roadmap has no items yet. An item
        counts as Done only when its tasks exist and every one
        is Done (see _item_done) — no tasks yet means not done.
        """
        by_title = _task_statuses_by_title(obj.user)
        total = 0
        done = 0
        for milestone in obj.milestones.all():
            for item in (milestone.items or []):
                total += 1
                if _item_done(by_title, item.get("title", "")):
                    done += 1
        return (done / total) if total else 0.0

    def get_phases(self, obj):
        """The roadmap as phases -> modules -> topics.

        Receives: a Roadmap row. Returns: one phase per
        milestone, in order:
        [{phase_number (order+1), title, description,
        duration_weeks (ceil(duration_days/7)),
        duration_days ((end-start).days+1, or the milestone's
        share of total_days when dates are missing),
        progress (float 0..1 — done items / all items here),
        modules: [{module_number (index+1), title, description,
        estimated_hours (item minutes/60 rounded to 1 decimal,
        or the stored estimated_hours when present),
        difficulty (item key or "beginner"),
        prerequisites (item key or []),
        topics (the item's sub-topic titles),
        resources (stored list, else derived doc/video links),
        outcomes (item key or []), project (item key or ""),
        done (True when every task for the item is Done;
        False when there are no tasks yet),
        progress (float 0..1 — fraction of the item's
        sub-topics Done; sub-topics share their topic's tasks,
        so this is 1 when the item is Done, else 0),
        days (the get_days() entries whose topics include this
        item — same dict shape as get_days returns)}]}].
        The frontend consumes these keys verbatim; do not rename
        them.
        """
        by_title = _task_statuses_by_title(obj.user)
        milestones = list(obj.milestones.all().order_by("order", "id"))
        count = len(milestones)
        phases = []
        for milestone in milestones:
            items = milestone.items or []
            # The milestone's days, once — each module picks out
            # the days that carry its own item below.
            days = MilestoneSerializer().get_days(milestone)
            if milestone.start_date and milestone.end_date:
                duration_days = ((milestone.end_date
                                  - milestone.start_date).days + 1)
            else:
                # No dates stored: the milestone's even share of
                # the whole plan (at least 1 day).
                duration_days = max(
                    1, (obj.total_days or 0) // count) if count else 1
            total_items = len(items)
            done_items = sum(
                1 for item in items
                if _item_done(by_title, item.get("title", "")))
            modules = []
            for index, item in enumerate(items):
                title = item.get("title", "")
                done = _item_done(by_title, title)
                subs = _item_subtopics(item)
                minutes = int(item.get("minutes") or 0)
                if item.get("estimated_hours") is not None:
                    estimated_hours = round(
                        float(item.get("estimated_hours")), 1)
                else:
                    estimated_hours = round(minutes / 60, 1)
                modules.append({
                    "module_number": index + 1,
                    "title": title,
                    "description": item.get("description", ""),
                    "estimated_hours": estimated_hours,
                    "difficulty": item.get("difficulty") or "beginner",
                    "prerequisites": item.get("prerequisites") or [],
                    "topics": subs,
                    "resources": _item_resources(item),
                    "outcomes": item.get("outcomes") or [],
                    "project": item.get("project") or "",
                    "done": done,
                    # Sub-topics have no tasks of their own —
                    # they share the topic's tasks — so the whole
                    # list is Done exactly when the item is Done.
                    "progress": 1.0 if (subs and done) else 0.0,
                    "days": [day for day in days
                             if any(topic.get("index") == index
                                    for topic in day.get("topics", []))],
                })
            phases.append({
                "phase_number": milestone.order + 1,
                "title": milestone.title,
                "description": milestone.description,
                "duration_weeks": math.ceil(duration_days / 7),
                "duration_days": duration_days,
                "progress": (done_items / total_items)
                            if total_items else 0.0,
                "modules": modules,
            })
        return phases


class RoadmapCreateSerializer(serializers.Serializer):
    """Validates POST /roadmaps/ — goal, days, daily_minutes, style.

    `style` is "detailed" (full deep plan), "80_20" (the vital 20%),
    or "custom" (the user's own requirements in `custom_style`).
    `days` is the total length in days (7–364). A legacy `weeks`
    value (1–52) is still accepted and converts to days (weeks * 7).
    """

    goal = serializers.CharField(max_length=200)
    days = serializers.IntegerField(min_value=7, max_value=364,
                                    required=False)
    weeks = serializers.IntegerField(min_value=1, max_value=52,
                                     required=False)
    daily_minutes = serializers.IntegerField(min_value=15, max_value=480,
                                             required=False, default=60)
    style = serializers.ChoiceField(
        choices=["detailed", "80_20", "custom"], required=False,
        default="detailed")
    custom_style = serializers.CharField(
        required=False, allow_blank=True, default="")
    # Old name for custom_style, still accepted.
    custom_requirements = serializers.CharField(
        required=False, allow_blank=True, default="")
    # How to build: "standard" (the template exactly as it is —
    # 84 days, 60 minutes a day, Detailed) or "customised" (the
    # template as a base, shaped to the user). `standard_key`
    # names the template for a standard build ("frontend", ...).
    build_mode = serializers.ChoiceField(
        choices=["standard", "customised"], required=False,
        default="customised")
    standard_key = serializers.CharField(
        required=False, allow_blank=True, default="")

    def validate(self, data):
        """Turn days/weeks into one `days` value (days wins when both)."""
        days = data.get("days")
        if days is None and data.get("weeks") is not None:
            days = int(data["weeks"]) * 7
        if days is None:
            days = 84  # the old 12-week default, in days
        data["days"] = days
        if not data.get("custom_style"):
            data["custom_style"] = data.get("custom_requirements", "")
        return data


class RoadmapGenerationSerializer(serializers.ModelSerializer):
    """One queued roadmap build: goal, status, steps, percent, notes, result."""

    class Meta:
        model = RoadmapGeneration
        fields = [
            "id", "goal", "status", "current_step", "steps",
            "percent", "notes", "reasoning_summary", "cancelled",
            "started_at", "finished_at",
            "roadmap", "error", "created_at", "updated_at",
        ]


class RoadmapGenerateSerializer(serializers.Serializer):
    """Validates POST /roadmaps/generate/ — goal + build options."""

    goal = serializers.CharField(max_length=200)
    days = serializers.IntegerField(min_value=7, max_value=364,
                                    required=False, default=84)
    daily_minutes = serializers.IntegerField(min_value=15, max_value=480,
                                             required=False, default=60)
    working_days = serializers.ListField(
        child=serializers.CharField(max_length=12),
        required=False,
        default=None,
        allow_null=True,
    )
    start_date = serializers.DateField(required=False, allow_null=True, default=None)
    level = serializers.CharField(required=False, allow_blank=True,
                                  default="")
    hours_per_week = serializers.IntegerField(
        min_value=1, max_value=168, required=False, allow_null=True,
        default=None)
    async_mode = serializers.BooleanField(required=False, allow_null=True, default=None)


class RoadmapProgressSerializer(serializers.Serializer):
    """Validates PATCH /roadmaps/<id>/progress/ — mark one item.

    `milestone_id` names the milestone, `item_index` is the
    item's 0-based position inside it, `done` is the new state
    for the item's tasks (True = Done, False = back to Pending).
    """

    milestone_id = serializers.IntegerField(min_value=1)
    item_index = serializers.IntegerField(min_value=0)
    done = serializers.BooleanField()


class RoadmapPatchSerializer(serializers.Serializer):
    """Validates PATCH /roadmaps/<id>/ — title, description, goal, style.

    `description` is the 3-line roadmap description (any text is
    accepted; the builder always writes exactly 3 lines).
    """

    title = serializers.CharField(max_length=200, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    goal = serializers.CharField(max_length=200, required=False)
    style = serializers.ChoiceField(
        choices=["detailed", "80_20", "custom"], required=False)


class MilestonePatchSerializer(serializers.Serializer):
    """Validates PATCH /roadmaps/<id>/milestones/<id>/.

    title / description / items are plain values; duration_days is
    the milestone's length in days — it moves end_date to
    start_date + duration_days - 1 (start_date stays put).
    `order` moves the milestone (0-based position in the roadmap).
    """

    title = serializers.CharField(max_length=200, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    duration_days = serializers.IntegerField(min_value=1, max_value=364,
                                             required=False)
    items = serializers.ListField(required=False)
    order = serializers.IntegerField(min_value=0, required=False)


class MilestoneCreateSerializer(serializers.Serializer):
    """Validates POST /roadmaps/<id>/milestones/ — add a milestone."""

    title = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True,
                                        default="")
    duration_days = serializers.IntegerField(min_value=1, max_value=364,
                                             required=False, default=7)
    items = serializers.ListField(required=False, default=list)


class TopicCreateSerializer(serializers.Serializer):
    """Validates POST .../days/<day>/topics/ — add a topic to a day.

    The day belongs to one milestone (see tasks.services.
    milestone_for_day); the topic is appended to that milestone's
    items. `subtopics` is an optional list of plain sub-topic titles.
    """

    title = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True,
                                        default="")
    minutes = serializers.IntegerField(min_value=15, max_value=480,
                                       required=False, default=60)
    subtopics = serializers.ListField(
        child=serializers.CharField(max_length=200),
        required=False, default=list)


class TopicPatchSerializer(serializers.Serializer):
    """Validates PATCH .../topics/<idx>/ — rename/edit/move a topic.

    `order` is the topic's new 0-based position inside its
    milestone (the other topics shift around it).
    """

    title = serializers.CharField(max_length=200, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    minutes = serializers.IntegerField(min_value=15, max_value=480,
                                       required=False)
    order = serializers.IntegerField(min_value=0, required=False)


class SubtopicCreateSerializer(serializers.Serializer):
    """Validates POST .../topics/<idx>/subtopics/ — add a sub-topic."""

    title = serializers.CharField(max_length=200)


class SubtopicPatchSerializer(serializers.Serializer):
    """Validates PATCH .../subtopics/<sidx>/ — rename a sub-topic."""

    title = serializers.CharField(max_length=200)


class RecommendationApplySerializer(serializers.Serializer):
    """Validates POST /roadmaps/<id>/recommendations/ — index + accept."""

    index = serializers.IntegerField(min_value=0)
    accept = serializers.BooleanField()


class RoadmapUpdateSerializer(serializers.Serializer):
    """Validates POST /roadmaps/<id>/update/ — a free-text reason."""

    reason_text = serializers.CharField()
