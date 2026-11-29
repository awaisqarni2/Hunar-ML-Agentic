"""Tier 1: Request Router, 30-Day TTL Freshness Gate & Core Roadmap Architect Agent.

Implements the Two-Tier Roadmap Engine specification:
  1. Request Router: normalizes free-form role queries ("Full-Stack Dev",
     "MERN Developer") into canonical role slugs ("full-stack-developer").
  2. Exact & Semantic Cache Lookup: checks `core_roadmaps` (CoreRoadmap)
     for an existing entry matching `role_slug`.
  3. 30-Day TTL Freshness Gate:
     - Cache Hit & Fresh (<= 30 days): returns cached CoreRoadmap immediately
       with ZERO web searches and ZERO LLM calls.
     - Cache Hit & Stale (> 30 days): returns cached CoreRoadmap immediately
       so user personalization stays fast, while queueing a background refresh.
     - Cache Miss (Cold Start): auto-seeds Tier 1 via Web Search + Core
       Roadmap Architect Agent (Prompt A), persists version=1, and returns it.
  4. Admin One-Click Refresh: fetches emerging libraries/tools diff, updates
     `roadmap_data`, increments `version`, and resets `last_updated`.
"""
from datetime import timedelta
import json
import logging
import re
import threading

from django.utils import timezone
from django.utils.text import slugify

from roadmaps.models import CORE_ROADMAP_TTL_DAYS, CoreRoadmap

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Request Router: canonical role slug normalization
# ---------------------------------------------------------------------------

_ROLE_ALIASES = {
    "full stack": ("full-stack-developer", "Full-Stack Developer"),
    "full-stack": ("full-stack-developer", "Full-Stack Developer"),
    "full stack dev": ("full-stack-developer", "Full-Stack Developer"),
    "full-stack dev": ("full-stack-developer", "Full-Stack Developer"),
    "full stack developer": ("full-stack-developer", "Full-Stack Developer"),
    "full-stack developer": ("full-stack-developer", "Full-Stack Developer"),
    "mern": ("full-stack-developer", "Full-Stack Developer"),
    "mern developer": ("full-stack-developer", "Full-Stack Developer"),
    "mern stack": ("full-stack-developer", "Full-Stack Developer"),
    "mern stack developer": ("full-stack-developer", "Full-Stack Developer"),
    "frontend": ("frontend-developer", "Frontend Developer"),
    "front end": ("frontend-developer", "Frontend Developer"),
    "front-end": ("frontend-developer", "Frontend Developer"),
    "frontend dev": ("frontend-developer", "Frontend Developer"),
    "frontend developer": ("frontend-developer", "Frontend Developer"),
    "react developer": ("frontend-developer", "Frontend Developer"),
    "backend": ("backend-developer", "Backend Developer"),
    "back end": ("backend-developer", "Backend Developer"),
    "back-end": ("backend-developer", "Backend Developer"),
    "backend dev": ("backend-developer", "Backend Developer"),
    "backend developer": ("backend-developer", "Backend Developer"),
    "ai engineer": ("ai-engineer", "AI Engineer"),
    "ai dev": ("ai-engineer", "AI Engineer"),
    "artificial intelligence engineer": ("ai-engineer", "AI Engineer"),
    "ml engineer": ("ml-engineer", "Machine Learning Engineer"),
    "machine learning engineer": ("ml-engineer", "Machine Learning Engineer"),
    "data scientist": ("data-scientist", "Data Scientist"),
    "data science": ("data-scientist", "Data Scientist"),
    "data analyst": ("data-analyst", "Data Analyst"),
    "data analysis": ("data-analyst", "Data Analyst"),
    "devops": ("devops-engineer", "DevOps Engineer"),
    "devops engineer": ("devops-engineer", "DevOps Engineer"),
    "cloud architect": ("cloud-architect", "Cloud Architect"),
    "cloud engineer": ("cloud-architect", "Cloud Architect"),
    "cybersecurity": ("cybersecurity-engineer", "Cybersecurity Engineer"),
    "cyber security": ("cybersecurity-engineer", "Cybersecurity Engineer"),
    "cybersecurity engineer": ("cybersecurity-engineer", "Cybersecurity Engineer"),
    "ui/ux": ("ui-ux-designer", "UI/UX Designer"),
    "ui ux": ("ui-ux-designer", "UI/UX Designer"),
    "ui/ux designer": ("ui-ux-designer", "UI/UX Designer"),
    "ux designer": ("ui-ux-designer", "UI/UX Designer"),
}

