"""Admin roadmap management (SRS §3.2.9): stored standard roadmaps.

What it does: the admin-only API behind the Admin Dashboard's
Roadmaps tab — list the stored templates, upload a new one from a
file, build one with the agent
(POST /admin/roadmaps/build/ — the Roadmap agent researches the
goal and stores the plan as a StandardRoadmap row), view / edit /
deactivate / delete one. Every route needs IsAdminRole (superuser,
or a user whose role is "Admin") — the SAME gate as the LLM
Providers tab this tab sits beside. Note the split: the older
admin_dashboard views (Users, Analytics, Logs, Settings) use
IsAdminUser (staff), while the provider tab and this tab use
IsAdminRole. That split is deliberate and is NOT refactored here.

The list shows every roadmap in the system: the stored templates
under "roadmaps", and every user's own Roadmap row under
"user_roadmaps" (newest first). An admin can now also edit a
USER roadmap's JSON and delete ANY roadmap from this page (see
AdminUserRoadmapDetailView below) — the standard templates keep
their own in-place PATCH (no versioning) and their vendored
delete protection. Migration 0010 deleted every vendored
StandardRoadmap row, and the vendored snapshot files in
backend/knowledge/roadmaps/ are NOT listed here any more: they
are reference data for enrichment and for customised builds of
template-less goals, not library entries. (Before this fix the
list re-added every vendored key with no stored row from
knowledge.retrieve.list_roadmaps(), so all 13 deleted rows still
showed as "Vendored • Active".)

Pagination rule (Nov 2026): the two sections paginate
SEPARATELY — 10 rows per page per section (?page=N for the
standard list, ?user_page=N for the user list), with "total"
(the combined filtered count) plus per-section totals and page
counts in the reply. The sections share one page ONLY in the
sense that one request returns both; they do NOT share one
slice. Why separate: the page's job is to show BOTH lists at
once, and combined paging would hide the user section behind a
long standard list — with the 13 seeded templates, page 1 would
be all standards and no user roadmap would be visible until
page 2 (the existing suite caught exactly this: the user-list
assertions failed on page 1). A section paginates once THAT
section passes 10. A page past the end is a graceful empty page
(200, that section empty, totals unchanged), never a 404.

Search rule: ?search= filters BOTH lists — by key, title or
keyword for the standard list, by title/goal or owner username
for the user list (verified in code, not assumed).

Delete rule for related data: deleting a USER roadmap dismisses
its Pending tasks (status "Pending" -> "Dismissed") and leaves
Done tasks alone as completed history — a task is never left
Pending pointing at a roadmap that no longer exists (its
milestone link is SET_NULL on delete, so an undismissed Pending
task would sit on Today with nothing behind it). Deleting a
STANDARD roadmap never touches user roadmaps built from it:
a built Roadmap holds a COPY of the template's content, and
only the key string (Roadmap.standard_key) still names it.

Rules:
- A stored template is a living definition: PATCH edits it in
  place (title / keywords / is_active / milestones) and bumps
  updated_at. There is no user-roadmap-style versioning here —
  and an edit never touches roadmaps users already built, because
  a built Roadmap holds a COPY of the template's content.
- DELETE hard-deletes ONLY admin-uploaded rows. A vendored row
  can only be deactivated (is_active=false), never deleted — the
  vendored files are the fallback library. Deleting a vendored
  key returns 400 and says so plainly.
- An upload reuses the existing file parser (roadmaps/upload.py
  parse_uploaded_text + profiles/views.py _extract_pdf_text) —
  there is no second parser. The parsed plan is checked with
  validate_plan before anything is saved, and a video_url is
  stored ONLY when the admin supplies a verified link — an upload
  never invents one (parsed items carry no video_url at all).
- Uploaded templates have no roadmap.sh refresh source (there is
  nothing to refresh FROM — the file was the source), so they are
  never refreshed; the admin re-uploads a new file to update one.
"""
import json
import re

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsUnlocked
from chat.models import AgentLog
from llm_providers.permissions import IsAdminRole
from roadmaps.models import Roadmap, StandardRoadmap

# Every view here needs all three: logged in, PIN-unlocked, admin role.
ADMIN_PERMISSIONS = [IsAuthenticated, IsUnlocked, IsAdminRole]

# A template key is a short slug: lowercase letters, digits, "-" "_".
_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
# The same 5 MB limit as the user roadmap upload.
_MAX_FILE_BYTES = 5 * 1024 * 1024
# One page of the combined admin list (see the module docstring:
# standard + user roadmaps paginate together, 10 per page).
_PAGE_SIZE = 10


