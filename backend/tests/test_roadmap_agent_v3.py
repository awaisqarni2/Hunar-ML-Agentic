"""Tests for the v3 roadmap agent work (24 Nov 2026).

(a) Schema validation (agents/roadmap_schema.py): a valid doc
    passes; each rule fails with a clear error.
(b) LLM phases draft (agents/roadmap_engine.draft_phases_plan):
    retries once per failure and returns the cleaned dict; always
    failing returns None after the max retries.
(c) Mapping (agents/roadmap_engine.phases_to_template): phases ->
    the template shape personalise_plan accepts, minutes clamped,
    resources preserved.
(d) Tavily research (knowledge/tavily.py): no-key path and the
    429 path, both never raising; research_roadmap includes the
    Tavily entries.
(e) Generation service (agents/roadmap_engine.
    generate_roadmap_for_user): happy path (row queued ->
    processing -> done, steps completed) and failure path (row
    failed, ValueError raised).
(f) Research priority (Nov 2026 correction, Tavily-first):
    fresh Tavily web research runs FIRST on every build — even
    when a good agent-built stored roadmap (or the user's own
    Active roadmap) exists for the goal — then live roadmap.sh +
    job listings; the stored roadmaps are supplementary reference
    only and never skip the web research. An empty/rough stored
    row counts as missing. The draft is grounded on the Tavily
    research first, the stored roadmap only as a cross-check,
    never on the vendored grounding text.
(g) Deletion (migration 0010 + the delete_vendored_roadmaps
    command): vendored rows go, agent/uploaded rows and user
    roadmaps stay; re-running is a no-op. The vendored snapshot
    files stay, but they are NOT library entries any more: a
    standard build for a goal with no template (QA Engineer)
    now refuses with a plain error instead of building from the
    snapshot, while a standard build still works for a goal with
    an agent-built stored row and for a goal with a hardcoded
    template.
(h) Generation rows (Nov 2026): one row per build — a row passed
    in (the API view's row) is reused, and the chat path (no row
    passed) still creates exactly one row.

No real Tavily or LLM call is ever made: the HTTP layer and
ask_llm_with_source are stubbed with unittest.mock. The
generation tests use a small in-memory fake model (patched in
through _models.model, the same lookup the service uses) except
where they say otherwise — the real-model tests use the real
RoadmapGeneration row.
"""
import copy
import json
import urllib.error
from unittest.mock import Mock

import pytest

from agents.roadmap_engine import (
    build_roadmap,
    draft_phases_plan,
    generate_roadmap_for_user,
    personalise_plan,
    phases_to_template,
    research_roadmap,
)
from agents.roadmap_schema import (
    roadmap_json_schema,
    validate_roadmap_json,
)
from knowledge import tavily as tavily_module
from knowledge.tavily import research_with_tavily
from roadmaps.models import (
    Milestone,
    Roadmap,
    RoadmapGeneration,
    StandardRoadmap,
)
from tests.test_agents import make_user

pytestmark = pytest.mark.django_db(transaction=True)

# URLs the research "found": every resource in the valid doc uses
# one of these, so the allowed_urls check passes for it.
ALLOWED_URLS = {
    "https://docs.python.org/3/tutorial/",
    "https://www.youtube.com/watch?v=abc123",
    "https://realpython.com/python-basics/",
    "https://roadmap.sh/python",
}


def _resource(title, url, type_):
    """One resource entry, in the schema shape."""
    return {"title": title, "url": url, "type": type_,
            "is_free": True}


def _module(number, title, hours=6, topics=None, resources=None,
            difficulty="beginner"):
    """One module entry, in the schema shape."""
    return {
        "module_number": number,
        "title": title,
        "description": f"Learn {title.lower()} properly.",
        "estimated_hours": hours,
        "difficulty": difficulty,
        "prerequisites": [],
        "topics": topics or ["Topic one", "Topic two",
                             "Topic three", "Topic four"],
        "resources": resources or [
            _resource("Python tutorial",
                      "https://docs.python.org/3/tutorial/", "docs"),
            _resource("Python basics video",
                      "https://www.youtube.com/watch?v=abc123", "video"),
        ],
        "outcomes": [f"Explain {title.lower()} in your own words."],
        "project": f"Build a small {title.lower()} exercise.",
    }


def _valid_doc():
    """A valid roadmap doc in the schema shape (goal: Quantum
    Computing — a goal with no stored roadmap, so the draft
    prompt carries no grounding links beyond the Tavily URLs)."""
    return {
        "roadmap_title": "Quantum Computing Roadmap",
        "goal": "Quantum Computing",
        "summary": "Learn quantum computing from the basics to "
                   "job-ready skills.",
        "estimated_duration_weeks": 12,
        "sources": [{"title": "Python docs",
                     "url": "https://docs.python.org/3/tutorial/"}],
        "phases": [{
            "phase_number": 1,
            "title": "Foundations",
            "description": "The basics every learner needs first.",
            "duration_weeks": 4,
            "modules": [
                _module(1, "Python basics", hours=6),
                _module(2, "Data structures", hours=8, resources=[
                    _resource("Python tutorial",
                              "https://docs.python.org/3/tutorial/",
                              "docs"),
                    _resource("Real Python basics",
                              "https://realpython.com/python-basics/",
                              "article"),
                ]),
                _module(3, "Files and errors", hours=5, resources=[
                    _resource("Python tutorial",
                              "https://docs.python.org/3/tutorial/",
                              "docs"),
                    _resource("Python roadmap",
                              "https://roadmap.sh/python", "course"),
                ]),
            ],
        }],
    }


def _research():
    """A research_roadmap()-shaped result whose Tavily sources
    carry exactly the ALLOWED_URLS, so the draft validator can
    accept every resource in _valid_doc()."""
    return {
        "live": None, "jobs": None,
        "tavily": [
            {"title": "Python tutorial",
             "url": "https://docs.python.org/3/tutorial/",
             "content": "The official Python tutorial."},
            {"title": "Python basics video",
             "url": "https://www.youtube.com/watch?v=abc123",
             "content": "A Python basics video."},
            {"title": "Real Python basics",
             "url": "https://realpython.com/python-basics/",
             "content": "Real Python basics article."},
            {"title": "Python roadmap",
             "url": "https://roadmap.sh/python",
             "content": "The Python roadmap."},
        ],
        "stored_roadmap": None, "user_roadmap": None,
        "sources_used": [],
    }