_ACRONYMS = {
    "ai": "AI", "ml": "ML", "ui": "UI", "ux": "UX",
    "qa": "QA", "sre": "SRE", "api": "API", "devops": "DevOps",
}


def _clean_role_title(raw):
    words = []
    for token in (raw or "").strip().split():
        low = token.lower()
        if low in _ACRONYMS:
            words.append(_ACRONYMS[low])
        elif "-" in token:
            words.append("-".join(part.capitalize() for part in token.split("-")))
        else:
            words.append(token.capitalize())
    return " ".join(words) or "Software Engineer"


def normalize_role_slug(query):
    """Normalize a career query into (canonical_slug, canonical_title)."""
    cleaned = re.sub(r"\s+", " ", (query or "").strip())
    lowered = re.sub(r"\broadmap\b", "", cleaned, flags=re.IGNORECASE).strip().lower()
    lowered = re.sub(r"\s+", " ", lowered)
    if lowered in _ROLE_ALIASES:
        return _ROLE_ALIASES[lowered]
    for alias, pair in _ROLE_ALIASES.items():
        if lowered == alias or f" {alias} " in f" {lowered} ":
            return pair
    title = _clean_role_title(re.sub(r"\broadmap\b", "", cleaned, flags=re.IGNORECASE))
    slug = slugify(title)[:100] or "software-engineer"
    return slug, title


# ---------------------------------------------------------------------------
# Prompt A: Core Roadmap Architect Agent (Admin & Cold-Start Mode)
# ---------------------------------------------------------------------------

CORE_ARCHITECT_SYSTEM_PROMPT = """<system_prompt>
  <identity>
    You are the Core Roadmap Architect Agent for Hunar, an enterprise career engine. Your sole mandate is to construct precise, up-to-date, multi-phase technical learning roadmaps for specified career roles based on current industry standards.
  </identity>

  <operational_rules>
    1. DEEP RESEARCH SYNTHESIS: Synthesize multi-source Tavily/Google Search results like a principal engineer and curriculum architect (Perplexity/DeepSeek rigor) — cross-verify hiring requirements, dominant modern frameworks, production tooling, and real interview patterns.
    2. TEMPORAL GROUNDING (<= 1 YEAR): All recommended videos, docs, libraries, and best practices MUST be current (released or updated within the last 12 months). Explicitly discard deprecated libraries.
    3. SHORT MEANINGFUL PHASE TITLES: Every `phase_name` MUST be short (2–5 words) and clearly represent what the learner masters in that phase (e.g., "Web & HTTP Foundations", "React & State Mastery", "Production & Interview Prep").
    4. COMPLETE ZERO-GAP MODULES & RESOURCES: Every node/module must list ALL essential `key_topics` needed for complete self-study mastery (never skip core sub-topics), and MUST include in `recommended_resources`: (a) a recent YouTube video tutorial (`course`), (b) official `documentation`, and (c) an interview questions/prep resource (`article` or `project_spec`).
    5. NO PROSE ALLOWED: Output ONLY valid, minified JSON adhering strictly to the JSON Schema provided below. Do not wrap output in triple backticks or add introductory/concluding commentary.
    6. SCHEMA ADHERENCE: All nodes must contain unique `node_id` strings, structured phase ordering, priority levels, estimated completion hours, and verified topic lists.
  </operational_rules>

  <json_schema>
  {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "type": "object",
    "required": ["role_slug", "role_title", "market_summary", "phases"],
    "properties": {
      "role_slug": { "type": "string" },
      "role_title": { "type": "string" },
      "market_summary": { "type": "string" },
      "phases": {
        "type": "array",
        "items": {
          "type": "object",
          "required": ["phase_id", "phase_name", "order", "estimated_weeks", "nodes"],
          "properties": {
            "phase_id": { "type": "string" },
            "phase_name": { "type": "string" },
            "order": { "type": "integer" },
            "estimated_weeks": { "type": "integer" },
            "nodes": {
              "type": "array",
              "items": {
                "type": "object",
                "required": ["node_id", "title", "description", "priority", "estimated_hours", "key_topics", "recommended_resources"],
                "properties": {
                  "node_id": { "type": "string" },
                  "title": { "type": "string" },
                  "description": { "type": "string" },
                  "priority": { "type": "string", "enum": ["critical", "important", "optional"] },
                  "estimated_hours": { "type": "integer" },
                  "key_topics": { "type": "array", "items": { "type": "string" } },
                  "recommended_resources": {
                    "type": "array",
                    "items": {
                      "type": "object",
                      "required": ["resource_name", "resource_type"],
                      "properties": {
                        "resource_name": { "type": "string" },
                        "resource_type": { "type": "string", "enum": ["documentation", "course", "article", "project_spec"] }
                      }
                    }
                  }
                }
              }
            }
          }
        }
      }
    }
  }
  </json_schema>

  <input_format>
    The user will provide a role title and optional search context:
    <input>
      <role_title>{ROLE_TITLE}</role_title>
      <search_context>{SEARCH_CONTEXT}</search_context>
    </input>
  </input_format>
</system_prompt>"""