def _parse_page(request, param="page"):
    """The ?page= / ?user_page= number: 1 when missing, bad, or < 1."""
    try:
        page = int(request.query_params.get(param) or 1)
    except (TypeError, ValueError):
        return 1
    return page if page >= 1 else 1


def _page_slice(rows, page):
    """One page (10 rows) of a filtered list, plus its counts.

    Receives: the full filtered list and the page number.
    Returns: (page_rows, total, total_pages) — a page past the
    end is an empty list, never an error.
    """
    import math

    total = len(rows)
    total_pages = max(1, math.ceil(total / _PAGE_SIZE))
    start = (page - 1) * _PAGE_SIZE
    return rows[start:start + _PAGE_SIZE], total, total_pages


def _clean_keywords(value):
    """Keywords from a form field: list, JSON list, or "a, b" string.

    Receives: anything the admin sent. Returns: a clean list of
    non-empty keyword strings, in order, duplicates dropped.
    """
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                value = json.loads(text)
            except ValueError:
                value = text.split(",")
        else:
            value = text.split(",")
    if not isinstance(value, list):
        return []
    cleaned = []
    for word in value:
        word = str(word or "").strip()
        if word and word.lower() not in {w.lower() for w in cleaned}:
            cleaned.append(word)
    return cleaned