# --- (a) schema validation ---------------------------------------------

class TestSchemaValidation:
    def test_valid_doc_passes(self):
        ok, errors, cleaned = validate_roadmap_json(
            _valid_doc(), allowed_urls=ALLOWED_URLS)
        assert ok is True
        assert errors == []
        assert cleaned is not None
        assert cleaned["roadmap_title"] == "Quantum Computing Roadmap"
        assert len(cleaned["phases"]) == 1
        assert len(cleaned["phases"][0]["modules"]) == 3

    def test_two_modules_in_a_phase_fails(self):
        doc = _valid_doc()
        doc["phases"][0]["modules"] = doc["phases"][0]["modules"][:2]
        ok, errors, cleaned = validate_roadmap_json(
            doc, allowed_urls=ALLOWED_URLS)
        assert ok is False
        assert cleaned is None
        assert any("3 to 6 modules" in err for err in errors)

    def test_three_topics_fails(self):
        doc = _valid_doc()
        doc["phases"][0]["modules"][0]["topics"] = ["One", "Two",
                                                    "Three"]
        ok, errors, cleaned = validate_roadmap_json(
            doc, allowed_urls=ALLOWED_URLS)
        assert ok is False
        assert any("4 to 10 topics" in err for err in errors)

    def test_one_resource_fails(self):
        doc = _valid_doc()
        doc["phases"][0]["modules"][0]["resources"] = \
            doc["phases"][0]["modules"][0]["resources"][:1]
        ok, errors, cleaned = validate_roadmap_json(
            doc, allowed_urls=ALLOWED_URLS)
        assert ok is False
        assert any("at least 2 resources" in err for err in errors)

    def test_empty_title_fails(self):
        doc = _valid_doc()
        doc["phases"][0]["modules"][0]["title"] = "   "
        ok, errors, cleaned = validate_roadmap_json(
            doc, allowed_urls=ALLOWED_URLS)
        assert ok is False
        assert any("must not be empty" in err for err in errors)

    def test_duplicate_module_title_fails(self):
        doc = _valid_doc()
        doc["phases"][0]["modules"][1]["title"] = "Python basics"
        ok, errors, cleaned = validate_roadmap_json(
            doc, allowed_urls=ALLOWED_URLS)
        assert ok is False
        assert any("Duplicate module title" in err for err in errors)

    def test_bad_difficulty_fails(self):
        doc = _valid_doc()
        doc["phases"][0]["modules"][0]["difficulty"] = "expert"
        ok, errors, cleaned = validate_roadmap_json(
            doc, allowed_urls=ALLOWED_URLS)
        assert ok is False
        assert any("difficulty must be one of" in err
                   for err in errors)

    def test_bad_resource_type_fails(self):
        doc = _valid_doc()
        doc["phases"][0]["modules"][0]["resources"][0]["type"] = \
            "podcast"
        ok, errors, cleaned = validate_roadmap_json(
            doc, allowed_urls=ALLOWED_URLS)
        assert ok is False
        assert any("type must be one of" in err for err in errors)

    def test_placeholder_text_fails(self):
        doc = _valid_doc()
        doc["phases"][0]["modules"][0]["topics"][0] = "Lorem ipsum"
        ok, errors, cleaned = validate_roadmap_json(
            doc, allowed_urls=ALLOWED_URLS)
        assert ok is False
        assert any("placeholder" in err for err in errors)

    def test_unverified_url_fails(self):
        doc = _valid_doc()
        doc["phases"][0]["modules"][0]["resources"][0]["url"] = \
            "https://unknown-site.org/guide"
        ok, errors, cleaned = validate_roadmap_json(
            doc, allowed_urls=ALLOWED_URLS)
        assert ok is False
        assert any("not one of the researched sources" in err
                   for err in errors)

    def test_non_http_url_fails(self):
        doc = _valid_doc()
        doc["phases"][0]["modules"][0]["resources"][0]["url"] = \
            "ftp://files.example.org/guide"
        ok, errors, cleaned = validate_roadmap_json(
            doc, allowed_urls=ALLOWED_URLS)
        assert ok is False
        assert any("must start with http" in err for err in errors)

    def test_json_schema_shape(self):
        schema = roadmap_json_schema()
        assert schema["type"] == "object"
        assert "phases" in schema["properties"]
        assert "beginner" in schema["properties"]["phases"][
            "items"]["properties"]["modules"]["items"][
            "properties"]["difficulty"]["enum"]


# --- (b) LLM draft with retry ------------------------------------------

class TestDraftPhasesPlan:
    def test_retries_invalid_json_then_returns_cleaned(
            self, monkeypatch):
        calls = []

        def fake_ask(prompt, system=None, role="general", **kwargs):
            calls.append(prompt)
            if len(calls) == 1:
                # First reply: not JSON at all — the draft must
                # re-prompt instead of giving up.
                return "Here is your plan, in words.", None, None, None
            return json.dumps(_valid_doc()), None, None, None

        monkeypatch.setattr("agents.llm.ask_llm_with_source", fake_ask)
        result = draft_phases_plan("Quantum Computing", 84,
                                   _research())
        assert result is not None
        assert result["roadmap_title"] == "Quantum Computing Roadmap"
        assert len(calls) == 2
        # The retry carries the error list, so the model knows
        # what was wrong with its first reply.
        assert "problems" in calls[1]

    def test_retries_validation_failure_then_returns_cleaned(
            self, monkeypatch):
        calls = []
        bad_doc = _valid_doc()
        bad_doc["phases"][0]["modules"][0]["difficulty"] = "expert"

        def fake_ask(prompt, system=None, role="general", **kwargs):
            calls.append(prompt)
            if len(calls) == 1:
                return json.dumps(bad_doc), None, None, None
            return json.dumps(_valid_doc()), None, None, None

        monkeypatch.setattr("agents.llm.ask_llm_with_source", fake_ask)
        result = draft_phases_plan("Quantum Computing", 84,
                                   _research())
        assert result is not None
        assert result["phases"][0]["modules"][0]["difficulty"] \
            == "beginner"
        assert len(calls) == 2

    def test_always_failing_returns_none_after_max_retries(
            self, monkeypatch):
        calls = []

        def fake_ask(prompt, system=None, role="general", **kwargs):
            calls.append(prompt)
            return "still not json", None, None, None

        monkeypatch.setattr("agents.llm.ask_llm_with_source", fake_ask)
        result = draft_phases_plan("Quantum Computing", 84,
                                   _research())
        assert result is None
        # One first try + max 2 retries, then it gives up.
        assert len(calls) == 3

    def test_no_provider_returns_none(self, monkeypatch):
        monkeypatch.setattr(
            "agents.llm.ask_llm_with_source",
            lambda *args, **kwargs: (None, None, None, None))
        assert draft_phases_plan("Quantum Computing", 84,
                                 _research()) is None


