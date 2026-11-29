"""Tests for the roadmap-solid work (Nov 2026, roadmap.sh-style depth).

(a) Standard roadmaps library endpoint: shape + the 9 curated
    templates (plus stored-only ones: agent-built rows and
    admin uploads — never the vendored-only roles).
(b) Coverage audit: every template holds its roadmap.sh checklist topics.
(c) Topic endpoint: video/docs/sub-topics/status from real tasks.
(d) Done/Learning toggle moves real tasks and progress.
(e) Standard build: template as-is, 84 days, 60 minutes a day.
(f) Customised build: template as base, known skills become revision.
(g) Chat asks the mode FIRST; "standard" skips skills/minutes/style,
    "customised" asks them; an unknown goal has no standard template.
(h) LLM-drafted plans: a video is kept only when the LLM named a real
    title + channel; bad doc links never survive.

No real API key is ever used: the LLM is faked, and the standard
builds run on the offline SmartLocal engine.
"""
import time

import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from agents.graph import run_chat
from agents.roadmap_engine import (
    TEMPLATES,
    _clean_llm_template,
    _lighten_known_skills,
    build_roadmap,
    item_sub_topics,
    milestone_topics_fallback,
)
from roadmaps.models import Milestone, PendingRoadmapRequest, Roadmap
from tasks.models import DailyTask
from tests.test_agents import (
    drive_roadmap_setup,
    make_user,
    set_goal,
    set_skills,
)

pytestmark = pytest.mark.django_db(transaction=True)
# transaction=True (not the plain django_db mark): kept from when
# roadmap builds ran in a background thread — harmless now that
# builds run synchronously inside the request. This is the same
# mark test_e2e_walkthrough and test_roadmap_tab use.


# The roadmap.sh checklist per goal: topic names the standard list
# must contain (checked against item titles + descriptions, lower
# case). Written from the roadmap.sh audit of 22 Nov 2026 — the
# roadmap.sh pages themselves (frontend graph screenshot, backend /
# ai-data-scientist / cyber-security PDF node lists, and the
# standard topic lists for the rest).
COVERAGE = {
    "frontend": ["internet", "http", "dns", "hosting", "browser",
                 "html", "css", "javascript", "version control",
                 "package manager", "react", "css framework",
                 "typescript", "testing", "accessibility",
                 "performance", "tailwind", "vite"],
    "backend": ["internet", "http", "dns", "hosting", "browser",
                "python", "git", "sql", "rest api", "django",
                "caching", "redis", "jwt", "testing", "ci/cd",
                "security", "owasp", "scaling"],
    "data_analyst": ["excel", "statistics", "probability", "sql",
                     "python", "pandas", "power bi", "tableau",
                     "dashboard", "present", "git"],
    "ui_ux": ["design thinking", "ux", "ui", "research",
              "information architecture", "wireframe", "figma",
              "prototyping", "usability", "accessibility",
              "design system", "portfolio"],
    "devops": ["linux", "networking", "git", "docker", "kubernetes",
               "ci/cd", "cloud", "terraform", "monitoring", "logging",
               "security", "scripting", "python"],
    "ai_engineer": ["python", "git", "maths", "machine learning",
                    "deep learning", "nlp", "llm", "prompt", "rag",
                    "agents", "fine-tuning", "evaluation", "safety",
                    "deploy"],
    "ml_engineer": ["python", "numpy", "linear algebra", "pandas",
                    "visualisation", "regression", "classification",
                    "clustering", "ensemble", "deep learning", "cnn",
                    "nlp", "transformers", "api", "monitoring"],
    "data_science": ["statistics", "probability",
                     "hypothesis testing", "linear algebra", "python",
                     "sql", "pandas", "visualisation", "regression",
                     "classification", "deep learning", "transformers",
                     "transfer learning", "mlops", "a/b"],
    "cyber_security": ["networking", "linux", "cia triad", "python",
                       "bash", "owasp", "authentication",
                       "cryptography", "siem", "incident response",
                       "capture-the-flag", "nmap", "wireshark",
                       "osint", "threat intelligence", "malware",
                       "forensics", "virtualization"],
}




