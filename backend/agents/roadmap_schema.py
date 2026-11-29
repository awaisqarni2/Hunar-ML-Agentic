"""The roadmap JSON schema: the ONE definition of a valid plan.

What it does: defines the shape the LLM must draft a roadmap in
(phases -> modules -> topics + resources) and validates it —
plain dataclasses + one validator function, NO Pydantic (the repo
has none, and one small validator does not need a library). The
frontend uses roadmap_json_schema() as the shared definition of
the same shape, so the contract lives in this ONE file: change a
rule here and the backend validator, the LLM prompt shape and the
frontend schema all agree.

The shape, exactly:
  roadmap_title, goal, summary, estimated_duration_weeks,
  sources [{title, url}],
  phases [{phase_number, title, description, duration_weeks,
           modules [{module_number, title, description,
                      estimated_hours,
                      difficulty beginner|intermediate|advanced,
                      prerequisites [], topics [], resources
                      [{title, url, type
                        video|article|course|docs|book|project,
                        is_free}],
                      outcomes [], project (optional, "" or absent)}]}]

Rules (all enforced by validate_roadmap_json, each with a plain
error string — see _RULES at the bottom of the validator):
- phases non-empty; 3–6 modules per phase; 4–10 topics per module;
  at least 2 resources per module.
- No empty fields: title / description / summary / topics /
  resource entries must all be non-blank.
- No placeholder text: "lorem", "TODO", "example.com",
  "placeholder", "xxx" anywhere in the text.
- No duplicate module titles across the whole roadmap.
- difficulty in the 3 allowed values; resource type in the 6.
- Every resource URL is http(s), AND when allowed_urls is given
  it must be one of those URLs — an unverified URL is an error,
  never silently kept (the LLM may only use resources the
  research actually found).

The EDIT path is different: validate_roadmap_json_for_edit (below)
checks a roadmap an admin is editing, and stored roadmaps were
NOT built to the new-build counts — the old milestones/days
pipeline made 7 phases of 1 module each, modules with 1–3 topics
or 1 resource, items with no description or 0 hours. So the edit
validator checks structural integrity only (non-empty titles and
topics, no placeholders, no duplicate module titles, real URLs,
valid difficulty / resource types) and does NOT impose the
new-build minimums (3–6 modules, 4–10 topics, ≥2 resources) or
require a description or positive hours. The strict validator
above stays strict: new generates still go through it (see
roadmap_engine.draft_phases_plan), so a legacy-shaped draft can
never be generated — it can only be edited.

Receives: a parsed JSON dict (+ the allowed URL set). Returns:
(ok, errors, cleaned) — cleaned is the normalised dict (same
shape, strings stripped, unknown keys dropped) when ok, else
None. Never raises.
"""
import re
from dataclasses import asdict, dataclass, field

# The allowed values, in ONE place each: the validator, the JSON
# Schema below, and the LLM prompt all read these, so a new value
# is one edit, not three.
DIFFICULTIES = ("beginner", "intermediate", "advanced")
RESOURCE_TYPES = ("video", "article", "course", "docs", "book",
                  "project")

# Module / topic / resource counts: a phase with fewer than 3
# modules is a stub, more than 6 is a dump; a module with fewer
# than 4 topics has nothing to study, more than 10 is a list, not
# a plan; fewer than 2 resources leaves the learner with nowhere
# to go when one link dies.
MIN_MODULES_PER_PHASE = 3
MAX_MODULES_PER_PHASE = 6
MIN_TOPICS_PER_MODULE = 4
MAX_TOPICS_PER_MODULE = 10
MIN_RESOURCES_PER_MODULE = 2

# Placeholder words: text the LLM writes when it is stalling
# instead of drafting. "todo" matches as a whole word only, so a
# real topic like "Build a todo app" is not needed here — in
# practice the draft prompt tells the model to write real content,
# and a lone TODO is the placeholder this catches.
_PLACEHOLDER_WORDS = ("lorem", "example.com", "placeholder", "xxx")
_PLACEHOLDER_WORD_RE = re.compile(r"\btodo\b", re.IGNORECASE)
_URL_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)


@dataclass
class RoadmapResource:
    """One learning resource inside a module (see the shape above)."""
    title: str = ""
    url: str = ""
    type: str = ""
    is_free: bool = True