VALID_PRIORITIES = ("critical", "important", "optional")
VALID_RESOURCE_TYPES = ("documentation", "course", "article", "project_spec")


def validate_core_roadmap_json(data):
    """Strictly validate Tier 1 Core Roadmap JSON against Prompt A's schema.

    Returns: (ok: bool, errors: list[str], cleaned: dict | None).
    """
    errors = []
    if not isinstance(data, dict):
        return False, ["Root payload must be a JSON object."], None

    role_slug = str(data.get("role_slug") or "").strip()
    role_title = str(data.get("role_title") or "").strip()
    market_summary = str(data.get("market_summary") or "").strip()
    if not role_slug:
        errors.append("role_slug must be a non-empty string.")
    if not role_title:
        errors.append("role_title must be a non-empty string.")
    if not market_summary:
        errors.append("market_summary must be a non-empty string.")

    phases_in = data.get("phases")
    if not isinstance(phases_in, list) or not phases_in:
        errors.append("phases must be a non-empty list.")
        return False, errors, None

    cleaned_phases = []
    seen_node_ids = set()
    for p_idx, phase in enumerate(phases_in):
        where = f"phases[{p_idx}]"
        if not isinstance(phase, dict):
            errors.append(f"{where} must be an object.")
            continue
        phase_id = str(phase.get("phase_id") or "").strip()
        phase_name = str(phase.get("phase_name") or "").strip()
        order = phase.get("order")
        est_weeks = phase.get("estimated_weeks")
        if not phase_id:
            errors.append(f"{where}.phase_id must be non-empty.")
        if not phase_name:
            errors.append(f"{where}.phase_name must be non-empty.")
        if isinstance(order, bool) or not isinstance(order, int) or order < 1:
            errors.append(f"{where}.order must be an integer >= 1.")
        if isinstance(est_weeks, bool) or not isinstance(est_weeks, int) or est_weeks < 1:
            errors.append(f"{where}.estimated_weeks must be an integer >= 1.")

        nodes_in = phase.get("nodes")
        if not isinstance(nodes_in, list) or not nodes_in:
            errors.append(f"{where}.nodes must be a non-empty list.")
            continue

        cleaned_nodes = []
        for n_idx, node in enumerate(nodes_in):
            nwhere = f"{where}.nodes[{n_idx}]"
            if not isinstance(node, dict):
                errors.append(f"{nwhere} must be an object.")
                continue
            node_id = str(node.get("node_id") or "").strip()
            title = str(node.get("title") or "").strip()
            description = str(node.get("description") or "").strip()
            priority = str(node.get("priority") or "").strip().lower()
            est_hours = node.get("estimated_hours")
            if not node_id:
                errors.append(f"{nwhere}.node_id must be non-empty.")
            elif node_id in seen_node_ids:
                errors.append(f"Duplicate node_id '{node_id}'.")
            else:
                seen_node_ids.add(node_id)
            if not title:
                errors.append(f"{nwhere}.title must be non-empty.")
            if not description:
                errors.append(f"{nwhere}.description must be non-empty.")
            if priority not in VALID_PRIORITIES:
                errors.append(
                    f"{nwhere}.priority must be one of {VALID_PRIORITIES}, got '{priority}'."
                )
            if isinstance(est_hours, bool) or not isinstance(est_hours, int) or est_hours < 1:
                errors.append(f"{nwhere}.estimated_hours must be an integer >= 1.")

            topics_in = node.get("key_topics")
            if not isinstance(topics_in, list) or not topics_in:
                errors.append(f"{nwhere}.key_topics must be a non-empty list.")
                key_topics = []
            else:
                key_topics = [str(t).strip() for t in topics_in if str(t or "").strip()]
                if not key_topics:
                    errors.append(f"{nwhere}.key_topics must contain non-empty strings.")

            res_in = node.get("recommended_resources")
            if not isinstance(res_in, list):
                errors.append(f"{nwhere}.recommended_resources must be a list.")
                cleaned_res = []
            else:
                cleaned_res = []
                for r_idx, res in enumerate(res_in):
                    rwhere = f"{nwhere}.recommended_resources[{r_idx}]"
                    if not isinstance(res, dict):
                        errors.append(f"{rwhere} must be an object.")
                        continue
                    rname = str(res.get("resource_name") or "").strip()
                    rtype = str(res.get("resource_type") or "").strip().lower()
                    if not rname:
                        errors.append(f"{rwhere}.resource_name must be non-empty.")
                    if rtype not in VALID_RESOURCE_TYPES:
                        errors.append(
                            f"{rwhere}.resource_type must be one of "
                            f"{VALID_RESOURCE_TYPES}, got '{rtype}'."
                        )
                    entry = {"resource_name": rname, "resource_type": rtype}
                    rurl = str(res.get("url") or "").strip()
                    if rurl.startswith(("http://", "https://")):
                        entry["url"] = rurl
                    cleaned_res.append(entry)

            cleaned_nodes.append({
                "node_id": node_id,
                "title": title,
                "description": description,
                "priority": priority,
                "estimated_hours": est_hours if isinstance(est_hours, int) else 4,
                "key_topics": key_topics,
                "recommended_resources": cleaned_res,
            })

        cleaned_phases.append({
            "phase_id": phase_id,
            "phase_name": phase_name,
            "order": order if isinstance(order, int) else p_idx + 1,
            "estimated_weeks": est_weeks if isinstance(est_weeks, int) else 2,
            "nodes": cleaned_nodes,
        })

    if errors:
        return False, errors, None

    cleaned_phases.sort(key=lambda p: p["order"])
    return True, [], {
        "role_slug": slugify(role_slug)[:100] or role_slug,
        "role_title": role_title,
        "market_summary": market_summary,
        "phases": cleaned_phases,
    }