def _logged_in_client(user):
    """Log the given user in (password demo1234, PIN 123456)."""
    user.set_password("demo1234")
    user.pin_hash = make_password("123456")
    user.save(update_fields=["password", "pin_hash"])
    client = APIClient()
    resp = client.post("/api/v1/auth/login/",
                       {"username": user.username, "password": "demo1234"},
                       format="json")
    assert resp.status_code == 200, resp.content
    authed = APIClient()
    authed.credentials(
        HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    return authed


def _minutes_unknown(user):
    """Mark the user's daily minutes as NOT chosen yet, so chat asks."""
    from profiles.models import PlanSettings

    settings_row = PlanSettings.objects.get(user=user)
    settings_row.daily_minutes_explicit = False
    settings_row.save(update_fields=["daily_minutes_explicit"])


def _build_frontend_roadmap(user):
    """Build a real Frontend roadmap for the user, synchronously."""
    set_goal(user, "Frontend Developer")
    roadmap = build_roadmap(user, goal="Frontend Developer")
    assert roadmap is not None
    return roadmap


def _template_text(key):
    """All titles + descriptions of one template, lower case."""
    template = TEMPLATES[key]
    bits = []
    for milestone in template["milestones"]:
        bits.append(milestone["title"])
        bits.append(milestone.get("description", ""))
        for item in milestone["items"]:
            bits.append(item["title"])
            bits.append(item.get("description", ""))
    return " ".join(bits).lower()


# ---------------------------------------------------------------------------
# (a) Standard library endpoint
# ---------------------------------------------------------------------------

class TestStandardLibraryEndpoint:
    """GET /roadmaps/standard/ returns the full library, in full.

    The library is the 9 curated templates PLUS the stored-only
    ones (agent-built and admin-uploaded templates that are
    active) — so the key set is a superset of TEMPLATES, never
    exactly TEMPLATES. The 4 vendored-only roles (full_stack,
    android, qa, technical_writer) are NOT in the library: their
    stored rows were deleted by migration 0010 and the snapshot
    files are not library entries.
    """

    def test_shape_and_all_nine_templates_present(self):
        user = make_user("std_lib_user")
        client = _logged_in_client(user)
        resp = client.get("/api/v1/roadmaps/standard/")
        assert resp.status_code == 200, resp.content
        standards = resp.data["standards"]
        assert set(TEMPLATES) <= {entry["key"] for entry in standards}
        # The vendored-only keys never appear in the library.
        assert not ({"full_stack", "android", "qa",
                     "technical_writer"}
                    & {entry["key"] for entry in standards})
        for entry in standards:
            assert entry["goal"]
            assert entry["title"].endswith("Roadmap")
            assert entry["roadmap_sh_url"].startswith("https://roadmap.sh")
            assert entry["milestone_count"] == len(entry["milestones"])
            assert entry["topic_count"] == sum(
                len(m["items"]) for m in entry["milestones"])
            # Milestone durations split the 84-day standard exactly.
            assert sum(m["duration_days"] for m in entry["milestones"]) == 84
            for milestone in entry["milestones"]:
                assert milestone["duration_days"] > 0
                for item in milestone["items"]:
                    for field in ("title", "description", "minutes",
                                  "video_title", "video_channel",
                                  "doc_title", "doc_url", "practice",
                                  "sub_topics"):
                        assert field in item, (entry["key"], field)
                    assert 3 <= len(item["sub_topics"]) <= 6
                    assert item["minutes"] > 0
                    assert item["doc_url"].startswith("https://")
                    # A video link is either a real YouTube watch URL
                    # or None — never an invented link.
                    url = item["video_url"]
                    assert url is None or url.startswith(
                        "https://www.youtube.com/watch?v="), url

    def test_standard_library_matches_templates(self):
        """The endpoint is built straight from TEMPLATES, not a copy."""
        user = make_user("std_lib_match_user")
        client = _logged_in_client(user)
        resp = client.get("/api/v1/roadmaps/standard/")
        by_key = {entry["key"]: entry for entry in resp.data["standards"]}
        for key, template in TEMPLATES.items():
            entry = by_key[key]
            assert entry["title"] == template["title"]
            assert [m["title"] for m in entry["milestones"]] == [
                m["title"] for m in template["milestones"]]
            assert entry["topic_count"] == sum(
                len(m["items"]) for m in template["milestones"])

    def test_standard_library_needs_login(self):
        resp = APIClient().get("/api/v1/roadmaps/standard/")
        assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# (b) Coverage audit checklist
# ---------------------------------------------------------------------------

class TestCoverageChecklist:
    """Every template holds its roadmap.sh checklist topics."""

    def test_every_template_covers_its_checklist(self):
        for key, topics in COVERAGE.items():
            text = _template_text(key)
            missing = [topic for topic in topics if topic not in text]
            assert not missing, (key, missing)

    def test_every_item_has_a_doc_link(self):
        for key, template in TEMPLATES.items():
            for milestone in template["milestones"]:
                for item in milestone["items"]:
                    assert item["doc_url"].startswith("https://"), (
                        key, item["title"])


# ---------------------------------------------------------------------------
# (c) + (d) Topic endpoint + Done/Learning toggle
# ---------------------------------------------------------------------------

class TestTopicEndpoint:
    """GET topic: video/docs/sub-topics/status; POST status moves tasks."""

    def test_topic_payload_shape(self):
        user = make_user("topic_user")
        roadmap = _build_frontend_roadmap(user)
        milestone = Milestone.objects.filter(
            roadmap=roadmap).order_by("order", "id").first()
        client = _logged_in_client(user)
        resp = client.get(
            f"/api/v1/roadmaps/{roadmap.id}/milestones/{milestone.id}"
            f"/topics/0/")
        assert resp.status_code == 200, resp.content
        data = resp.data
        assert data["roadmap_id"] == roadmap.id
        assert data["milestone_id"] == milestone.id
        assert data["topic"] == "How the internet works"
        assert data["status"] == "Learning"
        assert data["video"]["title"]
        assert data["video"]["channel"]
        assert data["video"]["search_url"].startswith(
            "https://www.youtube.com/results?search_query=")
        assert data["docs"] and data["docs"][0]["url"].startswith("https://")
        assert 3 <= len(data["sub_topics"]) <= 6
        assert data["practice"]
        assert isinstance(data["tasks"], list)

    def test_topic_with_verified_video_url(self):
        """The HTML topic carries the verified freeCodeCamp video URL."""
        user = make_user("topic_video_user")
        roadmap = _build_frontend_roadmap(user)
        milestone = Milestone.objects.filter(
            roadmap=roadmap, title="HTML and CSS foundations").first()
        client = _logged_in_client(user)
        resp = client.get(
            f"/api/v1/roadmaps/{roadmap.id}/milestones/{milestone.id}"
            f"/topics/0/")
        assert resp.status_code == 200, resp.content
        assert resp.data["topic"] == "HTML structure and semantic tags"
        assert resp.data["video"]["url"] == (
            "https://www.youtube.com/watch?v=pQN-pnXPaVg")

    def test_topic_cross_user_is_404(self):
        user = make_user("topic_owner")
        other = make_user("topic_other")
        roadmap = _build_frontend_roadmap(user)
        milestone = Milestone.objects.filter(
            roadmap=roadmap).order_by("order", "id").first()
        client = _logged_in_client(other)
        resp = client.get(
            f"/api/v1/roadmaps/{roadmap.id}/milestones/{milestone.id}"
            f"/topics/0/")
        assert resp.status_code == 404

    def test_done_toggle_marks_real_tasks_done(self):
        user = make_user("topic_done_user")
        roadmap = _build_frontend_roadmap(user)
        milestone = Milestone.objects.filter(
            roadmap=roadmap).order_by("order", "id").first()
        title = (milestone.items or [])[0]["title"]
        client = _logged_in_client(user)
        url = (f"/api/v1/roadmaps/{roadmap.id}/milestones/{milestone.id}"
               f"/topics/0/status/")
        resp = client.post(url, {"status": "Done"}, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["status"] == "Done"
        assert "progress" in resp.data
        # The status moved REAL tasks: the topic's tasks are Done.
        tasks = DailyTask.objects.filter(user=user, title=title)
        assert tasks.exists()
        assert all(task.status == "Done" for task in tasks)
        assert all(task.completion_method == "Chat" for task in tasks)
        # And the GET agrees — the toggle is not a dead state.
        got = client.get(url[:-len("status/")])
        assert got.data["status"] == "Done"

    def test_learning_toggle_puts_tasks_back_to_pending(self):
        user = make_user("topic_learn_user")
        roadmap = _build_frontend_roadmap(user)
        milestone = Milestone.objects.filter(
            roadmap=roadmap).order_by("order", "id").first()
        title = (milestone.items or [])[0]["title"]
        client = _logged_in_client(user)
        url = (f"/api/v1/roadmaps/{roadmap.id}/milestones/{milestone.id}"
               f"/topics/0/status/")
        client.post(url, {"status": "Done"}, format="json")
        resp = client.post(url, {"status": "Learning"}, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["status"] == "Learning"
        tasks = DailyTask.objects.filter(user=user, title=title)
        assert all(task.status == "Pending" for task in tasks)

    def test_done_creates_a_task_when_none_exists(self):
        """A topic with no task yet gets one for today, then Done."""
        user = make_user("topic_notask_user")
        roadmap = _build_frontend_roadmap(user)
        milestone = Milestone.objects.filter(
            roadmap=roadmap).order_by("order", "id").first()
        title = (milestone.items or [])[0]["title"]
        # No task for this topic yet: the build assigns only the
        # first 7 days, and this item may sit beyond them — delete
        # any it did assign (both the plain title and the split
        # "(continued)" part), so the endpoint must create one.
        DailyTask.objects.filter(
            user=user,
            title__in=[title, title + " (continued)"]).delete()
        client = _logged_in_client(user)
        url = (f"/api/v1/roadmaps/{roadmap.id}/milestones/{milestone.id}"
               f"/topics/0/status/")
        resp = client.post(url, {"status": "Done"}, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["status"] == "Done"
        tasks = DailyTask.objects.filter(user=user, title=title)
        assert tasks.count() == 1
        assert tasks.first().status == "Done"

    def test_bad_status_is_400(self):
        user = make_user("topic_bad_user")
        roadmap = _build_frontend_roadmap(user)
        milestone = Milestone.objects.filter(
            roadmap=roadmap).order_by("order", "id").first()
        client = _logged_in_client(user)
        resp = client.post(
            f"/api/v1/roadmaps/{roadmap.id}/milestones/{milestone.id}"
            f"/topics/0/status/",
            {"status": "Finished"}, format="json")
        assert resp.status_code == 400


# ---------------------------------------------------------------------------
# (e) Standard build via POST /roadmaps/
# ---------------------------------------------------------------------------

class TestStandardBuild:
    """POST build_mode=standard builds the template as-is."""

    def test_standard_build_is_the_template_as_is(self):
        user = make_user("std_build_user")
        set_goal(user, "Frontend Developer")
        client = _logged_in_client(user)
        resp = client.post("/api/v1/roadmaps/",
                           {"goal": "Frontend Developer",
                            "build_mode": "standard",
                            "standard_key": "frontend"},
                           format="json")
        assert resp.status_code == 201, resp.content
        # POST /roadmaps/ returns the finished roadmap directly.
        roadmap = Roadmap.objects.get(id=resp.data["id"])
        assert roadmap.build_mode == "standard"
        assert roadmap.standard_key == "frontend"
        assert roadmap.total_days == 84  # the standard default
        assert roadmap.style == "detailed"
        # As-is: every template item is there, none dropped.
        count = sum(len(m.items or []) for m in
                    Milestone.objects.filter(roadmap=roadmap))
        assert count == sum(len(m["items"]) for m in
                            TEMPLATES["frontend"]["milestones"])

    def test_standard_build_with_unknown_key_is_400(self):
        user = make_user("std_bad_key_user")
        client = _logged_in_client(user)
        resp = client.post("/api/v1/roadmaps/",
                           {"goal": "Frontend Developer",
                            "build_mode": "standard",
                            "standard_key": "rocket-science"},
                           format="json")
        assert resp.status_code == 400


# ---------------------------------------------------------------------------
# (f) Customised build via POST /roadmaps/
# ---------------------------------------------------------------------------

class TestCustomisedBuild:
    """POST build_mode=customised uses the template as a base."""

    def test_known_skills_become_light_revision(self):
        user = make_user("cust_build_user")
        set_goal(user, "Backend Developer")
        set_skills(user, ["Python"])
        client = _logged_in_client(user)
        resp = client.post("/api/v1/roadmaps/",
                           {"goal": "Backend Developer",
                            "days": 56, "daily_minutes": 60,
                            "style": "detailed",
                            "build_mode": "customised"},
                           format="json")
        assert resp.status_code == 201, resp.content
        roadmap = Roadmap.objects.get(id=resp.data["id"])
        assert roadmap.build_mode == "customised"
        assert roadmap.total_days == 56
        # The Python item is marked revision — it is still there
        # (nothing is dropped), but the plan knows it already.
        items = [item for m in Milestone.objects.filter(roadmap=roadmap)
                 for item in (m.items or [])]
        python_items = [item for item in items
                        if "Python" in item["title"]]
        assert python_items
        assert any("already know" in item.get("description", "")
                   for item in python_items)
        # And the full template is still the base: no items dropped.
        assert len(items) == sum(
            len(m["items"]) for m in TEMPLATES["backend"]["milestones"])


# ---------------------------------------------------------------------------
# (g) Chat asks the mode FIRST
# ---------------------------------------------------------------------------

class TestChatModeFirst:
    """The mode question comes before skills/minutes/style."""

    def test_mode_question_is_asked_first(self):
        user = make_user("mode_first_user")
        set_goal(user, "Frontend Developer")
        result = run_chat(user, "make me a frontend developer roadmap")
        assert result["roadmap"] is None
        assert "Industry Standard" in result["reply"]
        assert result["options"] == ["Industry Standard", "Customised"]
        pending = PendingRoadmapRequest.objects.filter(user=user).first()
        assert pending is not None
        assert pending.awaiting == "mode"

    def test_standard_skips_skills_minutes_style(self):
        user = make_user("mode_std_user")
        set_goal(user, "Frontend Developer")
        run_chat(user, "make me a frontend developer roadmap")
        result = run_chat(user, "standard")
        assert result["roadmap"] is not None
        assert "skills" not in result["reply"].lower()
        roadmap = Roadmap.objects.get(id=result["roadmap"]["id"])
        assert roadmap.build_mode == "standard"
        assert roadmap.total_days == 84

    def test_customised_asks_skills_then_minutes_then_builds(self):
        user = make_user("mode_cust_user")
        set_goal(user, "Frontend Developer")
        _minutes_unknown(user)
        run_chat(user, "make me a frontend developer roadmap")
        result = run_chat(user, "customised")
        assert "skills" in result["reply"].lower()
        assert result["roadmap"] is None
        result = run_chat(user, "Python, HTML")
        assert "minutes a day" in result["reply"]
        # No style question any more: the minutes answer builds at
        # once, and the new roadmap is recorded with style "custom".
        result = run_chat(user, "60 minutes a day")
        assert result["roadmap"] is not None
        roadmap = Roadmap.objects.filter(user=user).order_by(
            "-version").first()
        assert roadmap.style == "custom"

    def test_custom_word_is_accepted_as_customised(self):
        user = make_user("mode_custom_word_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["Python"])
        _minutes_unknown(user)
        run_chat(user, "make me a frontend developer roadmap")
        result = run_chat(user, "custom")
        # "custom" means customised: with skills known, the next
        # question is the minutes one (minutes not chosen yet).
        assert "minutes a day" in result["reply"]

    def test_standard_with_no_template_says_so_plainly(self):
        user = make_user("mode_no_template_user")
        set_goal(user, "Quantum Computing")
        run_chat(user, "make me a quantum computing roadmap")
        result = run_chat(user, "standard")
        assert result["roadmap"] is None
        assert "don't have an industry-standard template" in result["reply"]
        assert "Customised" in result["reply"]
        pending = PendingRoadmapRequest.objects.filter(user=user).first()
        assert pending is not None
        assert pending.awaiting == "mode"  # the question stays open

    def test_drive_roadmap_setup_still_drives_customised(self):
        """The shared test helper answers Customised, then minutes."""
        user = make_user("mode_helper_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["Python"])
        result = drive_roadmap_setup(
            user, "make me a frontend developer roadmap")
        assert result["roadmap"] is not None


# ---------------------------------------------------------------------------
# (h) LLM-drafted plans: video validation
# ---------------------------------------------------------------------------

class TestLLMVideoValidation:
    """A video is kept only when the LLM named a real title + channel."""

    def test_missing_video_fields_stay_empty(self):
        data = {
            "title": "Quantum Computing Roadmap",
            "milestones": [{
                "title": "Qubits",
                "description": "The basics.",
                "items": [{
                    "title": "What is a qubit",
                    "description": "A qubit is the basic unit.",
                    "minutes": 240,
                    "video_title": "",
                    "video_channel": "",
                    "doc_title": "Qubit guide",
                    "doc_url": "not-a-link",
                    "practice": "Explain a qubit.",
                }],
            }],
        }
        template = _clean_llm_template(data, "Quantum Computing")
        assert template is not None
        item = template["milestones"][0]["items"][0]
        # No invented video title or channel fills the gap.
        assert item["video_title"] == ""
        assert item["video_channel"] == ""
        # The bad doc link becomes the real roadmap.sh home page.
        assert item["doc_url"] == "https://roadmap.sh"

    def test_real_video_fields_are_kept(self):
        data = {
            "title": "Quantum Computing Roadmap",
            "milestones": [{
                "title": "Qubits",
                "description": "The basics.",
                "items": [{
                    "title": "What is a qubit",
                    "description": "A qubit is the basic unit.",
                    "minutes": 240,
                    "video_title": "Qubits Explained",
                    "video_channel": "freeCodeCamp.org",
                    "doc_title": "Qubit guide",
                    "doc_url": "https://example.com/qubits",
                    "practice": "Explain a qubit.",
                }],
            }],
        }
        template = _clean_llm_template(data, "Quantum Computing")
        item = template["milestones"][0]["items"][0]
        assert item["video_title"] == "Qubits Explained"
        assert item["video_channel"] == "freeCodeCamp.org"
        assert item["doc_url"] == "https://example.com/qubits"

# ---------------------------------------------------------------------------
# (i) Topic tutor question: answered, never routed to a roadmap build
# ---------------------------------------------------------------------------

class TestTopicTutorQuestion:
    """The TopicPanel sends tutor questions as chat text starting
    with "About the topic '...'". The word "roadmap" in it is only
    context — it must be answered as a GENERAL question, not routed
    to the roadmap builder (which would ask "Industry Standard or
    Customised?" instead of answering)."""

    def test_tutor_question_is_general_not_a_roadmap_build(self):
        user = make_user("tutor_user")
        _build_frontend_roadmap(user)  # the exact reported setup
        result = run_chat(
            user,
            "About the topic 'How the internet works' in my Frontend "
            "Developer roadmap: explain DNS in simple words")
        assert result["intent"] == "GENERAL"
        assert result["roadmap"] is None
        # Not the mode question, and no build was started.
        assert "Industry Standard" not in result["reply"]
        assert not PendingRoadmapRequest.objects.filter(
            user=user).exists()

    def test_tutor_question_does_not_overwrite_profile_goal(self):
        # The tutor question names the ROADMAP's goal ("... in my
        # Frontend Developer roadmap: ..."). run_chat extracts profile
        # fields from every message BEFORE routing, so without a guard
        # this would silently overwrite the user's real goal (Data
        # Analyst -> Frontend Developer) just for asking about a
        # topic — and the next "build my roadmap" would build the
        # wrong goal. The supervisor's GENERAL routing alone does not
        # stop it, because extraction runs first.
        from profiles.models import Profile

        user = make_user("tutor_goal_user")
        _build_frontend_roadmap(user)  # a Frontend roadmap exists
        set_goal(user, "Data Analyst")  # the user's real goal differs
        result = run_chat(
            user,
            "About the topic 'How the internet works' in my Frontend "
            "Developer roadmap: explain DNS in simple words")
        assert result["intent"] == "GENERAL"
        assert Profile.objects.get(user=user).goal == "Data Analyst"

    def test_plain_roadmap_ask_still_builds(self):
        user = make_user("tutor_still_builds_user")
        set_goal(user, "Backend Developer")
        result = run_chat(user, "make a roadmap to become a "
                                "backend developer")
        assert result["intent"] == "ROADMAP"
        assert "Industry Standard" in result["reply"]
        assert result["options"] == ["Industry Standard", "Customised"]


# ---------------------------------------------------------------------------
# (j) Revision note stays on the item description, out of sub-topics
# ---------------------------------------------------------------------------

class TestRevisionNoteStaysOutOfSubTopics:
    """A customised build marks known skills as light revision by
    adding "(Revision — you already know this.)" to the item
    description. That note must never leak into a sub-topic string
    (it once came out as "Functions. (Revision — you already know
    this.)" in the TopicPanel)."""

    def test_lightened_item_sub_topics_have_no_revision_note(self):
        template = _lighten_known_skills(TEMPLATES["frontend"],
                                         ["HTML"])
        lightened = [item for milestone in template["milestones"]
                     for item in milestone["items"]
                     if "already know" in item.get("description", "")]
        assert lightened  # the skill really matched some items
        for item in lightened:
            # The note stays on the item description itself...
            assert "already know" in item["description"]
            # ...but never inside a sub-topic name.
            for sub in item_sub_topics(item):
                assert "Revision" not in sub
                assert "already know" not in sub

    def test_fallback_guide_subtopics_have_no_revision_note(self):
        from types import SimpleNamespace

        item = {"title": "Functions",
                "description": "Parameters, return values, scope, "
                               "functions. (Revision — you already "
                               "know this.)",
                "minutes": 30, "video_title": "", "video_channel": "",
                "doc_title": "", "doc_url": "", "practice": ""}
        milestone = SimpleNamespace(items=[item], description="Basics",
                                    mistakes_to_avoid="", effective_way="")
        guide = milestone_topics_fallback(milestone)
        topic = guide["sequence"][0]
        for sub in topic["subtopics"]:
            assert "Revision" not in sub
            assert "already know" not in sub
        # ...while the topic description itself still carries it.
        assert "already know" in topic["description"]