@dataclass
class RoadmapModule:
    """One module inside a phase: topics to learn + resources."""
    module_number: int = 0
    title: str = ""
    description: str = ""
    estimated_hours: float = 0
    difficulty: str = ""
    prerequisites: list = field(default_factory=list)
    topics: list = field(default_factory=list)
    resources: list = field(default_factory=list)
    outcomes: list = field(default_factory=list)
    project: str = ""


@dataclass
class RoadmapPhase:
    """One phase of the roadmap: 3–6 modules, in learning order."""
    phase_number: int = 0
    title: str = ""
    description: str = ""
    duration_weeks: int = 0
    modules: list = field(default_factory=list)


@dataclass
class RoadmapPlan:
    """A whole validated roadmap, in the schema shape."""
    roadmap_title: str = ""
    goal: str = ""
    summary: str = ""
    estimated_duration_weeks: int = 0
    sources: list = field(default_factory=list)
    phases: list = field(default_factory=list)


def roadmap_json_schema():
    """The JSON Schema for the roadmap shape (shared definition).

    Receives: nothing. Returns: a plain dict — the JSON Schema
    for the shape above, with the same counts and enums the
    validator enforces. The frontend reads this as the shared
    definition; the LLM prompt pastes a shorter human-readable
    version of the same shape (see draft_phases_plan).
    """
    resource_schema = {
        "type": "object",
        "required": ["title", "url", "type"],
        "properties": {
            "title": {"type": "string", "minLength": 1},
            "url": {"type": "string", "format": "uri"},
            "type": {"type": "string", "enum": list(RESOURCE_TYPES)},
            "is_free": {"type": "boolean"},
        },
    }
    module_schema = {
        "type": "object",
        "required": ["module_number", "title", "description",
                     "estimated_hours", "difficulty", "prerequisites",
                     "topics", "resources", "outcomes"],
        "properties": {
            "module_number": {"type": "integer"},
            "title": {"type": "string", "minLength": 1},
            "description": {"type": "string", "minLength": 1},
            "estimated_hours": {"type": "number", "exclusiveMinimum": 0},
            "difficulty": {"type": "string",
                           "enum": list(DIFFICULTIES)},
            "prerequisites": {"type": "array",
                              "items": {"type": "string",
                                        "minLength": 1}},
            "topics": {"type": "array",
                       "minItems": MIN_TOPICS_PER_MODULE,
                       "maxItems": MAX_TOPICS_PER_MODULE,
                       "items": {"type": "string", "minLength": 1}},
            "resources": {"type": "array",
                          "minItems": MIN_RESOURCES_PER_MODULE,
                          "items": resource_schema},
            "outcomes": {"type": "array",
                         "items": {"type": "string", "minLength": 1}},
            "project": {"type": "string"},
        },
    }
    phase_schema = {
        "type": "object",
        "required": ["phase_number", "title", "description",
                     "duration_weeks", "modules"],
        "properties": {
            "phase_number": {"type": "integer"},
            "title": {"type": "string", "minLength": 1},
            "description": {"type": "string", "minLength": 1},
            "duration_weeks": {"type": "integer", "minimum": 1},
            "modules": {"type": "array",
                        "minItems": MIN_MODULES_PER_PHASE,
                        "maxItems": MAX_MODULES_PER_PHASE,
                        "items": module_schema},
        },
    }
    return {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "title": "Hunar roadmap",
        "type": "object",
        "required": ["roadmap_title", "goal", "summary",
                     "estimated_duration_weeks", "sources", "phases"],
        "properties": {
            "roadmap_title": {"type": "string", "minLength": 1},
            "goal": {"type": "string", "minLength": 1},
            "summary": {"type": "string", "minLength": 1},
            "estimated_duration_weeks": {"type": "integer",
                                         "minimum": 1},
            "sources": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["title", "url"],
                    "properties": {
                        "title": {"type": "string", "minLength": 1},
                        "url": {"type": "string", "format": "uri"},
                    },
                },
            },
            "phases": {"type": "array", "minItems": 1,
                       "items": phase_schema},
        },
    }


# --- small checks, one per rule, so each error names its rule -------

def _is_blank(value):
    """True when a value is not a non-empty string."""
    return not isinstance(value, str) or not value.strip()