# --- (c) mapping ---------------------------------------------------------

class TestPhasesToTemplate:
    def test_maps_to_template_personalise_plan_accepts(self):
        template = phases_to_template(
            _valid_doc()["phases"], "Quantum Computing")
        assert template is not None
        assert template["title"] == "Quantum Computing Roadmap"
        assert len(template["milestones"]) == 1
        assert len(template["milestones"][0]["items"]) == 3
        plan = personalise_plan(template, 84, 60)
        assert plan["title"] == "Quantum Computing Roadmap"
        assert len(plan["milestones"]) == 1
        assert len(plan["milestones"][0]["items"]) == 3

    def test_minutes_clamped_to_60_480(self):
        phases = [{
            "phase_number": 1, "title": "P", "description": "D",
            "duration_weeks": 2,
            "modules": [
                _module(1, "Tiny module", hours=0.5),
                _module(2, "Huge module", hours=20),
            ],
        }]
        template = phases_to_template(phases, "Quantum Computing")
        minutes = [item["minutes"] for item in
                   template["milestones"][0]["items"]]
        assert minutes == [60, 480]

    def test_resources_preserved_and_video_doc_split(self):
        template = phases_to_template(
            _valid_doc()["phases"], "Quantum Computing")
        first = template["milestones"][0]["items"][0]
        # The module's full resource list rides on the item.
        assert len(first["resources"]) == 2
        assert first["resources"][0]["url"] in ALLOWED_URLS
        # Video from the first video resource, doc from the first
        # docs resource — never invented.
        assert first["video_title"] == "Python basics video"
        assert first["doc_title"] == "Python tutorial"
        assert first["doc_url"] == \
            "https://docs.python.org/3/tutorial/"
        # The module's own detail rides along too.
        assert first["subtopics"] == ["Topic one", "Topic two",
                                      "Topic three", "Topic four"]
        assert first["difficulty"] == "beginner"
        assert first["estimated_hours"] == 6

    def test_non_http_resource_dropped(self):
        phases = copy.deepcopy(_valid_doc()["phases"])
        phases[0]["modules"][0]["resources"].append(
            _resource("Bad link", "ftp://bad.example.org/x", "docs"))
        template = phases_to_template(phases, "Quantum Computing")
        urls = [res["url"] for res in
                template["milestones"][0]["items"][0]["resources"]]
        assert "ftp://bad.example.org/x" not in urls

    def test_empty_phases_returns_none(self):
        assert phases_to_template([], "Quantum Computing") is None


# --- (d) Tavily ----------------------------------------------------------

class TestTavily:
    def test_no_key_returns_missing_and_empty(self, monkeypatch):
        monkeypatch.delenv("TAVILY_API_KEY", raising=False)
        result = research_with_tavily("Data Analyst")
        assert result["sources"] == []
        assert result["sources_used"][0]["status"] == "missing"
        assert "no Tavily key" in \
            result["sources_used"][0]["detail"]

    def test_429_returns_failed_and_empty(self, monkeypatch):
        monkeypatch.setenv("TAVILY_API_KEY", "tvly-test-key")

        def _raise_429(request, timeout=None):
            raise urllib.error.HTTPError(
                "https://api.tavily.com/search", 429,
                "Too Many Requests", {}, None)

        monkeypatch.setattr("urllib.request.urlopen", _raise_429)
        result = research_with_tavily("Data Analyst")
        assert result["sources"] == []
        assert any(entry["status"] == "failed"
                   for entry in result["sources_used"])
        assert any("429" in entry["detail"]
                   for entry in result["sources_used"])

    def test_search_plus_extract_dedupes_by_domain(
            self, monkeypatch):
        monkeypatch.setenv("TAVILY_API_KEY", "tvly-test-key")

        def fake_post(url, payload, api_key):
            if "search" in url:
                return 200, {"results": [
                    {"title": "Docs page",
                     "url": "https://docs.python.org/3/tutorial/",
                     "content": "Tutorial snippet.", "score": 0.9},
                    {"title": "Docs page two",
                     "url": "https://docs.python.org/3/library/",
                     "content": "Library snippet.", "score": 0.8},
                    {"title": "Video",
                     "url": "https://www.youtube.com/watch?v=abc123",
                     "content": "Video snippet.", "score": 0.7},
                ]}
            return 200, {"results": [
                {"url": "https://docs.python.org/3/tutorial/",
                 "raw_content": "Full tutorial text."},
                {"url": "https://www.youtube.com/watch?v=abc123",
                 "raw_content": "Full video page text."},
            ]}

        monkeypatch.setattr(tavily_module, "_post_json", fake_post)
        result = research_with_tavily("Python")
        urls = [source["url"] for source in result["sources"]]
        # Two docs.python.org pages collapse to one source.
        assert len(urls) == len(set(urls))
        assert "https://docs.python.org/3/tutorial/" in urls
        assert "https://www.youtube.com/watch?v=abc123" in urls
        # The extracted full text wins over the search snippet.
        by_url = {s["url"]: s["content"] for s in result["sources"]}
        assert by_url["https://docs.python.org/3/tutorial/"] == \
            "Full tutorial text."
        assert all(entry["kind"] == "tavily"
                   for entry in result["sources_used"])

    def test_job_requirements_query_is_present(self):
        """The query set asks what employers want, not only what
        tutorials teach: one of the 5 queries is a job-requirements
        / skills query, so the draft covers employer skill needs."""
        queries = tavily_module._search_queries("Data Analyst")
        assert len(queries) == 5
        job_queries = [q for q in queries
                       if "job requirements" in q
                       and "skills" in q]
        assert len(job_queries) == 1
        assert job_queries[0] == (
            "Data Analyst job requirements skills employers "
            "want 2026")

    def test_fewer_than_five_sources_records_the_shortfall(
            self, monkeypatch):
        """Two distinct sources still build — but the shortfall is
        recorded plainly, never padded with invented sources."""
        monkeypatch.setenv("TAVILY_API_KEY", "tvly-test-key")

        def fake_post(url, payload, api_key):
            if "search" in url:
                return 200, {"results": [
                    {"title": "Docs page",
                     "url": "https://docs.python.org/3/tutorial/",
                     "content": "Tutorial snippet.", "score": 0.9},
                    {"title": "Video",
                     "url": "https://www.youtube.com/watch?v=abc123",
                     "content": "Video snippet.", "score": 0.7},
                ]}
            return 200, {"results": [
                {"url": "https://docs.python.org/3/tutorial/",
                 "raw_content": "Full tutorial text."},
                {"url": "https://www.youtube.com/watch?v=abc123",
                 "raw_content": "Full video page text."},
            ]}

        monkeypatch.setattr(tavily_module, "_post_json", fake_post)
        result = research_with_tavily("Python")
        assert len(result["sources"]) == 2
        assert any("only 2 distinct source" in entry["detail"]
                   for entry in result["sources_used"])
        # The shortfall entry never invents a source to reach 5.
        assert len(result["sources"]) == 2

    def test_research_roadmap_includes_tavily_entries(
            self, monkeypatch):
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_roadmap_sh",
            lambda goal: None)
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_job_requirements",
            lambda goal: None)
        monkeypatch.setattr(
            "knowledge.tavily.research_with_tavily",
            lambda goal: {
                "sources": [{"title": "T", "url": "https://example.org",
                             "content": "C"}],
                "sources_used": [{"kind": "tavily",
                                  "url": "https://api.tavily.com/search",
                                  "status": "used",
                                  "detail": "search returned 1"}],
            })
        result = research_roadmap("Data Analyst")
        assert len(result["tavily"]) == 1
        assert any(entry["kind"] == "tavily"
                   for entry in result["sources_used"])