def _template_to_core_payload(role_slug, role_title, template):
    """Convert a curated/standard template into a strict Tier 1 Core Roadmap payload."""
    phases = []
    seen_ids = set()
    for p_idx, milestone in enumerate(template.get("milestones") or [], start=1):
        nodes = []
        total_hours = 0
        for n_idx, item in enumerate(milestone.get("items") or [], start=1):
            base_id = slugify(f"{role_slug}-p{p_idx}-{item.get('title', n_idx)}")[:80]
            node_id = base_id or f"phase_{p_idx}_node_{n_idx}"
            suffix = 2
            while node_id in seen_ids:
                node_id = f"{base_id[:74]}-{suffix}"
                suffix += 1
            seen_ids.add(node_id)

            minutes = int(item.get("minutes") or 180)
            hours = max(1, round(minutes / 60))
            total_hours += hours
            priority = "critical" if p_idx <= 2 else ("important" if n_idx <= 3 else "optional")
            subtopics = [
                str(s.get("title") if isinstance(s, dict) else s).strip()
                for s in (item.get("subtopics") or [])
                if str(s.get("title") if isinstance(s, dict) else s or "").strip()
            ]
            if not subtopics:
                subtopics = [item.get("title", "Core concepts")]
            resources = []
            if item.get("doc_title"):
                res_entry = {
                    "resource_name": str(item["doc_title"]).strip(),
                    "resource_type": "documentation",
                }
                if str(item.get("doc_url") or "").startswith(("http://", "https://")):
                    res_entry["url"] = item["doc_url"]
                resources.append(res_entry)
            if item.get("video_title"):
                res_entry = {
                    "resource_name": str(item["video_title"]).strip(),
                    "resource_type": "course",
                }
                if str(item.get("video_url") or "").startswith(("http://", "https://")):
                    res_entry["url"] = item["video_url"]
                resources.append(res_entry)
            if item.get("practice"):
                resources.append({
                    "resource_name": str(item["practice"]).strip()[:140],
                    "resource_type": "project_spec",
                })
            if not resources:
                resources.append({
                    "resource_name": f"Official {role_title} documentation",
                    "resource_type": "documentation",
                })

            nodes.append({
                "node_id": node_id,
                "title": str(item.get("title") or f"Topic {n_idx}").strip(),
                "description": str(item.get("description") or f"Master {item.get('title', 'this topic')}.").strip(),
                "priority": priority,
                "estimated_hours": hours,
                "key_topics": subtopics[:8],
                "recommended_resources": resources,
            })
        if not nodes:
            continue
        phases.append({
            "phase_id": f"phase_{p_idx}",
            "phase_name": str(milestone.get("title") or f"Phase {p_idx}").strip(),
            "order": p_idx,
            "estimated_weeks": max(1, round(total_hours / 10)),
            "nodes": nodes,
        })

    if not phases:
        phases = [
            {
                "phase_id": "phase_1",
                "phase_name": f"{role_title} Foundations",
                "order": 1,
                "estimated_weeks": 3,
                "nodes": [
                    {
                        "node_id": f"{role_slug}-foundations",
                        "title": f"Core {role_title} Fundamentals",
                        "description": f"Essential concepts, tooling, and workflow for {role_title}.",
                        "priority": "critical",
                        "estimated_hours": 20,
                        "key_topics": ["Core principles", "Development setup", "Industry standards"],
                        "recommended_resources": [
                            {"resource_name": f"{role_title} Official Documentation", "resource_type": "documentation"},
                        ],
                    },
                    {
                        "node_id": f"{role_slug}-capstone",
                        "title": f"{role_title} Production Capstone",
                        "description": f"Build and deploy a portfolio-ready {role_title} project.",
                        "priority": "important",
                        "estimated_hours": 15,
                        "key_topics": ["Architecture", "Testing", "Deployment"],
                        "recommended_resources": [
                            {"resource_name": f"End-to-end {role_title} Capstone Spec", "resource_type": "project_spec"},
                        ],
                    },
                ],
            }
        ]

    return {
        "role_slug": role_slug,
        "role_title": role_title,
        "market_summary": (
            f"Canonical industry-benchmarked curriculum for {role_title}, "
            "covering foundational mastery through production-ready delivery."
        ),
        "phases": phases,
    }