def _placeholder_in(text):
    """The placeholder word found in a string, or "" when clean.

    Receives: any string. Returns: the offending word ("lorem",
    "TODO", "example.com", "placeholder", "xxx"), or "" — so the
    error can name exactly what was rejected.
    """
    lowered = (text or "").lower()
    for word in _PLACEHOLDER_WORDS:
        if word in lowered:
            return word
    if _PLACEHOLDER_WORD_RE.search(text or ""):
        return "TODO"
    return ""


def _check_text(errors, where, value):
    """Blank / placeholder check for one text field.

    Receives: the error list, where the field lives ("Phase 1,
    module 2, title"), and its value. Appends a plain error when
    the field is blank or holds placeholder text. Returns: the
    stripped value ("" when blank).
    """
    if _is_blank(value):
        errors.append(f"{where} must not be empty.")
        return ""
    stripped = value.strip()
    bad = _placeholder_in(stripped)
    if bad:
        errors.append(f"{where} looks like a placeholder "
                      f"(found {bad!r}) — write real content.")
    return stripped


def _check_string_list(errors, where, value):
    """Blank / placeholder check for a list of strings.

    Receives: the error list, where the list lives, and its value.
    Appends an error when it is not a list, or any entry is blank
    or placeholder text. Returns: the stripped list ([] when bad).
    """
    if not isinstance(value, list):
        errors.append(f"{where} must be a list.")
        return []
    cleaned = []
    for position, entry in enumerate(value):
        cleaned.append(_check_text(
            errors, f"{where}[{position + 1}]", entry))
    return cleaned


def _check_optional_text(errors, where, value):
    """Placeholder check for a text field that may be empty.

    Receives: the error list, where the field lives, and its
    value. Unlike _check_text, a blank value is fine here (the
    edit validator allows an empty description — legacy items
    often have none); a non-blank value must still be real text,
    not a placeholder. Returns: the stripped value ("" when
    blank).
    """
    if _is_blank(value):
        return ""
    stripped = value.strip()
    bad = _placeholder_in(stripped)
    if bad:
        errors.append(f"{where} looks like a placeholder "
                      f"(found {bad!r}) — write real content.")
    return stripped