# --- (e) generation service ----------------------------------------------

class _FakeGenerationRow:
    """A stand-in RoadmapGeneration row: plain attributes + a
    no-op save, so the service's tracking can be checked without
    the real model (owned by another worker)."""

    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)

    def save(self, update_fields=None):
        return None


class _FakeGenerationManager:
    def __init__(self):
        self.created = []

    def create(self, **kwargs):
        row = _FakeGenerationRow(**kwargs)
        self.created.append(row)
        return row


class _FakeGenerationModel:
    objects = _FakeGenerationManager()


def _patch_generation_model(monkeypatch):
    """Route _models.model("roadmaps", "RoadmapGeneration") to the
    fake above; every other lookup goes to the real registry."""
    import agents._models as models_module

    real_model = models_module.model

    def fake_model(app_label, model_name):
        if model_name == "RoadmapGeneration":
            return _FakeGenerationModel
        return real_model(app_label, model_name)

    monkeypatch.setattr(models_module, "model", fake_model)
    _FakeGenerationModel.objects = _FakeGenerationManager()


class TestGenerateRoadmapForUser:
    def test_happy_path_row_goes_queued_to_done(self, monkeypatch):
        user = make_user("gen-happy")
        _patch_generation_model(monkeypatch)
        research = {"live": None, "jobs": None, "tavily": [],
                    "stored_roadmap": None, "user_roadmap": None,
                    "sources_used": []}
        seen = {}

        def fake_research(goal, user=None):
            seen["goal"] = goal
            return research

        sentinel = object()

        def fake_build(user_arg, **kwargs):
            # The service must pass its research in, not research
            # twice.
            seen["research"] = kwargs.get("research")
            return sentinel

        monkeypatch.setattr("agents.roadmap_engine.research_roadmap",
                            fake_research)
        monkeypatch.setattr("agents.roadmap_engine.build_roadmap",
                            fake_build)
        roadmap = generate_roadmap_for_user(
            user, goal="Data Analyst", days=84, daily_minutes=60)
        assert roadmap is sentinel
        assert seen["goal"] == "Data Analyst"
        assert seen["research"] is research
        row = _FakeGenerationModel.objects.created[0]
        assert row.status == "done"
        assert row.roadmap is sentinel
        assert row.goal == "Data Analyst"
        assert [step["status"] for step in row.steps] == \
            ["done", "done", "done"]
        assert [step["label"] for step in row.steps] == \
            ["Searching the web", "Reading sources",
             "Building roadmap"]

    def test_happy_path_with_real_model_and_real_build(
            self, monkeypatch):
        """End to end with the REAL RoadmapGeneration row and a real
        (template, offline) build: the service tracks the row and
        links the roadmap it built. Research is stubbed so no
        network is touched; the Frontend Developer template builds
        fully offline, no LLM needed."""
        from roadmaps.models import Roadmap, RoadmapGeneration

        user = make_user("gen-real")
        monkeypatch.setattr(
            "agents.roadmap_engine.research_roadmap",
            lambda goal, user=None: {"live": None, "jobs": None,
                                     "tavily": [],
                                     "stored_roadmap": None,
                                     "user_roadmap": None,
                                     "sources_used": []})
        roadmap = generate_roadmap_for_user(
            user, goal="Frontend Developer", days=84,
            daily_minutes=60)
        assert isinstance(roadmap, Roadmap)
        assert roadmap.title == "Frontend Developer Roadmap"
        row = RoadmapGeneration.objects.filter(user=user).first()
        assert row is not None
        assert row.status == "done"
        assert row.roadmap_id == roadmap.id
        assert [step["status"] for step in row.steps] == \
            ["done", "done", "done"]

    def test_failure_path_row_failed_and_value_error(
            self, monkeypatch):
        user = make_user("gen-fail")
        _patch_generation_model(monkeypatch)
        monkeypatch.setattr(
            "agents.roadmap_engine.research_roadmap",
            lambda goal, user=None: {"live": None, "jobs": None,
                                     "tavily": [],
                                     "stored_roadmap": None,
                                     "user_roadmap": None,
                                     "sources_used": []})

        def fake_build(user_arg, **kwargs):
            raise ValueError("Could not draft a roadmap: no provider "
                             "answered.")

        monkeypatch.setattr("agents.roadmap_engine.build_roadmap",
                            fake_build)
        with pytest.raises(ValueError, match="no provider answered"):
            generate_roadmap_for_user(user, goal="Data Analyst",
                                      days=84, daily_minutes=60)
        row = _FakeGenerationModel.objects.created[0]
        assert row.status == "failed"
        assert "no provider answered" in row.error