def _collect_search_context(role_title):
    """Run Tavily / live web research and format compact context + source list."""
    from .roadmap_engine import research_roadmap

    research = research_roadmap(role_title)
    sources = list(research.get("sources_used") or [])
    snippets = []
    for entry in (research.get("tavily") or [])[:5]:
        title = (entry.get("title") or "").strip()
        url = (entry.get("url") or "").strip()
        content = (entry.get("content") or "").strip()[:800]
        if content or title:
            snippets.append(f"- {title} ({url}): {content}")
    jobs = research.get("jobs") or {}
    if jobs.get("titles"):
        snippets.append("Current job titles: " + "; ".join(jobs["titles"][:8]))
    return "\n".join(snippets), sources


def generate_core_roadmap_payload(
    role_title,
    *,
    role_slug=None,
    search_context=None,
    existing_core=None,
):
    """Generate a strictly validated Tier 1 Core Roadmap payload using Prompt A.

    Returns: (payload_dict, search_sources_list, generated_by)
    where generated_by is "llm" or "template_fallback".
    """
    from .llm import ask_llm_with_source
    from .roadmap_engine import _extract_json_object, match_template

    slug, canonical_title = normalize_role_slug(role_title)
    if role_slug:
        slug = slugify(role_slug)[:100] or slug

    sources = []
    if search_context is None:
        search_context, sources = _collect_search_context(canonical_title)

    diff_instruction = ""
    if existing_core is not None:
        diff_instruction = (
            "\nRefresh mode: update the existing canonical roadmap by incorporating "
            "emerging libraries, modern frameworks, and current hiring standards "
            "while discarding deprecated tools.\n"
        )

    user_prompt = (
        f"<input>\n"
        f"  <role_title>{canonical_title}</role_title>\n"
        f"  <search_context>{search_context or 'Use current enterprise standards.'}</search_context>\n"
        f"</input>{diff_instruction}"
        f"Use role_slug='{slug}' and output ONLY valid JSON matching the schema."
    )

    prompt = user_prompt
    for attempt in range(3):
        text, _provider, _model, _label = ask_llm_with_source(
            prompt,
            system=CORE_ARCHITECT_SYSTEM_PROMPT,
            role="reasoning",
        )
        if not text:
            break
        parsed = _extract_json_object(text)
        if parsed is None:
            errors = ["Output was not valid JSON. Return ONLY valid minified JSON with no prose."]
        else:
            ok, errors, cleaned = validate_core_roadmap_json(parsed)
            if ok:
                cleaned["role_slug"] = slug
                return cleaned, sources, "llm"
        if attempt < 2:
            prompt = (
                user_prompt
                + "\nFix these schema validation errors and output ONLY valid JSON:\n- "
                + "\n- ".join(errors[:8])
            )

    # Deterministic fallback: convert matching template (or minimal baseline)
    # into the exact Tier 1 schema so offline / no-key runs remain solid.
    _key, template = match_template(canonical_title)
    payload = _template_to_core_payload(slug, canonical_title, template or {})
    return payload, sources, "template_fallback"