def validate_roadmap_json(data, allowed_urls=None):
    """Validate a roadmap dict against the schema shape.

    Receives: the parsed JSON dict, plus allowed_urls (a set of
    URLs the research actually found — when given, every resource
    URL must be in it). Returns: (ok, errors, cleaned) — ok True
    with the normalised dict when every rule passes, else False
    with plain error strings and cleaned None. Never raises: a
    non-dict, a wrong type, or a missing key is an error, not an
    exception.
    """
    errors = []
    if not isinstance(data, dict):
        return False, ["Roadmap must be a JSON object."], None

    # The top level: title, goal, summary, duration, sources.
    title = _check_text(errors, "roadmap_title",
                        data.get("roadmap_title"))
    goal = _check_text(errors, "goal", data.get("goal"))
    summary = _check_text(errors, "summary", data.get("summary"))
    weeks = data.get("estimated_duration_weeks")
    if isinstance(weeks, bool) or not isinstance(weeks, int) \
            or weeks < 1:
        errors.append("estimated_duration_weeks must be a whole "
                      "number of weeks, at least 1.")
        weeks = 0
    sources_in = data.get("sources")
    sources = []
    if sources_in is None:
        sources = []
    elif not isinstance(sources_in, list):
        errors.append("sources must be a list.")
    else:
        for position, entry in enumerate(sources_in):
            where = f"sources[{position + 1}]"
            if not isinstance(entry, dict):
                errors.append(f"{where} must be an object with a "
                              "title and a url.")
                continue
            entry_title = _check_text(errors, f"{where} title",
                                      entry.get("title"))
            entry_url = (entry.get("url") or "")
            if _is_blank(entry_url):
                errors.append(f"{where} url must not be empty.")
            elif not _URL_RE.match(entry_url.strip()):
                errors.append(f"{where} url must start with "
                              "http:// or https://.")
            sources.append({"title": entry_title,
                            "url": entry_url.strip()
                            if isinstance(entry_url, str) else ""})

    # Phases: non-empty, each with 3–6 modules.
    phases_in = data.get("phases")
    if not isinstance(phases_in, list) or not phases_in:
        errors.append("phases must be a non-empty list.")
        return False, errors, None
    phases = []
    seen_module_titles = set()
    for phase_pos, phase_in in enumerate(phases_in):
        where = f"Phase {phase_pos + 1}"
        if not isinstance(phase_in, dict):
            errors.append(f"{where} must be an object.")
            continue
        phase_number = phase_in.get("phase_number")
        if isinstance(phase_number, bool) \
                or not isinstance(phase_number, int):
            errors.append(f"{where} phase_number must be a whole "
                          "number.")
            phase_number = phase_pos + 1
        phase_title = _check_text(errors, f"{where} title",
                                  phase_in.get("title"))
        phase_desc = _check_text(errors, f"{where} description",
                                 phase_in.get("description"))
        duration = phase_in.get("duration_weeks")
        if isinstance(duration, bool) or not isinstance(duration, int) \
                or duration < 1:
            errors.append(f"{where} duration_weeks must be a whole "
                          "number of weeks, at least 1.")
            duration = 0
        modules_in = phase_in.get("modules")
        if not isinstance(modules_in, list):
            errors.append(f"{where} modules must be a list of "
                          f"{MIN_MODULES_PER_PHASE} to "
                          f"{MAX_MODULES_PER_PHASE} modules.")
            modules_in = []
        elif not MIN_MODULES_PER_PHASE <= len(modules_in) \
                <= MAX_MODULES_PER_PHASE:
            errors.append(
                f"{where} must have {MIN_MODULES_PER_PHASE} to "
                f"{MAX_MODULES_PER_PHASE} modules, not "
                f"{len(modules_in)}.")
        modules = []
        for mod_pos, mod_in in enumerate(modules_in):
            mwhere = f"{where}, module {mod_pos + 1}"
            if not isinstance(mod_in, dict):
                errors.append(f"{mwhere} must be an object.")
                continue
            mod_number = mod_in.get("module_number")
            if isinstance(mod_number, bool) \
                    or not isinstance(mod_number, int):
                errors.append(f"{mwhere} module_number must be a "
                              "whole number.")
                mod_number = mod_pos + 1
            mod_title = _check_text(errors, f"{mwhere} title",
                                    mod_in.get("title"))
            mod_desc = _check_text(errors, f"{mwhere} description",
                                   mod_in.get("description"))
            # Duplicate module titles, across the whole roadmap:
            # two modules with the same name would become two
            # identical day items after mapping, and the learner
            # could not tell them apart.
            key = mod_title.lower()
            if mod_title and key in seen_module_titles:
                errors.append(f"Duplicate module title: "
                              f"{mod_title!r} appears more than once.")
            elif mod_title:
                seen_module_titles.add(key)
            hours = mod_in.get("estimated_hours")
            if isinstance(hours, bool) \
                    or not isinstance(hours, (int, float)) \
                    or hours <= 0:
                errors.append(f"{mwhere} estimated_hours must be a "
                              "number above 0.")
                hours = 0
            difficulty = (mod_in.get("difficulty") or "")
            if difficulty not in DIFFICULTIES:
                errors.append(
                    f"{mwhere} difficulty must be one of "
                    f"{', '.join(DIFFICULTIES)}, not "
                    f"{difficulty!r}.")
                difficulty = ""
            prereqs = _check_string_list(
                errors, f"{mwhere} prerequisites",
                mod_in.get("prerequisites"))
            topics_in = mod_in.get("topics")
            if not isinstance(topics_in, list):
                errors.append(f"{mwhere} topics must be a list of "
                              f"{MIN_TOPICS_PER_MODULE} to "
                              f"{MAX_TOPICS_PER_MODULE} topics.")
                topics_in = []
            elif not MIN_TOPICS_PER_MODULE <= len(topics_in) \
                    <= MAX_TOPICS_PER_MODULE:
                errors.append(
                    f"{mwhere} must have {MIN_TOPICS_PER_MODULE} "
                    f"to {MAX_TOPICS_PER_MODULE} topics, not "
                    f"{len(topics_in)}.")
            topics = _check_string_list(errors, f"{mwhere} topics",
                                        topics_in)
            resources_in = mod_in.get("resources")
            if not isinstance(resources_in, list):
                errors.append(f"{mwhere} resources must be a list "
                              "of at least "
                              f"{MIN_RESOURCES_PER_MODULE} resources.")
                resources_in = []
            elif len(resources_in) < MIN_RESOURCES_PER_MODULE:
                errors.append(
                    f"{mwhere} must have at least "
                    f"{MIN_RESOURCES_PER_MODULE} resources, not "
                    f"{len(resources_in)}.")
            resources = []
            for res_pos, res_in in enumerate(resources_in):
                rwhere = f"{mwhere}, resource {res_pos + 1}"
                if not isinstance(res_in, dict):
                    errors.append(f"{rwhere} must be an object.")
                    continue
                res_title = _check_text(errors, f"{rwhere} title",
                                        res_in.get("title"))
                res_url = (res_in.get("url") or "")
                if _is_blank(res_url):
                    errors.append(f"{rwhere} url must not be empty.")
                    res_url = ""
                else:
                    res_url = res_url.strip()
                    if not _URL_RE.match(res_url):
                        errors.append(f"{rwhere} url must start "
                                      "with http:// or https://.")
                    elif allowed_urls is not None \
                            and res_url not in allowed_urls:
                        # The one hard grounding rule: a resource
                        # the research never found is an invented
                        # link, and it is rejected — never silently
                        # kept, never swapped for a guess.
                        errors.append(
                            f"{rwhere} url is not one of the "
                            "researched sources — use only "
                            "resources found in the research.")
                res_type = (res_in.get("type") or "")
                if res_type not in RESOURCE_TYPES:
                    errors.append(
                        f"{rwhere} type must be one of "
                        f"{', '.join(RESOURCE_TYPES)}, not "
                        f"{res_type!r}.")
                    res_type = ""
                is_free = res_in.get("is_free", True)
                if not isinstance(is_free, bool):
                    is_free = bool(is_free)
                resources.append(RoadmapResource(
                    title=res_title, url=res_url, type=res_type,
                    is_free=is_free))
            outcomes = _check_string_list(
                errors, f"{mwhere} outcomes", mod_in.get("outcomes"))
            # project is optional: "" or absent is fine; when
            # present it must still be real text, not a placeholder.
            project_raw = mod_in.get("project", "")
            if project_raw is None:
                project_raw = ""
            if not isinstance(project_raw, str):
                errors.append(f"{mwhere} project must be text.")
                project = ""
            elif not project_raw.strip():
                project = ""
            else:
                project = _check_text(errors, f"{mwhere} project",
                                      project_raw)
            modules.append(RoadmapModule(
                module_number=mod_number, title=mod_title,
                description=mod_desc, estimated_hours=hours,
                difficulty=difficulty, prerequisites=prereqs,
                topics=topics,
                resources=[asdict(res) for res in resources],
                outcomes=outcomes, project=project))
        phases.append(RoadmapPhase(
            phase_number=phase_number, title=phase_title,
            description=phase_desc, duration_weeks=duration,
            modules=[asdict(mod) for mod in modules]))

    if errors:
        return False, errors, None
    cleaned = asdict(RoadmapPlan(
        roadmap_title=title, goal=goal, summary=summary,
        estimated_duration_weeks=weeks, sources=sources,
        phases=phases))
    return True, [], cleaned