# --- (f) research priority: Tavily first, stored roadmaps last --------

def _agent_row_milestones():
    """Milestones for a good agent-built stored row (Data Analyst):
    real item titles with real minutes on them."""
    return [{
        "title": "Agent Foundations",
        "description": "Built by the agent.",
        "items": [
            {"title": "Agent Topic One", "description": "Learn it.",
             "minutes": 120, "video_title": "", "video_channel": "",
             "video_url": "", "doc_title": "Agent guide",
             "doc_url": "https://example.org/agent-guide",
             "practice": "Practise it."},
            {"title": "Agent Topic Two", "description": "Learn it too.",
             "minutes": 90, "video_title": "", "video_channel": "",
             "video_url": "", "doc_title": "", "doc_url": "",
             "practice": "Practise it too."},
        ],
    }]


def _make_agent_row(key="data_analyst", milestones=None,
                    source="agent"):
    """An ACTIVE stored row for the goal (Data Analyst by default).

    `milestones` None means the good milestones above; pass [] for
    an empty row, or rough milestones to test the "not good"
    rule. `source` "uploaded" makes the same row NOT agent-built.
    """
    return StandardRoadmap.objects.create(
        key=key, title="Data Analyst Roadmap",
        keywords=["data analyst", "data analytics"],
        source=source, is_active=True,
        milestones=(milestones if milestones is not None
                    else _agent_row_milestones()),
        sources={"roadmap_sh": "https://roadmap.sh/data-analyst"})


def _fake_tavily_result():
    """A stubbed Tavily result: one source, one "used" entry."""
    return {
        "sources": [{"title": "T", "url": "https://example.org",
                     "content": "C"}],
        "sources_used": [{"kind": "tavily",
                          "url": "https://api.tavily.com/search",
                          "status": "used",
                          "detail": "search returned 1"}],
    }


def _offline_live(monkeypatch):
    """Stub the live fetches to return nothing (offline)."""
    monkeypatch.setattr(
        "knowledge.live_fetch.fetch_roadmap_sh",
        lambda goal: None)
    monkeypatch.setattr(
        "knowledge.live_fetch.fetch_job_requirements",
        lambda goal: None)


def _kinds(result):
    """{kind: status} for a research_roadmap() result."""
    return {entry["kind"]: entry["status"]
            for entry in result["sources_used"]}


def _stub_research(monkeypatch):
    """Stub research_roadmap to an empty offline result, so a
    build test never touches the network. The point of those
    tests is the build, not the research."""
    monkeypatch.setattr(
        "agents.roadmap_engine.research_roadmap",
        lambda goal, user=None: {
            "live": None, "jobs": None, "tavily": [],
            "stored_roadmap": None, "user_roadmap": None,
            "sources_used": []})