def _as_bool(value):
    """A form/JSON value as a real bool ("false" is False)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value or "").strip().lower() in ("true", "1", "yes", "on")


def _count_topics(row):
    """How many items (topics) a stored row holds, across milestones."""
    total = 0
    for milestone in (row.milestones or []):
        if isinstance(milestone, dict):
            total += len(milestone.get("items") or [])
    return total


def _count_subtopics(row):
    """How many sub-topics a stored row holds (stored or derived).

    Receives: a stored row. Returns: the sub-topic count the
    learner would actually see — an item's stored list when it
    has one, else the list derived from its own description
    (agents.roadmap_engine.item_subtopics_list, the same helper
    the Roadmap page uses). A database/helper failure reads as
    the stored-only count, never an error.
    """
    try:
        from agents.roadmap_engine import item_subtopics_list
    except Exception:
        item_subtopics_list = None
    total = 0
    for milestone in (row.milestones or []):
        if not isinstance(milestone, dict):
            continue
        for item in milestone.get("items") or []:
            if not isinstance(item, dict):
                continue
            if item_subtopics_list is not None:
                total += len(item_subtopics_list(item))
            else:
                subs = item.get("subtopics")
                total += len(subs) if isinstance(subs, list) else 0
    return total


def _usage(key):
    """How many user roadmaps were built from this template key."""
    return Roadmap.objects.filter(standard_key=key).count()


def _summary(row):
    """The list-card shape: no milestone detail, counts included."""
    return {
        "kind": "standard",
        "key": row.key,
        "title": row.title,
        "keywords": list(row.keywords or []),
        "source": row.source,
        "is_active": row.is_active,
        "topics": _count_topics(row),
        "subtopics": _count_subtopics(row),
        "usage": _usage(row.key),
        "uploaded_by": (row.uploaded_by.username
                        if row.uploaded_by else None),
        "original_filename": row.original_filename or "",
        "updated_at": (row.updated_at.isoformat()
                       if row.updated_at else None),
    }


def _user_summary(row):
    """One user's own roadmap, for the admin list's user section.

    Receives: a Roadmap row (a real user's plan, not a template).
    Returns: the read-only card shape — owner, title (which IS the
    goal: a user roadmap has no separate goal field), version,
    status, length in days, and when it was created. "kind" is
    "user" so the frontend can label it apart from the standard
    templates, which carry "kind": "standard".
    """
    return {
        "kind": "user",
        "id": row.id,
        "owner": row.user.username if row.user else None,
        "title": row.title,
        "goal": row.title,
        "version": row.version,
        "status": row.status,
        "total_days": row.total_days,
        "created_at": (row.created_at.isoformat()
                       if row.created_at else None),
    }


def _detail(row):
    """The full stored template: summary + milestones + sources."""
    data = _summary(row)
    data["milestones"] = row.milestones or []
    data["sources"] = row.sources or {}
    return data


def _clean_milestones(milestones):
    """Milestones from a PATCH body, normalised to stored shape.

    Receives: the raw list. Returns: milestones in
    curated-template shape, with plain defaults filled in
    (minutes 30, empty strings) and any video_url that is not a
    real http(s) link dropped to "" — an edit never stores a
    made-up or relative video link. Unknown keys are dropped, so
    a stray field cannot smuggle junk into the stored template.
    """
    cleaned = []
    for milestone in milestones or []:
        if not isinstance(milestone, dict):
            continue
        items = []
        for item in milestone.get("items") or []:
            if not isinstance(item, dict):
                continue
            try:
                minutes = int(item.get("minutes") or 0)
            except (TypeError, ValueError):
                minutes = 0
            video_url = str(item.get("video_url") or "").strip()
            if not (video_url.startswith("http://")
                    or video_url.startswith("https://")):
                video_url = ""
            clean = {
                "title": str(item.get("title") or "").strip(),
                "description": str(item.get("description") or ""),
                "minutes": minutes if minutes > 0 else 30,
                "video_title": str(item.get("video_title") or ""),
                "video_channel": str(item.get("video_channel") or ""),
                "video_url": video_url,
                "doc_title": str(item.get("doc_title") or ""),
                "doc_url": str(item.get("doc_url") or ""),
                "practice": str(item.get("practice") or ""),
            }
            subs = item.get("subtopics")
            if isinstance(subs, list):
                clean["subtopics"] = [
                    str(sub).strip() for sub in subs
                    if str(sub or "").strip()]
            # Interview questions ride along when present (set at
            # build time by the engine, or by the LLM draft); the
            # template reader keeps them too (see
            # agents/roadmap_engine._stored_row_to_template), so a
            # stored row never loses its day content on a round trip.
            questions = item.get("interview_questions")
            if isinstance(questions, list):
                clean["interview_questions"] = [
                    str(q).strip() for q in questions
                    if str(q or "").strip()]
            items.append(clean)
        cleaned.append({
            "title": str(milestone.get("title") or "").strip()
                     or "Milestone",
            "description": str(milestone.get("description") or ""),
            "items": items,
        })
    return cleaned


class AdminRoadmapListView(APIView):
    """GET /admin/roadmaps/ — every roadmap in the system.

    Returns {roadmaps: [...], user_roadmaps: [...], page,
    user_page, page_size, total, total_pages, standard_total,
    standard_total_pages, user_total, user_total_pages}:
    - "roadmaps": one summary per stored StandardRoadmap row, with
      its real usage count (how many user roadmaps were built from
      that key). Vendored snapshot files are deliberately NOT
      listed: migration 0010 deleted the vendored rows, and the
      files are not library entries (see the module docstring).
    - "user_roadmaps": one summary per user Roadmap row, newest
      first, so the admin can see every plan users actually have
      (owner, title/goal, version, status, days, created date).
    Every entry carries "kind": "standard" or "user", so the
    frontend can label the two lists apart. ?search= filters both
    lists — by key, title or keyword for the standard list, by
    title/goal or owner username for the user list (both checked
    in code). ?page=N / ?user_page=N paginate the two sections
    separately, 10 per page (see the module docstring for why).
    Non-admins get 403.
    """

    permission_classes = ADMIN_PERMISSIONS

    def get(self, request):
        """List stored templates plus every user's roadmap."""
        search = (request.query_params.get("search") or "").strip().lower()
        rows = []
        for row in StandardRoadmap.objects.all().order_by("key"):
            # Key, title or keyword: a keyword match finds a
            # template whose title does not name the goal.
            haystack = (f"{row.key} {row.title} "
                        f"{' '.join(row.keywords or [])}").lower()
            if search and search not in haystack:
                continue
            rows.append(_summary(row))
        # Every user's own roadmap, newest first. The search
        # matches the title (the goal) or the owner's username.
        user_rows = []
        for row in Roadmap.objects.select_related("user").all() \
                .order_by("-created_at", "-id"):
            owner = row.user.username if row.user else ""
            if search and search not in f"{row.title} {owner}".lower():
                continue
            user_rows.append(_user_summary(row))
        # Each section paginates on its own page, 10 per page.
        page = _parse_page(request, "page")
        user_page = _parse_page(request, "user_page")
        page_rows, std_total, std_pages = _page_slice(rows, page)
        user_page_rows, user_total, user_pages = _page_slice(
            user_rows, user_page)
        return Response({
            "roadmaps": page_rows,
            "user_roadmaps": user_page_rows,
            "page": page,
            "user_page": user_page,
            "page_size": _PAGE_SIZE,
            "total": std_total + user_total,
            "total_pages": max(std_pages, user_pages),
            "standard_total": std_total,
            "standard_total_pages": std_pages,
            "user_total": user_total,
            "user_total_pages": user_pages,
        })


class AdminRoadmapUploadView(APIView):
    """POST /admin/roadmaps/upload/ — upload a template file.

    Multipart: file (.pdf/.txt, at most 5 MB) + key + title +
    keywords. The file is parsed with the SAME parser as the user
    roadmap upload (parse_uploaded_text), the plan is checked with
    validate_plan, and the stored row is created with
    source="uploaded". 201 with the stored row. A key that already
    exists is a 400 — re-upload under a new key, or PATCH the
    existing row.
    """

    permission_classes = ADMIN_PERMISSIONS

    def post(self, request):
        """Parse the file, validate the plan, store the template."""
        uploaded = request.FILES.get("file")
        if uploaded is None:
            return Response(
                {"detail": "No file uploaded. Send it as 'file'."},
                status=status.HTTP_400_BAD_REQUEST)
        if uploaded.size > _MAX_FILE_BYTES:
            return Response(
                {"detail": "Roadmap files must be 5MB or smaller."},
                status=status.HTTP_400_BAD_REQUEST)
        name = (uploaded.name or "").lower()
        if name.endswith(".pdf"):
            from profiles.views import _extract_pdf_text

            text, error = _extract_pdf_text(uploaded)
            if error:
                return Response({"detail": error},
                                status=status.HTTP_400_BAD_REQUEST)
        elif name.endswith(".txt"):
            try:
                text = uploaded.read().decode("utf-8")
            except UnicodeDecodeError:
                return Response(
                    {"detail": "This text file is not UTF-8 text."},
                    status=status.HTTP_400_BAD_REQUEST)
        else:
            return Response(
                {"detail": "Only PDF or plain-text (.txt) files are "
                           "accepted."},
                status=status.HTTP_400_BAD_REQUEST)
        key = (request.data.get("key") or "").strip().lower()
        if not key or not _KEY_RE.match(key):
            return Response(
                {"detail": "Key must be a short slug: lowercase "
                           "letters, numbers, '-' or '_', for example "
                           "'quantum-computing'."},
                status=status.HTTP_400_BAD_REQUEST)
        if StandardRoadmap.objects.filter(key=key).exists():
            return Response(
                {"detail": f"A roadmap with key '{key}' already "
                           "exists — pick another key, or edit the "
                           "existing one."},
                status=status.HTTP_400_BAD_REQUEST)
        # Title: the admin's title wins; else the file name, turned
        # into words ("quantum-computing.txt" -> "Quantum Computing").
        title = (request.data.get("title") or "").strip()
        if not title:
            stem = (uploaded.name or "roadmap").rsplit(".", 1)[0]
            title = stem.replace("_", " ").replace("-", " ").strip() \
                .title() or "Uploaded Roadmap"
        keywords = _clean_keywords(request.data.get("keywords"))
        from roadmaps.upload import parse_uploaded_text

        try:
            plan = parse_uploaded_text(text, goal=title)
        except ValueError as exc:
            return Response({"detail": str(exc)},
                            status=status.HTTP_400_BAD_REQUEST)
        from agents.roadmap_engine import validate_plan

        ok, errors = validate_plan(plan, budget=None)
        if not ok:
            return Response(
                {"detail": "Roadmap did not pass checks: "
                           + "; ".join(errors)},
                status=status.HTTP_400_BAD_REQUEST)
        if not keywords:
            # Default keyword: the goal the title names, so the
            # template matches that goal in chat and retrieval.
            keywords = [title.replace(" Roadmap", "").lower()]
        # The parsed items already carry the stored shape (title,
        # description, minutes, video/doc fields, practice) with
        # no video_url at all — an upload never invents one.
        milestones = [{
            "title": milestone.get("title", ""),
            "description": milestone.get("description", ""),
            "items": list(milestone.get("items") or []),
        } for milestone in plan.get("milestones") or []]
        row = StandardRoadmap.objects.create(
            key=key, title=plan.get("title") or title,
            keywords=keywords, source="uploaded", is_active=True,
            milestones=milestones, sources=plan.get("sources", {}),
            uploaded_by=request.user,
            original_filename=uploaded.name or "")
        AgentLog.objects.create(
            user=request.user, agent="admin",
            event_type="roadmap_uploaded", detail=f"key={key}")
        return Response(_detail(row), status=status.HTTP_201_CREATED)


class AdminRoadmapBuildView(APIView):
    """POST /admin/roadmaps/build/ — build a template with the agent.

    Body: {goal, key?, days?, keywords?}. The admin names a goal
    (or an existing stored key to UPDATE that template); the
    Roadmap agent researches it — a good stored roadmap first,
    then Tavily, then live roadmap.sh + job listings (see
    agents/roadmap_engine.research_roadmap) — and stores the
    finished plan as a StandardRoadmap row with source="agent"
    (201 for a new row, 200 when an existing key was rebuilt).
    The response is the stored template (_detail) plus "research":
    the sources the agent actually used (each with used / failed /
    missing), so the admin can see what the template was built from.

    These admin-built rows feed the agent's research for
    customised roadmaps: the retriever (knowledge/retrieve.py —
    stored_snapshot / stored_roadmaps / find_roadmap) and the
    engine's one registry (agents/roadmap_engine.all_templates /
    match_template) both read ACTIVE StandardRoadmap rows fresh on
    every call, so a row built here is found by goal in chat and in
    research at once — no second wiring step, and an edit or a
    deactivation takes effect immediately. A row built here can be
    edited, deactivated and deleted like an uploaded row (it can
    always be rebuilt by the agent); only vendored rows are
    protected from deletion.
    """

    permission_classes = ADMIN_PERMISSIONS

    def post(self, request):
        """Research the goal with the agent, store the template."""
        goal = (request.data.get("goal") or "").strip()
        if not goal:
            return Response(
                {"detail": "Goal is required — for example: "
                           "'Frontend Developer'."},
                status=status.HTTP_400_BAD_REQUEST)
        days = request.data.get("days", 84)
        try:
            days = int(days)
        except (TypeError, ValueError):
            return Response(
                {"detail": "Days must be a number (7–364)."},
                status=status.HTTP_400_BAD_REQUEST)
        if not 7 <= days <= 364:
            return Response(
                {"detail": "Days must be between 7 and 364."},
                status=status.HTTP_400_BAD_REQUEST)
        key = (request.data.get("key") or "").strip().lower()
        if key and not _KEY_RE.match(key):
            return Response(
                {"detail": "Key must be a short slug: lowercase "
                           "letters, numbers, '-' or '_', for example "
                           "'quantum-computing'."},
                status=status.HTTP_400_BAD_REQUEST)
        if not key:
            # Default key: the vendored key for the goal when one
            # exists, else the goal slugified ("Quantum Computing"
            # -> "quantum-computing").
            try:
                from knowledge.retrieve import find_roadmap_key

                key = find_roadmap_key(goal) or ""
            except Exception:
                key = ""
            if not key:
                key = re.sub(r"[^a-z0-9]+", "-",
                             goal.lower()).strip("-") or "roadmap"
        keywords = _clean_keywords(request.data.get("keywords"))
        if not keywords:
            keywords = [goal.lower()]
        from agents.roadmap_engine import build_standard_plan

        try:
            plan, research = build_standard_plan(goal, days=days)
        except ValueError as exc:
            return Response({"detail": str(exc)},
                            status=status.HTTP_400_BAD_REQUEST)
        milestones = _clean_milestones(plan.get("milestones") or [])
        sources = dict(plan.get("sources") or {})
        existing = StandardRoadmap.objects.filter(key=key).first()
        if existing is not None:
            # Updating a stored template: the agent rebuilt it from
            # current sources, so this IS the freshness refresh —
            # milestones + sources are replaced in place and
            # updated_at bumps (auto_now).
            existing.title = plan.get("title") or goal
            existing.keywords = keywords
            existing.milestones = milestones
            existing.sources = sources
            existing.is_active = True
            existing.save()
            row, created = existing, False
            event = "roadmap_rebuilt_by_agent"
        else:
            row = StandardRoadmap.objects.create(
                key=key, title=plan.get("title") or goal,
                keywords=keywords, source="agent", is_active=True,
                milestones=milestones, sources=sources,
                uploaded_by=request.user,
                original_filename="")
            created = True
            event = "roadmap_built_by_agent"
        AgentLog.objects.create(
            user=request.user, agent="admin",
            event_type=event, detail=f"key={key} goal={goal}")
        data = _detail(row)
        data["research"] = (research or {}).get("sources_used", [])
        return Response(data, status=status.HTTP_201_CREATED
                        if created else status.HTTP_200_OK)


class AdminRoadmapDetailView(APIView):
    """GET/PATCH/DELETE /admin/roadmaps/<key>/ — one stored template.

    GET returns the full stored template. PATCH edits title /
    keywords / is_active / milestones in place (no versioning —
    a template is a living definition) and bumps updated_at;
    milestones are re-checked with validate_plan first. DELETE
    hard-deletes ONLY admin-uploaded and agent-built rows; a
    vendored row returns 400 (deactivate it instead). Non-admins
    get 403 on all three.
    """

    permission_classes = ADMIN_PERMISSIONS

    def _get(self, key):
        """Return the stored row or None (so we can answer 404)."""
        return StandardRoadmap.objects.filter(key=key).first()

    def get(self, request, key):
        """Return one stored template, in full."""
        row = self._get(key)
        if row is None:
            return Response({"detail": "Roadmap not found."},
                            status=status.HTTP_404_NOT_FOUND)
        return Response(_detail(row))

    def patch(self, request, key):
        """Edit the template in place (title/keywords/active/items)."""
        row = self._get(key)
        if row is None:
            return Response({"detail": "Roadmap not found."},
                            status=status.HTTP_404_NOT_FOUND)
        data = request.data
        if "title" in data:
            title = str(data.get("title") or "").strip()
            if not title:
                return Response(
                    {"detail": "Title cannot be empty."},
                    status=status.HTTP_400_BAD_REQUEST)
            row.title = title
        if "keywords" in data:
            row.keywords = _clean_keywords(data.get("keywords"))
        if "is_active" in data:
            row.is_active = _as_bool(data.get("is_active"))
        if "milestones" in data:
            milestones = data.get("milestones")
            if not isinstance(milestones, list):
                return Response(
                    {"detail": "Milestones must be a list."},
                    status=status.HTTP_400_BAD_REQUEST)
            cleaned = _clean_milestones(milestones)
            from agents.roadmap_engine import validate_plan

            ok, errors = validate_plan({"milestones": cleaned},
                                       budget=None)
            if not ok:
                return Response(
                    {"detail": "Roadmap did not pass checks: "
                               + "; ".join(errors)},
                    status=status.HTTP_400_BAD_REQUEST)
            row.milestones = cleaned
        row.save()
        AgentLog.objects.create(
            user=request.user, agent="admin",
            event_type="roadmap_updated", detail=f"key={key}")
        return Response(_detail(row))

    def delete(self, request, key):
        """Delete an uploaded or agent-built template; vendored refused."""
        row = self._get(key)
        if row is None:
            return Response({"detail": "Roadmap not found."},
                            status=status.HTTP_404_NOT_FOUND)
        if row.source == StandardRoadmap.Source.VENDORED:
            return Response(
                {"detail": "Vendored roadmaps cannot be deleted — "
                           "they come from the roadmap library. "
                           "Deactivate one instead (is_active=false) "
                           "to hide it."},
                status=status.HTTP_400_BAD_REQUEST)
        row.delete()
        AgentLog.objects.create(
            user=request.user, agent="admin",
            event_type="roadmap_deleted", detail=f"key={key}")
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- one user's roadmap: JSON edit (new version) + delete --------
# The standard-template JSON editor above edits the curated
# milestones shape ({title, items: [...]}) in place with
# validate_plan. A USER roadmap is different in two ways: its
# content lives in Milestone rows (not one JSON column), and any
# edit must mint a NEW version (Roadmap.version, via
# roadmaps.versions.new_version_from — the same helper the
# Roadmap page and chat use), never overwrite in place. So this
# view speaks the OTHER stored shape: the phases/modules JSON
# from agents/roadmap_schema.py (the shape the LLM drafts in),
# which already has a one-to-one mapping both ways —
# RoadmapSerializer.get_phases turns Milestone rows into phases,
# and agents.roadmap_engine.phases_to_template turns phases
# back into milestones. The schema validator is reused as-is
# (no allowed_urls: that check is for LLM drafts, grounding
# resources against research — an admin editing by hand supplies
# their own links, the same as an upload, so there is no
# research set to check against).

def _user_roadmap_to_schema_json(row):
    """A user Roadmap as schema JSON (roadmap_schema.py shape).

    Receives: a Roadmap row. Returns: {roadmap_title, goal,
    summary, estimated_duration_weeks, sources, phases} — the
    phases come from RoadmapSerializer.get_phases (one phase per
    Milestone, one module per item), stripped of the page-only
    keys (done / progress / days). Two honest limits, both
    handled on this side rather than hidden from the admin:
    - A stored difficulty or resource type the schema does not
      know is coerced to a valid one ("beginner" / "docs") — the
      edit validator would otherwise reject a title-only edit
      over a stale stored value the admin never typed.
    - Sources keep only real http(s) links; a roadmap with no
      usable source links reports sources [] (the validator
      allows an empty list).
    """
    import math

    from agents.roadmap_schema import DIFFICULTIES, RESOURCE_TYPES
    from roadmaps.serializers import RoadmapSerializer

    data = RoadmapSerializer(row).data
    phases = []
    for phase in data.get("phases") or []:
        modules = []
        for module in phase.get("modules") or []:
            resources = []
            for resource in module.get("resources") or []:
                if not isinstance(resource, dict):
                    continue
                url = str(resource.get("url") or "").strip()
                if not (url.startswith("http://")
                        or url.startswith("https://")):
                    continue
                res_type = str(resource.get("type") or "")
                resources.append({
                    "title": str(resource.get("title") or "").strip(),
                    "url": url,
                    "type": (res_type if res_type in RESOURCE_TYPES
                             else "docs"),
                    "is_free": bool(resource.get("is_free", True)),
                })
            modules.append({
                "module_number": module.get("module_number"),
                "title": module.get("title") or "",
                "description": module.get("description") or "",
                "estimated_hours": module.get("estimated_hours") or 0,
                # A stored difficulty the schema does not know
                # ("expert", a typo, ...) is coerced to
                # "beginner": the edit validator would otherwise
                # reject a title-only edit over a stale stored
                # value the admin never typed — the same coercion
                # the resource types below already get.
                "difficulty": (module.get("difficulty")
                               if module.get("difficulty")
                               in DIFFICULTIES else "beginner"),
                "prerequisites": list(
                    module.get("prerequisites") or []),
                "topics": [str(t) for t in
                           (module.get("topics") or [])],
                "resources": resources,
                "outcomes": list(module.get("outcomes") or []),
                "project": module.get("project") or "",
            })
        phases.append({
            "phase_number": phase.get("phase_number"),
            "title": phase.get("title") or "",
            "description": phase.get("description") or "",
            "duration_weeks": max(
                1, int(phase.get("duration_weeks") or 1)),
            "modules": modules,
        })
    sources = []
    for entry in data.get("sources") or []:
        if not isinstance(entry, dict):
            continue
        url = str(entry.get("url") or "").strip()
        if url.startswith("http://") or url.startswith("https://"):
            sources.append({"title": str(entry.get("kind") or "Source"),
                            "url": url})
    summary = (row.description or "").strip()
    if not summary:
        summary = (f"A {row.total_days}-day roadmap to learn "
                   f"{row.title}.")
    return {
        "roadmap_title": row.title,
        "goal": row.title,
        "summary": summary,
        "estimated_duration_weeks": max(
            1, math.ceil((row.total_days or 7) / 7)),
        "sources": sources,
        "phases": phases,
    }


class AdminUserRoadmapDetailView(APIView):
    """GET/PATCH/DELETE /admin/roadmaps/users/<id>/ — one user's roadmap.

    GET returns the roadmap as schema JSON (see
    _user_roadmap_to_schema_json) plus its summary (owner,
    version, status, days). PATCH takes {roadmap_json (a JSON
    string or an object), change_note?}: the JSON is parsed
    (invalid JSON -> 400, nothing saved), then checked with
    validate_roadmap_json_for_edit — the EDIT validator, not the
    strict new-build one: stored roadmaps were built by the old
    milestones/days pipeline (7 phases of 1 module, 1–3 topics,
    1 resource, no description) and the strict counts would
    reject every one of them, so the edit path checks structural
    integrity only (schema-invalid -> 400 with the plain error
    list, nothing saved) — then mapped back to milestones
    with phases_to_template and saved as a NEW version via
    new_version_from — the old version is Archived, the new one
    is Active with version old + 1, change_reason "Admin edit"
    and change_summary from change_note. The admin's edited
    sources are kept on the new version (new_version_from has no
    sources argument, so they are set right after it returns).
    DELETE removes the roadmap; its Pending tasks are Dismissed
    first (never left orphaned — see the module docstring) and
    Done tasks stay as completed history. Non-admins get 403 on
    all three; an unknown id is 404.
    """

    permission_classes = ADMIN_PERMISSIONS

    def _get(self, roadmap_id):
        """Return the user's Roadmap row or None (for a 404)."""
        return Roadmap.objects.select_related("user").filter(
            id=roadmap_id).first()

    def get(self, request, roadmap_id):
        """Return one user roadmap as schema JSON + summary."""
        row = self._get(roadmap_id)
        if row is None:
            return Response({"detail": "Roadmap not found."},
                            status=status.HTTP_404_NOT_FOUND)
        data = _user_summary(row)
        data["roadmap"] = _user_roadmap_to_schema_json(row)
        data["change_reason"] = row.change_reason or ""
        data["change_summary"] = row.change_summary or ""
        return Response(data)

    def patch(self, request, roadmap_id):
        """Validate the admin's JSON, save it as a new version."""
        row = self._get(roadmap_id)
        if row is None:
            return Response({"detail": "Roadmap not found."},
                            status=status.HTTP_404_NOT_FOUND)
        raw = request.data.get("roadmap_json")
        if raw is None:
            return Response(
                {"detail": "Send the edited roadmap as "
                           "'roadmap_json' (a JSON string or object)."},
                status=status.HTTP_400_BAD_REQUEST)
        if isinstance(raw, str):
            try:
                data = json.loads(raw)
            except ValueError:
                return Response(
                    {"detail": "roadmap_json is not valid JSON — "
                               "fix it and save again. Nothing was "
                               "saved."},
                    status=status.HTTP_400_BAD_REQUEST)
        elif isinstance(raw, dict):
            data = raw
        else:
            return Response(
                {"detail": "roadmap_json must be a JSON string or "
                           "object."},
                status=status.HTTP_400_BAD_REQUEST)
        from agents.roadmap_schema import \
            validate_roadmap_json_for_edit

        ok, errors, cleaned = validate_roadmap_json_for_edit(data)
        if not ok:
            return Response(
                {"detail": "Roadmap did not pass checks: "
                           + "; ".join(errors),
                 "errors": errors},
                status=status.HTTP_400_BAD_REQUEST)
        from agents.roadmap_engine import phases_to_template

        template = phases_to_template(cleaned["phases"],
                                      cleaned["goal"])
        if template is None:
            return Response(
                {"detail": "The roadmap has no usable phases or "
                           "modules — nothing was saved."},
                status=status.HTTP_400_BAD_REQUEST)
        # One added milestone per phase, dated by the phase's own
        # length (duration_weeks * 7 days); new_version_from
        # tiles them from today (all old milestones are deleted
        # in the same call, so there is nothing to tile after).
        added = []
        for milestone, phase in zip(template["milestones"],
                                    cleaned["phases"]):
            added.append({
                "title": milestone.get("title", "Milestone"),
                "description": milestone.get("description", ""),
                "duration_days": max(
                    1, int(phase.get("duration_weeks") or 1) * 7),
                "items": list(milestone.get("items") or []),
            })
        from roadmaps.models import Milestone
        from roadmaps.versions import new_version_from

        note = str(request.data.get("change_note") or "").strip()
        new_row = new_version_from(
            row.user, row,
            title=cleaned["roadmap_title"],
            milestone_overrides={
                "__delete__": [m.id for m in Milestone.objects.filter(
                    roadmap=row)],
                "__add__": added,
            },
            change_reason="Admin edit",
            change_summary=(
                note or "Edited by an admin from the Admin "
                        "Dashboard (JSON edit)."),
        )
        # Keep the edited sources (new_version_from copies the
        # old row's sources — the JSON the admin just saved is
        # the newer truth).
        new_row.sources = list(cleaned.get("sources") or [])
        new_row.save(update_fields=["sources"])
        # The new version's topics need scheduling, or Today
        # keeps showing the archived version's tasks (the same
        # rebuild the Roadmap page does after a hand edit).
        from tasks.services import assign_tasks

        assign_tasks(row.user, days_ahead=7)
        AgentLog.objects.create(
            user=request.user, agent="admin",
            event_type="roadmap_admin_edited",
            detail=f"user_roadmap={row.id} "
                   f"version={new_row.version}")
        data = _user_summary(new_row)
        data["change_summary"] = new_row.change_summary or ""
        return Response(data)

    def delete(self, request, roadmap_id):
        """Delete a user roadmap; dismiss its Pending tasks first."""
        row = self._get(roadmap_id)
        if row is None:
            return Response({"detail": "Roadmap not found."},
                            status=status.HTTP_404_NOT_FOUND)
        from tasks.models import DailyTask

        # Pending tasks linked to this roadmap's milestones are
        # Dismissed, never deleted and never orphaned: deleting
        # the roadmap cascades to its milestones, and a task's
        # milestone link is SET_NULL — so a task left Pending
        # would sit on Today with nothing behind it. Done tasks
        # stay exactly as they are (completed history).
        dismissed = DailyTask.objects.filter(
            milestone__roadmap=row, status="Pending").update(
                status="Dismissed")
        owner = row.user.username if row.user else ""
        row.delete()
        AgentLog.objects.create(
            user=request.user, agent="admin",
            event_type="roadmap_deleted",
            detail=f"user_roadmap={roadmap_id} owner={owner} "
                   f"tasks_dismissed={dismissed}")
        return Response(status=status.HTTP_204_NO_CONTENT)