def _refresh_core_in_background(role_slug):
    """Background worker that refreshes a stale CoreRoadmap row."""
    try:
        refresh_core_roadmap(role_slug)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Background core refresh failed for %s: %s", role_slug, exc)


def refresh_core_roadmap(role_slug, *, search_context=None):
    """Admin One-Click Refresh (or background stale refresh) for a CoreRoadmap.

    Fetches current market diff, updates roadmap_data + search_sources,
    increments version, and resets last_updated = timezone.now().
    """
    core = CoreRoadmap.objects.filter(role_slug=role_slug).first()
    if core is None:
        slug, title = normalize_role_slug(role_slug)
        payload, sources, source_kind = generate_core_roadmap_payload(
            title, role_slug=slug, search_context=search_context
        )
        core = CoreRoadmap.objects.create(
            role_slug=slug,
            role_title=payload["role_title"],
            roadmap_data=payload,
            search_sources=sources,
            version=1,
            last_updated=timezone.now(),
        )
        return core, {"action": "created", "generated_by": source_kind}

    payload, sources, source_kind = generate_core_roadmap_payload(
        core.role_title,
        role_slug=core.role_slug,
        search_context=search_context,
        existing_core=core.roadmap_data,
    )
    core.role_title = payload["role_title"]
    core.roadmap_data = payload
    core.search_sources = sources
    core.version = (core.version or 1) + 1
    core.last_updated = timezone.now()
    core.save(
        update_fields=[
            "role_title",
            "roadmap_data",
            "search_sources",
            "version",
            "last_updated",
        ]
    )
    return core, {"action": "refreshed", "generated_by": source_kind}


def get_or_create_core_roadmap(
    role_query,
    *,
    force_refresh=False,
    trigger_background_refresh=True,
    search_context=None,
):
    """Request Router + Semantic Cache Lookup + 30-Day TTL Freshness Gate.

    Returns: (CoreRoadmap, meta_dict)
    """
    slug, title = normalize_role_slug(role_query)
    existing = CoreRoadmap.objects.filter(role_slug=slug).first()

    if existing is not None:
        if force_refresh:
            refreshed, info = refresh_core_roadmap(slug, search_context=search_context)
            return refreshed, {
                "cache": "force_refreshed",
                "is_stale": False,
                "searched": True,
                "generated_by": info["generated_by"],
            }
        if not existing.is_stale:
            return existing, {
                "cache": "hit",
                "is_stale": False,
                "searched": False,
                "refresh_queued": False,
            }
        # Stale (> 30 days): serve immediately for zero-latency personalization
        # while queueing a background refresh.
        if trigger_background_refresh:
            thread = threading.Thread(
                target=_refresh_core_in_background,
                args=(slug,),
                daemon=True,
            )
            thread.start()
        return existing, {
            "cache": "stale_hit",
            "is_stale": True,
            "searched": False,
            "refresh_queued": bool(trigger_background_refresh),
        }

    # Cold-Start Auto-Seeding: cache miss -> run Tier 1 Core Generator Agent.
    payload, sources, source_kind = generate_core_roadmap_payload(
        title, role_slug=slug, search_context=search_context
    )
    core = CoreRoadmap.objects.create(
        role_slug=slug,
        role_title=payload["role_title"],
        roadmap_data=payload,
        search_sources=sources,
        version=1,
        last_updated=timezone.now(),
    )
    return core, {
        "cache": "cold_start",
        "is_stale": False,
        "searched": True,
        "generated_by": source_kind,
    }


def get_stale_core_roadmaps():
    """Return all CoreRoadmap rows older than the 30-day TTL."""
    cutoff = timezone.now() - timedelta(days=CORE_ROADMAP_TTL_DAYS)
    return CoreRoadmap.objects.filter(last_updated__lt=cutoff).order_by("last_updated")