class TestResearchPriority:
    def test_agent_row_present_tavily_still_runs_first(
            self, monkeypatch):
        """Tavily-first (24 Nov 2026): a good stored roadmap exists
        AND Tavily returns sources — Tavily is still attempted
        first, its sources are in the result, and the stored
        roadmap is present only as supplementary reference."""
        _make_agent_row()
        tavily = Mock(return_value=_fake_tavily_result())
        live = Mock(return_value={
            "source_url": "https://roadmap.sh/data-analyst",
            "topics": [{"title": "T"}], "updated_at": "2026-01-01"})
        jobs = Mock(return_value={
            "source_url": "https://example.org/jobs",
            "site": "Example Jobs", "titles": ["Data Analyst"]})
        monkeypatch.setattr(
            "knowledge.tavily.research_with_tavily", tavily)
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_roadmap_sh", live)
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_job_requirements", jobs)
        result = research_roadmap("Data Analyst")
        # The vendored snapshot left the research chain entirely:
        # no "snapshot" key, no snapshot entry in sources_used.
        assert "snapshot" not in result
        assert "snapshot" not in _kinds(result)
        assert result["stored_roadmap"] is not None
        items = result["stored_roadmap"]["milestones"][0]["items"]
        assert items[0]["title"] == "Agent Topic One"
        # Tavily ran and its sources are used for the draft...
        assert len(result["tavily"]) == 1
        assert result["live"] is not None
        assert result["jobs"] is not None
        assert result["user_roadmap"] is None
        kinds = _kinds(result)
        assert kinds["stored roadmap (agent-built)"] == "used"
        assert kinds["tavily"] == "used"
        assert kinds["live roadmap.sh"] == "used"
        assert kinds["job listings"] == "used"
        # ...and the stored roadmap says supplementary, never
        # "web research skipped".
        detail = [entry["detail"] for entry in result["sources_used"]
                  if entry["kind"] == "stored roadmap (agent-built)"][0]
        assert "stored for reference" in detail
        assert "skipped" not in detail
        assert not any("skipped" in entry["detail"]
                       for entry in result["sources_used"])
        # Order: Tavily first, then live roadmap.sh, then jobs;
        # the stored entry comes after the web research.
        order = [entry["kind"] for entry in result["sources_used"]]
        assert order.index("tavily") < order.index("live roadmap.sh")
        assert (order.index("live roadmap.sh")
                < order.index("job listings"))
        assert (order.index("job listings")
                < order.index("stored roadmap (agent-built)"))
        tavily.assert_called_once_with("Data Analyst")
        live.assert_called_once()
        jobs.assert_called_once()

    def test_tavily_failure_falls_back_to_stored_no_crash(
            self, monkeypatch):
        """Tavily raising (a 429 in real life) never breaks the
        build: the failure is recorded, the stored roadmap and
        roadmap.sh still carry the build, nothing is fabricated."""
        _make_agent_row()
        monkeypatch.setattr(
            "knowledge.tavily.research_with_tavily",
            Mock(side_effect=Exception("HTTP 429")))
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_roadmap_sh",
            lambda goal: {"source_url":
                          "https://roadmap.sh/data-analyst",
                          "topics": [{"title": "T"}],
                          "updated_at": "2026-01-01"})
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_job_requirements",
            lambda goal: None)
        result = research_roadmap("Data Analyst")
        assert result["stored_roadmap"] is not None
        assert result["tavily"] == []
        assert result["live"] is not None
        kinds = _kinds(result)
        assert kinds["tavily"] == "failed"
        assert kinds["live roadmap.sh"] == "used"
        assert kinds["stored roadmap (agent-built)"] == "used"

    def test_no_key_with_stored_row_falls_back(self, monkeypatch):
        """No Tavily key + a stored row: Tavily is "missing" with
        a clear note, the build still proceeds from roadmap.sh
        and the stored roadmap — no crash, no skipped research."""
        _make_agent_row()
        monkeypatch.delenv("TAVILY_API_KEY", raising=False)
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_roadmap_sh",
            lambda goal: {"source_url":
                          "https://roadmap.sh/data-analyst",
                          "topics": [{"title": "T"}],
                          "updated_at": "2026-01-01"})
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_job_requirements",
            lambda goal: {"source_url": "https://example.org/jobs",
                          "site": "Example Jobs",
                          "titles": ["Data Analyst"]})
        result = research_roadmap("Data Analyst")
        kinds = _kinds(result)
        assert kinds["tavily"] == "missing"
        assert kinds["live roadmap.sh"] == "used"
        assert kinds["job listings"] == "used"
        assert result["stored_roadmap"] is not None
        assert result["tavily"] == []

    def test_fewer_than_five_tavily_sources_records_shortfall(
            self, monkeypatch):
        """Tavily returning 2 sources: the build proceeds, and
        sources_used records the shortfall plainly."""
        _make_agent_row()
        two_sources = {
            "sources": [
                {"title": "A", "url": "https://a.example.org",
                 "content": "A"},
                {"title": "B", "url": "https://b.example.org",
                 "content": "B"},
            ],
            "sources_used": [{"kind": "tavily",
                              "url": "https://api.tavily.com/search",
                              "status": "used",
                              "detail": "search returned 2"}],
        }
        monkeypatch.setattr(
            "knowledge.tavily.research_with_tavily",
            Mock(return_value=two_sources))
        _offline_live(monkeypatch)
        result = research_roadmap("Data Analyst")
        assert len(result["tavily"]) == 2
        assert result["stored_roadmap"] is not None
        assert any("only 2 distinct source" in entry["detail"]
                   for entry in result["sources_used"])
        # Nothing was padded to reach five.
        assert len(result["tavily"]) == 2

    def test_no_agent_row_tavily_runs_first(self, monkeypatch):
        tavily = Mock(return_value=_fake_tavily_result())
        monkeypatch.setattr(
            "knowledge.tavily.research_with_tavily", tavily)
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_roadmap_sh",
            lambda goal: {"source_url":
                          "https://roadmap.sh/data-analyst",
                          "topics": [{"title": "T"}],
                          "updated_at": "2026-01-01"})
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_job_requirements",
            lambda goal: {"source_url": "https://example.org/jobs",
                          "site": "Example Jobs",
                          "titles": ["Data Analyst"]})
        result = research_roadmap("Data Analyst")
        assert result["stored_roadmap"] is None
        assert len(result["tavily"]) == 1
        assert result["live"] is not None
        assert result["jobs"] is not None
        order = [entry["kind"] for entry in result["sources_used"]]
        assert order.index("tavily") < order.index("live roadmap.sh")
        assert (order.index("live roadmap.sh")
                < order.index("job listings"))
        # The stored roadmap is looked up last, as supplementary
        # reference — after the web research, never before it.
        assert (order.index("job listings")
                < order.index("stored roadmap"))
        assert _kinds(result)["stored roadmap"] == "missing"
        tavily.assert_called_once()

    def test_no_agent_row_no_key_tavily_missing_live_still_runs(
            self, monkeypatch):
        monkeypatch.delenv("TAVILY_API_KEY", raising=False)
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_roadmap_sh",
            lambda goal: {"source_url":
                          "https://roadmap.sh/data-analyst",
                          "topics": [{"title": "T"}],
                          "updated_at": "2026-01-01"})
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_job_requirements",
            lambda goal: {"source_url": "https://example.org/jobs",
                          "site": "Example Jobs",
                          "titles": ["Data Analyst"]})
        result = research_roadmap("Data Analyst")
        kinds = _kinds(result)
        assert kinds["tavily"] == "missing"
        assert kinds["live roadmap.sh"] == "used"
        assert kinds["job listings"] == "used"

    def test_empty_agent_row_treated_as_missing(self, monkeypatch):
        _make_agent_row(milestones=[])
        tavily = Mock(return_value=_fake_tavily_result())
        monkeypatch.setattr(
            "knowledge.tavily.research_with_tavily", tavily)
        _offline_live(monkeypatch)
        result = research_roadmap("Data Analyst")
        assert result["stored_roadmap"] is None
        assert _kinds(result)["stored roadmap"] == "missing"
        tavily.assert_called_once()

    def test_rough_agent_row_treated_as_missing(self, monkeypatch):
        # Items with no title and no minutes are not a real plan.
        rough = [{"title": "M", "description": "",
                  "items": [{"title": "   ", "description": "",
                             "minutes": 0, "video_title": "",
                             "video_channel": "", "video_url": "",
                             "doc_title": "", "doc_url": "",
                             "practice": ""}]}]
        _make_agent_row(milestones=rough)
        tavily = Mock(return_value=_fake_tavily_result())
        monkeypatch.setattr(
            "knowledge.tavily.research_with_tavily", tavily)
        _offline_live(monkeypatch)
        result = research_roadmap("Data Analyst")
        assert result["stored_roadmap"] is None
        assert _kinds(result)["stored roadmap"] == "missing"
        tavily.assert_called_once()

    def test_uploaded_row_is_not_agent_built(self, monkeypatch):
        # An uploaded row with the same key matches the goal, but
        # it is not agent-built — so it is NOT the research base.
        _make_agent_row(source="uploaded")
        tavily = Mock(return_value=_fake_tavily_result())
        monkeypatch.setattr(
            "knowledge.tavily.research_with_tavily", tavily)
        _offline_live(monkeypatch)
        result = research_roadmap("Data Analyst")
        assert result["stored_roadmap"] is None
        tavily.assert_called_once()