def validate_roadmap_json_for_edit(data):
    """Validate an admin's edited roadmap JSON (the EDIT path).

    Receives: the parsed JSON dict (no allowed_urls — an admin
    editing by hand supplies their own links, the same as an
    upload, so there is no research set to check against).
    Returns: (ok, errors, cleaned), the same shape as
    validate_roadmap_json, so the admin view can use the cleaned
    dict unchanged. Never raises.

    Why this is a separate validator instead of loosening the
    strict one: stored roadmaps were built by the old
    milestones/days pipeline and were never built to the
    new-build counts — 7 phases of 1 module each, modules with
    1–3 topics or 1 resource, items with no description or 0
    hours. The strict validator would reject every one of them,
    so even a title-only edit could never save. This validator
    accepts a stored roadmap's own existing shape and checks
    structural integrity only:
    - non-empty roadmap / phase / module titles and topics;
    - no placeholder text anywhere;
    - no duplicate module titles across the whole roadmap;
    - every resource URL is a real http(s) URL, every resource
      type and difficulty a valid value.
    It does NOT impose the new-build counts (3–6 modules per
    phase, 4–10 topics per module, at least 2 resources per
    module), does NOT require a description (legacy items often
    have none), and does NOT require positive hours (a 0-hour
    item still maps to a 60-minute day item — see
    phases_to_template). New generates still go through the
    strict validator, so nothing here can loosen a fresh build.
    """
    errors = []
    if not isinstance(data, dict):
        return False, ["Roadmap must be a JSON object."], None

    # The top level: same as the strict validator — a title, a
    # goal and a summary are real content, never blank.
    title = _check_text(errors, "roadmap_title",
                        data.get("roadmap_title"))
    goal = _check_text(errors, "goal", data.get("goal"))
    summary = _check_text(errors, "summary", data.get("summary"))
    weeks = data.get("estimated_duration_weeks")
    if isinstance(weeks, bool) or not isinstance(weeks, int) \
            or weeks < 1:
        errors.append("estimated_duration_weeks must be a whole "
                      "number of weeks, at least 1.")
        weeks = 0
    sources_in = data.get("sources")
    sources = []
    if sources_in is None:
        sources = []
    elif not isinstance(sources_in, list):
        errors.append("sources must be a list.")
    else:
        for position, entry in enumerate(sources_in):
            where = f"sources[{position + 1}]"
            if not isinstance(entry, dict):
                errors.append(f"{where} must be an object with a "
                              "title and a url.")
                continue
            entry_title = _check_text(errors, f"{where} title",
                                      entry.get("title"))
            entry_url = (entry.get("url") or "")
            if _is_blank(entry_url):
                errors.append(f"{where} url must not be empty.")
            elif not _URL_RE.match(entry_url.strip()):
                errors.append(f"{where} url must start with "
                              "http:// or https://.")
            sources.append({"title": entry_title,
                            "url": entry_url.strip()
                            if isinstance(entry_url, str) else ""})

    # Phases: non-empty, each with at least 1 module — no
    # minimum of 3, no maximum of 6: a stored roadmap's phases
    # are its own shape, and the edit must accept them as they
    # are. A phase title must be real; its description may be
    # empty (legacy milestones often have none).
    phases_in = data.get("phases")
    if not isinstance(phases_in, list) or not phases_in:
        errors.append("phases must be a non-empty list.")
        return False, errors, None
    phases = []
    seen_module_titles = set()
    for phase_pos, phase_in in enumerate(phases_in):
        where = f"Phase {phase_pos + 1}"
        if not isinstance(phase_in, dict):
            errors.append(f"{where} must be an object.")
            continue
        phase_number = phase_in.get("phase_number")
        if isinstance(phase_number, bool) \
                or not isinstance(phase_number, int):
            errors.append(f"{where} phase_number must be a whole "
                          "number.")
            phase_number = phase_pos + 1
        phase_title = _check_text(errors, f"{where} title",
                                  phase_in.get("title"))
        phase_desc = _check_optional_text(
            errors, f"{where} description",
            phase_in.get("description"))
        duration = phase_in.get("duration_weeks")
        if isinstance(duration, bool) or not isinstance(duration, int) \
                or duration < 1:
            errors.append(f"{where} duration_weeks must be a whole "
                          "number of weeks, at least 1.")
            duration = 0
        modules_in = phase_in.get("modules")
        if not isinstance(modules_in, list) or not modules_in:
            errors.append(f"{where} must have at least 1 module.")
            modules_in = []
        modules = []
        for mod_pos, mod_in in enumerate(modules_in):
            mwhere = f"{where}, module {mod_pos + 1}"
            if not isinstance(mod_in, dict):
                errors.append(f"{mwhere} must be an object.")
                continue
            mod_number = mod_in.get("module_number")
            if isinstance(mod_number, bool) \
                    or not isinstance(mod_number, int):
                errors.append(f"{mwhere} module_number must be a "
                              "whole number.")
                mod_number = mod_pos + 1
            mod_title = _check_text(errors, f"{mwhere} title",
                                    mod_in.get("title"))
            # A module description may be empty (legacy items
            # often have none); when present it must be real.
            mod_desc = _check_optional_text(
                errors, f"{mwhere} description",
                mod_in.get("description"))
            # Duplicate module titles, across the whole roadmap:
            # two modules with the same name would become two
            # identical day items after mapping, and the learner
            # could not tell them apart.
            key = mod_title.lower()
            if mod_title and key in seen_module_titles:
                errors.append(f"Duplicate module title: "
                              f"{mod_title!r} appears more than once.")
            elif mod_title:
                seen_module_titles.add(key)
            # Hours may be 0 (a legacy item with no minutes) —
            # phases_to_template still maps it to a 60-minute day
            # item — but it must be a number, never text.
            hours = mod_in.get("estimated_hours")
            if isinstance(hours, bool) \
                    or not isinstance(hours, (int, float)) \
                    or hours < 0:
                errors.append(f"{mwhere} estimated_hours must be a "
                              "number, 0 or above.")
                hours = 0
            difficulty = (mod_in.get("difficulty") or "")
            if difficulty not in DIFFICULTIES:
                errors.append(
                    f"{mwhere} difficulty must be one of "
                    f"{', '.join(DIFFICULTIES)}, not "
                    f"{difficulty!r}.")
                difficulty = ""
            prereqs = _check_string_list(
                errors, f"{mwhere} prerequisites",
                mod_in.get("prerequisites"))
            # Topics: at least 1, no maximum — a stored module's
            # topic list is its own shape. Every topic must still
            # be real, non-empty text.
            topics_in = mod_in.get("topics")
            if not isinstance(topics_in, list) or not topics_in:
                errors.append(f"{mwhere} must have at least 1 "
                              "topic.")
                topics_in = []
            topics = _check_string_list(errors, f"{mwhere} topics",
                                        topics_in)
            # Resources: any count, even 0 — a legacy module may
            # carry no links at all. Every resource that IS there
            # must still be a real link of a valid type.
            resources_in = mod_in.get("resources")
            if resources_in is None:
                resources_in = []
            if not isinstance(resources_in, list):
                errors.append(f"{mwhere} resources must be a list.")
                resources_in = []
            resources = []
            for res_pos, res_in in enumerate(resources_in):
                rwhere = f"{mwhere}, resource {res_pos + 1}"
                if not isinstance(res_in, dict):
                    errors.append(f"{rwhere} must be an object.")
                    continue
                res_title = _check_text(errors, f"{rwhere} title",
                                        res_in.get("title"))
                res_url = (res_in.get("url") or "")
                if _is_blank(res_url):
                    errors.append(f"{rwhere} url must not be empty.")
                    res_url = ""
                else:
                    res_url = res_url.strip()
                    if not _URL_RE.match(res_url):
                        errors.append(f"{rwhere} url must start "
                                      "with http:// or https://.")
                res_type = (res_in.get("type") or "")
                if res_type not in RESOURCE_TYPES:
                    errors.append(
                        f"{rwhere} type must be one of "
                        f"{', '.join(RESOURCE_TYPES)}, not "
                        f"{res_type!r}.")
                    res_type = ""
                is_free = res_in.get("is_free", True)
                if not isinstance(is_free, bool):
                    is_free = bool(is_free)
                resources.append(RoadmapResource(
                    title=res_title, url=res_url, type=res_type,
                    is_free=is_free))
            outcomes = _check_string_list(
                errors, f"{mwhere} outcomes", mod_in.get("outcomes"))
            # project is optional: "" or absent is fine; when
            # present it must still be real text, not a placeholder.
            project_raw = mod_in.get("project", "")
            if project_raw is None:
                project_raw = ""
            if not isinstance(project_raw, str):
                errors.append(f"{mwhere} project must be text.")
                project = ""
            elif not project_raw.strip():
                project = ""
            else:
                project = _check_text(errors, f"{mwhere} project",
                                      project_raw)
            modules.append(RoadmapModule(
                module_number=mod_number, title=mod_title,
                description=mod_desc, estimated_hours=hours,
                difficulty=difficulty, prerequisites=prereqs,
                topics=topics,
                resources=[asdict(res) for res in resources],
                outcomes=outcomes, project=project))
        phases.append(RoadmapPhase(
            phase_number=phase_number, title=phase_title,
            description=phase_desc, duration_weeks=duration,
            modules=[asdict(mod) for mod in modules]))

    if errors:
        return False, errors, None
    cleaned = asdict(RoadmapPlan(
        roadmap_title=title, goal=goal, summary=summary,
        estimated_duration_weeks=weeks, sources=sources,
        phases=phases))
    return True, [], cleaned