# --- (f) user roadmap ----------------------------------------------------

class TestResearchUserRoadmap:
    def _make_user_roadmap(self, user):
        roadmap = Roadmap.objects.create(
            user=user, title="Data Analyst Roadmap", total_days=84,
            status="Active")
        Milestone.objects.create(
            roadmap=roadmap, title="User Foundations", order=0,
            items=[{"title": "SQL basics",
                    "description": "Learn SQL.", "minutes": 60}])
        return roadmap

    def test_user_roadmap_found_tavily_still_runs_first(
            self, monkeypatch):
        """Tavily-first: the user's own roadmap exists AND Tavily
        returns sources — Tavily is still attempted first, and the
        user's roadmap is present only as supplementary reference."""
        user = make_user("user-roadmap")
        self._make_user_roadmap(user)
        tavily = Mock(return_value=_fake_tavily_result())
        live = Mock(return_value={
            "source_url": "https://roadmap.sh/data-analyst",
            "topics": [{"title": "T"}], "updated_at": "2026-01-01"})
        jobs = Mock(return_value={
            "source_url": "https://example.org/jobs",
            "site": "Example Jobs", "titles": ["Data Analyst"]})
        monkeypatch.setattr(
            "knowledge.tavily.research_with_tavily", tavily)
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_roadmap_sh", live)
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_job_requirements", jobs)
        result = research_roadmap("Data Analyst", user=user)
        assert result["user_roadmap"] is not None
        items = result["user_roadmap"]["milestones"][0]["items"]
        assert items[0]["title"] == "SQL basics"
        assert len(result["tavily"]) == 1
        assert result["live"] is not None
        assert result["jobs"] is not None
        kinds = _kinds(result)
        assert kinds["user roadmap"] == "used"
        assert kinds["stored roadmap"] == "missing"
        detail = [entry["detail"] for entry in result["sources_used"]
                  if entry["kind"] == "user roadmap"][0]
        assert "stored for reference" in detail
        assert "skipped" not in detail
        tavily.assert_called_once_with("Data Analyst")
        live.assert_called_once()
        jobs.assert_called_once()

    def test_no_user_passed_means_no_user_check(self, monkeypatch):
        user = make_user("user-roadmap-nouser")
        self._make_user_roadmap(user)
        tavily = Mock(return_value=_fake_tavily_result())
        monkeypatch.setattr(
            "knowledge.tavily.research_with_tavily", tavily)
        _offline_live(monkeypatch)
        result = research_roadmap("Data Analyst")
        assert result["user_roadmap"] is None
        assert "user roadmap" not in _kinds(result)
        tavily.assert_called_once()


# --- (f) draft grounding -------------------------------------------------

class TestDraftGroundingFromResearch:
    def test_draft_uses_db_roadmap_not_grounding_text(
            self, monkeypatch):
        calls = []
        grounding = Mock(return_value=(
            "See https://roadmap.sh/fake-snapshot-link "
            "for the structure."))
        monkeypatch.setattr(
            "knowledge.retrieve.grounding_text", grounding)

        def fake_ask(prompt, system=None, role="general", **kwargs):
            calls.append(prompt)
            return json.dumps(_valid_doc()), None, None, None

        monkeypatch.setattr("agents.llm.ask_llm_with_source", fake_ask)
        research = _research()
        research["stored_roadmap"] = {
            "title": "Data Analyst Roadmap",
            "keywords": ("data analyst",),
            "milestones": [{
                "title": "Agent Foundations",
                "description": "",
                "items": [
                    {"title": "Agent Topic One", "description": "",
                     "minutes": 120, "video_title": "",
                     "video_channel": "", "video_url": "",
                     "doc_title": "Agent guide",
                     "doc_url": "https://example.org/agent-guide",
                     "practice": ""},
                    {"title": "Agent Topic Two", "description": "",
                     "minutes": 90, "video_title": "",
                     "video_channel": "", "video_url": "",
                     "doc_title": "", "doc_url": "", "practice": ""},
                ],
            }],
            "sources": {"roadmap_sh":
                        "https://roadmap.sh/data-analyst"},
        }
        result = draft_phases_plan("Data Analyst", 84, research)
        assert result is not None
        assert result["roadmap_title"] == "Quantum Computing Roadmap"
        assert len(calls) == 1
        prompt = calls[0]
        # The stored roadmap is still there to cross-check...
        assert "Agent Foundations" in prompt
        assert "Agent Topic One" in prompt
        assert "Agent Topic Two" in prompt
        # ...but only as a cross-check: the prompt never tells
        # the model to keep its topics and their order, and the
        # Tavily research is named the PRIMARY grounding, with
        # merge / resolve-conflicts / cross-check instructions
        # and the job-requirements skills to cover.
        assert "keep these topics and their order" not in prompt
        assert "cross-checking ONLY" in prompt
        assert "PRIMARY grounding" in prompt
        assert "favouring recommendations that recur" in prompt
        assert "job-requirements skills employers want" in prompt
        # ...and the Tavily sources still ground it too.
        assert "The official Python tutorial." in prompt
        # The vendored grounding is never read, and its URLs
        # never reach the prompt.
        grounding.assert_not_called()
        assert "fake-snapshot-link" not in prompt


# --- (g) deletion: migration 0010 + command ------------------------------

class TestDeleteVendoredRoadmaps:
    def _seed_rows(self, user):
        """2 vendored + 1 agent + 1 uploaded row, 1 user roadmap."""
        StandardRoadmap.objects.create(
            key="vend-a", title="Vend A", keywords=["vend a"],
            source="vendored", is_active=True, milestones=[],
            sources={})
        StandardRoadmap.objects.create(
            key="vend-b", title="Vend B", keywords=["vend b"],
            source="vendored", is_active=True, milestones=[],
            sources={})
        StandardRoadmap.objects.create(
            key="agent-a", title="Agent A", keywords=["agent a"],
            source="agent", is_active=True,
            milestones=_agent_row_milestones(), sources={})
        StandardRoadmap.objects.create(
            key="up-a", title="Up A", keywords=["up a"],
            source="uploaded", is_active=True,
            milestones=_agent_row_milestones(), sources={})
        Roadmap.objects.create(user=user,
                               title="Data Analyst Roadmap",
                               total_days=84, status="Active")

    def test_migration_forward_deletes_vendored_only(self):
        import importlib

        from django.apps import apps as django_apps

        user = make_user("del-migration")
        # Migration 0010 already ran when the test DB was built:
        # no vendored rows are left from the seed.
        assert StandardRoadmap.objects.filter(
            source="vendored").count() == 0
        self._seed_rows(user)
        module = importlib.import_module(
            "roadmaps.migrations.0010_delete_vendored_standard_roadmaps")
        module.delete_vendored_rows(django_apps, None)
        assert StandardRoadmap.objects.filter(
            source="vendored").count() == 0
        assert StandardRoadmap.objects.filter(
            source="agent").count() == 1
        assert StandardRoadmap.objects.filter(
            source="uploaded").count() == 1
        # The user's own roadmap is never touched.
        assert Roadmap.objects.filter(user=user).count() == 1
        # Re-running is a no-op.
        module.delete_vendored_rows(django_apps, None)
        assert StandardRoadmap.objects.count() == 2

    def test_management_command_deletes_vendored_and_prints_count(
            self, capsys):
        from django.core.management import call_command

        user = make_user("del-command")
        self._seed_rows(user)
        call_command("delete_vendored_roadmaps")
        out = capsys.readouterr().out
        assert "Deleted 2 vendored StandardRoadmap row(s)" in out
        assert StandardRoadmap.objects.filter(
            source="vendored").count() == 0
        assert StandardRoadmap.objects.filter(
            source="agent").count() == 1
        assert StandardRoadmap.objects.filter(
            source="uploaded").count() == 1
        assert Roadmap.objects.filter(user=user).count() == 1


# --- (g) standard build: no snapshot fallback any more --------------

class TestStandardBuildNoSnapshotFallback:
    def test_standard_build_for_qa_now_refuses(self, monkeypatch):
        from agents.roadmap_engine import all_templates, match_template

        user = make_user("std-qa")
        # No template and no stored row for QA any more: the
        # vendored rows are gone, and the curated templates never
        # covered QA.
        assert "qa" not in all_templates()
        assert match_template("QA Engineer") == (None, None)
        _stub_research(monkeypatch)
        # The vendored snapshot files are not library entries, so
        # a standard build for a vendored-only goal is a plain
        # error now — build customised instead. (The customised
        # branch still builds QA from the snapshot; only the
        # standard branch lost the fallback.)
        with pytest.raises(ValueError, match="no industry-standard"):
            build_roadmap(user, goal="QA Engineer",
                          build_mode="standard")

    def test_standard_build_for_agent_built_row_works(
            self, monkeypatch):
        # A goal with NO hardcoded template but a good agent-built
        # stored row still builds as a standard roadmap: the row
        # IS the template (match_template finds it by keyword).
        _make_agent_row(key="quantum-computing",
                        milestones=_agent_row_milestones(),
                        source="agent")
        # The helper above titles the row "Data Analyst Roadmap";
        # fix the title/keywords to the goal under test.
        row = StandardRoadmap.objects.get(key="quantum-computing")
        row.title = "Quantum Computing Roadmap"
        row.keywords = ["quantum computing"]
        row.save(update_fields=["title", "keywords"])
        user = make_user("std-agent-row")
        _stub_research(monkeypatch)
        roadmap = build_roadmap(user, goal="Quantum Computing",
                                build_mode="standard")
        assert roadmap is not None
        assert roadmap.standard_key == "quantum-computing"
        assert roadmap.build_mode == "standard"
        assert roadmap.total_days == 84
        titles = [item["title"] for milestone in roadmap.milestones.all()
                  for item in (milestone.items or [])]
        assert "Agent Topic One" in titles
        assert "Agent Topic Two" in titles

    def test_standard_build_for_hardcoded_template_works(
            self, monkeypatch):
        # A goal with a hardcoded template still builds as a
        # standard roadmap, exactly as before.
        user = make_user("std-frontend")
        _stub_research(monkeypatch)
        roadmap = build_roadmap(user, goal="Frontend Developer",
                                build_mode="standard")
        assert roadmap is not None
        assert roadmap.standard_key == "frontend"
        assert roadmap.build_mode == "standard"
        assert roadmap.total_days == 84
        assert roadmap.milestones.count() > 0


# --- (h) generation rows: one row per build ------------------------------

class TestGenerationRowReuse:
    def test_passed_row_is_reused_one_row_total(self, monkeypatch):
        user = make_user("gen-row-reuse")
        _stub_research(monkeypatch)
        # The API view's row: created before the build, no steps
        # yet — exactly what POST /roadmaps/generate/ makes.
        row = RoadmapGeneration.objects.create(
            user=user, goal="Frontend Developer", status="queued",
            current_step="", steps=[], roadmap=None, error="")
        roadmap = generate_roadmap_for_user(
            user, goal="Frontend Developer", days=84,
            daily_minutes=60, generation_row=row)
        assert roadmap is not None
        assert RoadmapGeneration.objects.filter(user=user).count() == 1
        row.refresh_from_db()
        assert row.status == "done"
        assert row.roadmap_id == roadmap.id
        assert [step["status"] for step in row.steps] == [
            "done", "done", "done"]

    def test_no_row_passed_creates_exactly_one_row(self, monkeypatch):
        user = make_user("gen-row-fresh")
        _stub_research(monkeypatch)
        roadmap = generate_roadmap_for_user(
            user, goal="Frontend Developer", days=84,
            daily_minutes=60)
        assert roadmap is not None
        rows = list(RoadmapGeneration.objects.filter(user=user))
        assert len(rows) == 1
        assert rows[0].status == "done"
        assert rows[0].roadmap_id == roadmap.id
        assert [step["status"] for step in rows[0].steps] == [
            "done", "done", "done"]
