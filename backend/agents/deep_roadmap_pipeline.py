"""Deep-Reasoning 9-Stage Async Roadmap Pipeline (LangGraph subgraph + fallback).

What it does:
Runs a Claude/DeepSeek-R1-style multi-stage research and reasoning pipeline to
turn ANY user goal into a verified, evidence-backed, date-free day-by-day
learning roadmap:
  Stage 1: Goal Understanding
  Stage 2: Competency Decomposition (role="reasoning", Pydantic)
  Stage 3: Deep Parallel Research (Tavily-first, 8-15 queries, >=8 sources + fallback)
  Stage 4: Success-Path Learning ("Proven Path" from >=5 real accounts, role="reasoning")
  Stage 5: Synthesis & Dependency Ordering (role="reasoning")
  Stage 6: Plan Generation — Phases -> Modules -> Tasks (role="reasoning")
  Stage 7: Self-Critique Loop (max 2 iterations, role="reasoning")
  Stage 8: Deterministic Day Scheduling (pure Python, zero calendar dates)
  Stage 9: Strict Validation & Save (archives old on replace, creates DailyTasks)

Writes live progress to the `RoadmapGeneration` row across all 10 user-facing
steps (`percent`, `current_step`, `steps`, `notes`, `reasoning_summary`), checks
`cancelled` between stages, logs token estimates to `AgentLog` (never chat text
or secrets), and runs on LangGraph `StateGraph` with a plain-function fallback.
"""
from datetime import date as _date
import hashlib
import json
import re
from typing import Any, Dict, List, Optional

from django.core.cache import cache
from django.utils import timezone
from pydantic import BaseModel, Field, ValidationError

from . import _models
from .scheduler import schedule_roadmap_days, topological_order_modules

try:
    from langgraph.graph import END, START, StateGraph
    from typing_extensions import TypedDict

    _LANGGRAPH_OK = True
except Exception:  # noqa: BLE001
    _LANGGRAPH_OK = False


# Exact 10 live progress steps shown to the user (Section 3)
DEEP_PIPELINE_STEPS = (
    "Understanding your goal",
    "Mapping required skills",
    "Searching the web",
    "Reading sources",
    "Learning from successful people",
    "Ordering & prioritising",
    "Building phases & modules",
    "Reviewing my own plan",
    "Scheduling days",
    "Done",
)

_STEP_PERCENTS = (8, 18, 30, 42, 54, 66, 78, 88, 95, 100)


class GenerationCancelled(Exception):
    """Raised cleanly between stages when the user cancels a build."""


# ---------------------------------------------------------------------------
# Pydantic v2 structured schemas for each reasoning stage
# ---------------------------------------------------------------------------

class GoalUnderstandingSchema(BaseModel):
    target_outcome: str = Field(min_length=1)
    domain: str = "General"
    target_role: str = ""
    target_level: str = "Beginner"
    success_definition: str = ""
    is_career_goal: bool = True
    known_skills: List[str] = Field(default_factory=list)


class CompetencyTreeSchema(BaseModel):
    hard_skills: List[str] = Field(default_factory=list)
    tools: List[str] = Field(default_factory=list)
    theory: List[str] = Field(default_factory=list)
    soft_skills: List[str] = Field(default_factory=list)
    portfolio_projects: List[str] = Field(default_factory=list)
    credentials_certifications: List[str] = Field(default_factory=list)
    networking: List[str] = Field(default_factory=list)
    job_search_skills: List[str] = Field(default_factory=list)
    unknown_unknowns: List[str] = Field(default_factory=list)
    research_questions: List[str] = Field(default_factory=list)


class ProvenEvidenceItem(BaseModel):
    source_url: str = ""
    claim: str = Field(min_length=1)


class ProvenPathSchema(BaseModel):
    common_sequence: List[str] = Field(default_factory=list)
    typical_duration_range: str = ""
    must_have_projects: List[str] = Field(default_factory=list)
    frequent_mistakes: List[str] = Field(default_factory=list)
    differentiators: List[str] = Field(default_factory=list)
    accounts_analyzed: int = 0
    confidence: str = "medium"
    confidence_note: str = ""
    evidence: List[ProvenEvidenceItem] = Field(default_factory=list)


class OrderedSkillItem(BaseModel):
    title: str = Field(min_length=1)
    category: str = "hard_skill"
    prerequisites: List[str] = Field(default_factory=list)
    must_have: bool = True
    priority_score: float = 1.0
    already_known: bool = False
    why_this: str = ""


class SynthesisSchema(BaseModel):
    ordered_skills: List[OrderedSkillItem] = Field(default_factory=list)
    conflicts_resolved: List[str] = Field(default_factory=list)


class ResourceSchema(BaseModel):
    title: str = Field(min_length=1)
    url: str = ""
    type: str = "docs"
    is_free: bool = True
    is_search_suggestion: bool = False
    search_query: str = ""


class AtomicTaskSchema(BaseModel):
    title: str = Field(min_length=1)
    est_minutes: int = Field(default=30, ge=5, le=120)
    type: str = "learn"
    resource_links: List[str] = Field(default_factory=list)
    completion_criteria: str = ""


class PlanModuleSchema(BaseModel):
    module_number: int = 1
    title: str = Field(min_length=1)
    description: str = ""
    difficulty: str = "beginner"
    estimated_hours: float = Field(default=3.0, gt=0)
    prerequisites: List[str] = Field(default_factory=list)
    why_this: str = ""
    must_have: bool = True
    topics: List[str] = Field(default_factory=list)
    resources: List[ResourceSchema] = Field(default_factory=list)
    outcomes: List[str] = Field(default_factory=list)
    project: str = ""
    tasks: List[AtomicTaskSchema] = Field(default_factory=list)


class PlanPhaseSchema(BaseModel):
    phase_number: int = 1
    title: str = Field(min_length=1)
    description: str = ""
    objective: str = ""
    outcome: str = ""
    exit_criteria: str = ""
    checkpoint_project: str = ""
    modules: List[PlanModuleSchema] = Field(min_length=1)


class GeneratedPlanSchema(BaseModel):
    roadmap_title: str = Field(min_length=1)
    goal: str = Field(min_length=1)
    summary: str = ""
    phases: List[PlanPhaseSchema] = Field(min_length=1)


class CritiquePatchSchema(BaseModel):
    phase_number: int = 1
    action: str = "add_task"  # add_task | add_module | update_why
    module_title: str = ""
    title: str = ""
    est_minutes: int = 30
    type: str = "learn"
    why_this: str = ""


class CritiqueReportSchema(BaseModel):
    passed: bool = True
    defects: List[str] = Field(default_factory=list)
    patches: List[CritiquePatchSchema] = Field(default_factory=list)
    reasoning_summary: str = ""


# ---------------------------------------------------------------------------
# Progress tracking & token logging helpers
# ---------------------------------------------------------------------------

def initial_deep_steps():
    """Fresh 10-step checklist for a RoadmapGeneration row."""
    return [{"label": label, "status": "pending", "note": ""} for label in DEEP_PIPELINE_STEPS]


def _check_cancelled(gen_row):
    """Reload cancelled flag from DB; raise GenerationCancelled if user cancelled."""
    if gen_row is None or not getattr(gen_row, "id", None):
        return
    RoadmapGeneration = _models.model("roadmaps", "RoadmapGeneration")
    if RoadmapGeneration is None:
        return
    try:
        cancelled = RoadmapGeneration.objects.filter(id=gen_row.id).values_list(
            "cancelled", flat=True
        ).first()
        if cancelled:
            raise GenerationCancelled("Build cancelled by user.")
    except GenerationCancelled:
        raise
    except Exception:
        pass


def _update_step(gen_row, idx, status, note="", notes_patch=None):
    """Write live progress for step `idx` onto the RoadmapGeneration row."""
    if gen_row is None:
        return
    try:
        steps = list(gen_row.steps or [])
        if len(steps) != len(DEEP_PIPELINE_STEPS):
            steps = initial_deep_steps()
        if 0 <= idx < len(steps):
            steps[idx]["status"] = status
            if note:
                steps[idx]["note"] = str(note)[:240]
            gen_row.steps = steps
            gen_row.current_step = steps[idx]["label"]
            if status == "done":
                gen_row.percent = _STEP_PERCENTS[idx]
            elif status == "active":
                prev_pct = _STEP_PERCENTS[idx - 1] if idx > 0 else 0
                gen_row.percent = max(gen_row.percent or 0, (prev_pct + _STEP_PERCENTS[idx]) // 2)
        if notes_patch and isinstance(notes_patch, dict):
            merged = dict(gen_row.notes or {})
            merged.update(notes_patch)
            gen_row.notes = merged
        gen_row.save(update_fields=["steps", "current_step", "percent", "notes", "updated_at"])
    except Exception:
        pass


def _log_stage_tokens(user, stage_name, prompt_text, reply_text):
    """Record approximate token usage in AgentLog (event metadata only — never text)."""
    est_in = max(1, len(prompt_text or "") // 4)
    est_out = max(1, len(reply_text or "") // 4)
    _models.log_agent(
        user, "roadmap", "stage_tokens",
        f"stage={stage_name} in={est_in} out={est_out} total={est_in + est_out}",
    )


def _extract_json_block(raw):
    """Extract the outermost JSON object from an LLM reply."""
    text = (raw or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    return json.loads(text[start : end + 1])


def _run_structured_stage(
    user,
    stage_name,
    prompt,
    system,
    schema_cls,
    *,
    role="reasoning",
    max_retries=2,
    language="en",
):
    """Call LLM with Pydantic validation and up to `max_retries` error-feedback retries.

    Returns a validated Pydantic instance or None when no LLM answers or all retries fail.
    """
    from .llm import ask_llm_with_source, llm_available

    if not llm_available():
        return None

    lang_instruction = (
        "\nWrite all human-readable strings in simple Urdu (Urdu script)."
        if language == "ur"
        else ""
    )
    sys_full = system + lang_instruction + "\nRespond with ONLY valid JSON matching the schema."
    cur_prompt = prompt
    last_error = ""

    for attempt in range(max_retries + 1):
        if attempt > 0 and last_error:
            cur_prompt = (
                f"{prompt}\n\nYour previous JSON failed validation with:\n{last_error}\n"
                "Fix every error and return ONLY valid JSON."
            )
        try:
            reply, _prov, _mod, _lbl = ask_llm_with_source(
                cur_prompt, system=sys_full, role=role, temperature=0.3
            )
        except Exception:
            return None
        if not reply:
            return None
        _log_stage_tokens(user, f"{stage_name}_try{attempt + 1}", cur_prompt, reply)
        try:
            parsed = _extract_json_block(reply)
            if not isinstance(parsed, dict):
                last_error = "Response did not contain a JSON object."
                continue
            return schema_cls.model_validate(parsed)
        except (ValueError, ValidationError) as exc:
            last_error = str(exc)[:600]
            continue
    return None


# ---------------------------------------------------------------------------
# Verification helper: NEVER allow hallucinated URLs
# ---------------------------------------------------------------------------

def _verify_resources(resources, allowed_urls):
    """Keep real URLs ONLY when present in `allowed_urls`; else mark search suggestion."""
    allowed = set(allowed_urls or ())
    cleaned = []
    for res in resources or []:
        r = res.model_dump() if isinstance(res, BaseModel) else dict(res or {})
        title = str(r.get("title") or "").strip()
        if not title:
            continue
        url = str(r.get("url") or "").strip()
        r_type = str(r.get("type") or "docs").strip().lower()
        if r_type not in ("video", "article", "course", "docs", "book", "project"):
            r_type = "docs"
        if url and url in allowed:
            cleaned.append({
                "title": title,
                "url": url,
                "type": r_type,
                "is_free": bool(r.get("is_free", True)),
                "is_search_suggestion": False,
                "search_query": "",
            })
        else:
            cleaned.append({
                "title": title,
                "url": "",
                "type": r_type,
                "is_free": True,
                "is_search_suggestion": True,
                "search_query": str(r.get("search_query") or title)[:120],
            })
    return cleaned


def _verify_proven_path(proven_obj, allowed_urls):
    """Strip any evidence entry whose source_url is not in `allowed_urls`."""
    data = proven_obj.model_dump() if isinstance(proven_obj, BaseModel) else dict(proven_obj or {})
    allowed = set(allowed_urls or ())
    verified_ev = []
    for ev in data.get("evidence") or []:
        url = str(ev.get("source_url") or "").strip()
        claim = str(ev.get("claim") or "").strip()
        if claim and (not url or url in allowed):
            verified_ev.append({"source_url": url, "claim": claim[:240]})
    data["evidence"] = verified_ev
    distinct_ev_urls = {e["source_url"] for e in verified_ev if e["source_url"]}
    n_accounts = max(int(data.get("accounts_analyzed") or 0), len(distinct_ev_urls))
    data["accounts_analyzed"] = n_accounts
    if n_accounts >= 5:
        data["confidence"] = "high"
    elif n_accounts >= 2:
        data["confidence"] = "medium"
    else:
        data["confidence"] = "low"
        if not data.get("confidence_note"):
            data["confidence_note"] = (
                "Limited independent success-story sources were available for this goal; "
                "patterns combine official curricula and available industry data."
            )
    return data


# ---------------------------------------------------------------------------
# Stage implementations (9 nodes)
# ---------------------------------------------------------------------------

def _stage1_goal_understanding(state):
    _check_cancelled(state.get("gen_row"))
    _update_step(state.get("gen_row"), 0, "active", "Parsing goal, constraints, and existing skills")
    user = state["user"]
    goal = (state["goal"] or "").strip() or "Frontend Developer"
    profile = _models.get_profile(user)
    known = list(profile.skills or [])
    level = state.get("level") or profile.level or "Beginner"
    lowered = goal.lower()
    is_career = not any(w in lowered for w in ("exam", "ielts", "sat", "hobby", "guitar", "cooking"))

    understood = GoalUnderstandingSchema(
        target_outcome=f"Reach job/goal readiness for {goal}",
        domain=goal,
        target_role=goal if is_career else "",
        target_level=str(level),
        success_definition=f"Independently deliver real {goal} projects and pass practical evaluations.",
        is_career_goal=is_career,
        known_skills=known,
    )
    state["goal_understanding"] = understood.model_dump()
    _update_step(
        state.get("gen_row"), 0, "done",
        f"Goal: {goal} ({level}); {len(known)} known skill(s) detected",
    )
    return state


def _stage2_competency_decomposition(state):
    _check_cancelled(state.get("gen_row"))
    _update_step(state.get("gen_row"), 1, "active", "Mapping skills, tools, projects, and research questions")
    gu = state["goal_understanding"]
    goal = state["goal"]
    prompt = (
        f"Goal: {goal}\n"
        f"Target level: {gu['target_level']}\n"
        f"Known skills: {', '.join(gu['known_skills']) or 'none'}\n"
        f"Career goal: {gu['is_career_goal']}\n\n"
        "Decompose this goal into a complete competency tree BEFORE web research.\n"
        "Return JSON with keys: hard_skills, tools, theory, soft_skills, "
        "portfolio_projects, credentials_certifications, networking, "
        "job_search_skills, unknown_unknowns, research_questions (list of 4-8 targeted queries)."
    )
    parsed = _run_structured_stage(
        state["user"], "competency_tree", prompt,
        "You are a senior domain architect decomposing a goal into every required competency.",
        CompetencyTreeSchema, role="reasoning", max_retries=2,
        language=state.get("language", "en"),
    )
    if parsed is None:
        parsed = CompetencyTreeSchema(
            hard_skills=[f"{goal} core fundamentals", f"{goal} applied workflows", "Testing & debugging", "System/project architecture"],
            tools=["Version control (Git)", f"Primary {goal} tooling", "Documentation & debugging tools"],
            theory=[f"{goal} core principles", "Best practices & trade-offs"],
            soft_skills=["Technical communication", "Problem decomposition"],
            portfolio_projects=[f"{goal} starter project", f"{goal} end-to-end capstone project"],
            credentials_certifications=[f"Recognized {goal} portfolio / certification check"],
            networking=["Share project write-ups publicly", "Community feedback & peer code/work reviews"],
            job_search_skills=(["Resume & portfolio positioning", f"{goal} interview preparation"] if gu["is_career_goal"] else []),
            unknown_unknowns=[f"Latest 2026 tools and employer expectations for {goal}"],
            research_questions=[
                f"What skills appear most often in 2026 {goal} job postings?",
                f"What projects actually get beginners hired or successful in {goal}?",
                f"What mistakes slow down self-taught {goal} learners most?",
            ],
        )
    tree = parsed.model_dump()
    state["competency_tree"] = tree
    total_items = sum(len(tree.get(k) or []) for k in ("hard_skills", "tools", "theory", "portfolio_projects"))
    _update_step(
        state.get("gen_row"), 1, "done",
        f"Mapped {total_items} core competencies and {len(tree.get('research_questions') or [])} research questions",
    )
    return state


def _stage3_deep_research(state):
    from concurrent.futures import ThreadPoolExecutor

    _check_cancelled(state.get("gen_row"))
    _update_step(state.get("gen_row"), 2, "active", "Searching live web across skills, jobs, docs, YouTube & case studies in parallel")
    goal = state["goal"]
    tree = state.get("competency_tree") or {}
    extra_q = (tree.get("research_questions") or [])[:4]

    from knowledge.live_fetch import fetch_job_requirements, fetch_roadmap_sh
    from knowledge.tavily import (
        build_rag_chunks,
        deep_research_with_tavily,
        research_goal_youtube_roadmaps,
    )

    def _safe_tavily():
        try:
            return deep_research_with_tavily(goal, extra_queries=extra_q, max_workers=8)
        except Exception:
            return {"sources": [], "case_study_sources": [], "job_sources": [], "sources_used": [], "allowed_urls": set()}

    def _safe_roadmap_sh():
        try:
            return fetch_roadmap_sh(goal)
        except Exception:
            return None

    def _safe_jobs():
        try:
            return fetch_job_requirements(goal, limit=8)
        except Exception:
            return None

    def _safe_yt_roadmaps():
        try:
            return research_goal_youtube_roadmaps(goal, max_videos=2)
        except Exception:
            return []

    # Run all 4 Stage-3 research tracks concurrently on background worker threads
    with ThreadPoolExecutor(max_workers=4) as pool:
        f_tav = pool.submit(_safe_tavily)
        f_sh = pool.submit(_safe_roadmap_sh)
        f_jobs = pool.submit(_safe_jobs)
        f_yt = pool.submit(_safe_yt_roadmaps)

        tav = f_tav.result()
        roadmap_sh_data = f_sh.result()
        jobs_live = f_jobs.result()
        youtube_roadmaps = f_yt.result() or []

    sources = list(tav.get("sources") or [])
    case_studies = list(tav.get("case_study_sources") or [])
    job_sources = list(tav.get("job_sources") or [])
    sources_used = list(tav.get("sources_used") or [])
    allowed_urls = set(tav.get("allowed_urls") or ())

    _update_step(
        state.get("gen_row"), 2, "done",
        f"Found {len(sources)} live web source(s) ({len(job_sources)} job/hiring, {len(case_studies)} case studies)",
    )
    _check_cancelled(state.get("gen_row"))
    _update_step(state.get("gen_row"), 3, "active", "Building RAG context from sources, roadmap.sh & YouTube transcripts")

    cache_key = f"hunar:deep_research:{hashlib.sha256(goal.lower().encode()).hexdigest()[:16]}:{_date.today().isoformat()}"
    cached_supp = None
    try:
        cached_supp = cache.get(cache_key)
    except Exception:
        cached_supp = None

    job_titles = []
    if roadmap_sh_data and roadmap_sh_data.get("url"):
        url = roadmap_sh_data["url"]
        allowed_urls.add(url)
        sources_used.append({
            "kind": "live roadmap.sh",
            "url": url,
            "status": "used",
            "detail": f"roadmap.sh ({len(roadmap_sh_data.get('topics') or [])} topics)",
        })
    if jobs_live and jobs_live.get("titles"):
        job_titles = list(jobs_live["titles"])
        sources_used.append({
            "kind": "job listings",
            "url": jobs_live.get("url") or "",
            "status": "used",
            "detail": f"read {len(job_titles)} live job listing(s)",
        })

    for yr in youtube_roadmaps:
        url = yr.get("url") or ""
        if url and url not in allowed_urls:
            allowed_urls.add(url)
            sources.append({
                "title": yr.get("title") or f"{goal} YouTube Roadmap",
                "url": url,
                "content": (yr.get("transcript") or yr.get("content") or "")[:900],
                "score": 0.9,
            })
    if youtube_roadmaps:
        sources_used.append({
            "kind": "youtube roadmap transcripts",
            "url": youtube_roadmaps[0].get("url") or "",
            "status": "used",
            "detail": f"read {len(youtube_roadmaps)} YouTube roadmap transcript(s)",
        })
    try:
        rag_chunks = build_rag_chunks(
            sources,
            youtube_roadmaps=youtube_roadmaps,
            roadmap_sh_data=roadmap_sh_data,
            job_sources=job_sources,
        )
    except Exception:
        rag_chunks = []

    # Merge supplementary 24h cache ONLY if live sources were thin
    if cached_supp and len(sources) < 4:
        for s in cached_supp.get("sources") or []:
            if s.get("url") and s["url"] not in allowed_urls:
                sources.append(s)
                allowed_urls.add(s["url"])
    elif sources:
        try:
            cache.set(cache_key, {"sources": sources[:10]}, timeout=86400)
        except Exception:
            pass

    state["research_bundle"] = {
        "sources": sources,
        "case_study_sources": case_studies,
        "job_sources": job_sources,
        "job_titles": job_titles,
        "roadmap_sh": roadmap_sh_data,
        "youtube_roadmaps": youtube_roadmaps,
        "rag_chunks": rag_chunks,
        "sources_used": sources_used,
        "allowed_urls": sorted(allowed_urls),
    }
    _update_step(
        state.get("gen_row"), 3, "done",
        f"Read {len(sources)} source(s), {len(job_sources) + len(job_titles)} job signal(s)",
        notes_patch={
            "sources_count": len(sources),
            "job_postings_count": len(job_sources) + len(job_titles),
            "case_studies_count": len(case_studies),
            "top_sources": [{"title": s["title"], "url": s["url"]} for s in sources[:6]],
        },
    )
    return state


def _stage4_success_path_learning(state):
    _check_cancelled(state.get("gen_row"))
    _update_step(state.get("gen_row"), 4, "active", "Analysing how real people achieved this goal")
    goal = state["goal"]
    rb = state.get("research_bundle") or {}
    allowed_urls = set(rb.get("allowed_urls") or ())
    case_sources = list(rb.get("case_study_sources") or [])
    if len(case_sources) < 5:
        # Supplement with general sources that discuss paths/mistakes/projects
        seen = {s["url"] for s in case_sources}
        for s in rb.get("sources") or []:
            if s["url"] not in seen:
                case_sources.append(s)
                seen.add(s["url"])
            if len(case_sources) >= 8:
                break

    source_snippets = "\n".join(
        f"- [{s['title']}]({s['url']}): {s.get('content', '')[:420]}"
        for s in case_sources[:8]
    )
    prompt = (
        f"Goal: {goal}\n"
        f"Researched real-person accounts & industry advice ({len(case_sources)} sources):\n"
        f"{source_snippets or '(no live sources available)'}\n\n"
        "Extract ONLY factual patterns supported by the sources above (never invent people, "
        "private personal details, or URLs; paraphrase with quotes <15 words).\n"
        "Return JSON with keys: common_sequence (list), typical_duration_range (str), "
        "must_have_projects (list), frequent_mistakes (list), differentiators (list), "
        "accounts_analyzed (int), confidence ('high'|'medium'|'low'), confidence_note (str), "
        "evidence ([{source_url, claim}] using ONLY URLs listed above)."
    )
    parsed = _run_structured_stage(
        state["user"], "success_path", prompt,
        "You are an evidence-first career researcher synthesizing real-world success paths.",
        ProvenPathSchema, role="reasoning", max_retries=2,
        language=state.get("language", "en"),
    )
    if parsed is None:
        ev = [
            {"source_url": s["url"], "claim": f"{s['title'][:120]} highlights structured progression and hands-on projects."}
            for s in case_sources[:5]
            if s.get("url") in allowed_urls
        ]
        parsed = ProvenPathSchema(
            common_sequence=[
                f"Master core {goal} fundamentals before frameworks",
                "Build 2-3 progressively complex portfolio projects",
                "Get feedback, refine debugging/testing, and prepare role-specific evaluations",
            ],
            typical_duration_range="3-6 months at 1-2 hours/day",
            must_have_projects=[
                f"Foundational {goal} project solving a real problem",
                f"End-to-end deployed {goal} capstone with documentation",
            ],
            frequent_mistakes=[
                "Watching tutorials passively without building from scratch",
                "Skipping fundamentals and jumping straight to advanced tools",
                "Leaving portfolio and interview practice until the very end",
            ],
            differentiators=[
                "Public project write-ups explaining architecture trade-offs",
                "Consistent daily study cadence with weekly review checkpoints",
            ],
            accounts_analyzed=len(ev),
            confidence="high" if len(ev) >= 5 else ("medium" if len(ev) >= 2 else "low"),
            confidence_note=(
                "" if len(ev) >= 5
                else "Evidence comes from available research and standard industry patterns (fewer than 5 independent live accounts)."
            ),
            evidence=[ProvenEvidenceItem(**e) for e in ev],
        )

    proven = _verify_proven_path(parsed, allowed_urls)
    state["proven_path"] = proven
    _update_step(
        state.get("gen_row"), 4, "done",
        f"Synthesized proven path ({proven['accounts_analyzed']} source(s), confidence: {proven['confidence']})",
        notes_patch={
            "proven_path_preview": {
                "confidence": proven["confidence"],
                "typical_duration_range": proven.get("typical_duration_range", ""),
                "must_have_projects": (proven.get("must_have_projects") or [])[:3],
                "frequent_mistakes": (proven.get("frequent_mistakes") or [])[:3],
            }
        },
    )
    return state


def _stage5_synthesis_and_ordering(state):
    _check_cancelled(state.get("gen_row"))
    _update_step(state.get("gen_row"), 5, "active", "Resolving dependencies, priorities, and known skills")
    goal = state["goal"]
    gu = state["goal_understanding"]
    tree = state["competency_tree"]
    proven = state["proven_path"]
    known_lower = {k.lower() for k in (gu.get("known_skills") or [])}

    prompt = (
        f"Goal: {goal}\n"
        f"Competency tree: {json.dumps(tree)[:1400]}\n"
        f"Proven path: {json.dumps(proven)[:1000]}\n"
        f"User already knows: {', '.join(gu.get('known_skills') or []) or 'none'}\n\n"
        "Merge everything into a topologically ordered list of skills/modules prioritised by "
        "(impact * frequency) / effort. Mark each must_have=true/false and already_known=true "
        "if covered by user's known skills. Include why_this citing job/success-path patterns.\n"
        "Return JSON: {ordered_skills: [{title, category, prerequisites, must_have, priority_score, already_known, why_this}], conflicts_resolved: [str]}."
    )
    parsed = _run_structured_stage(
        state["user"], "synthesis", prompt,
        "You are a curriculum strategist building a dependency-ordered learning graph.",
        SynthesisSchema, role="reasoning", max_retries=2,
        language=state.get("language", "en"),
    )
    if parsed is None:
        raw_skills = (
            [(s, "hard_skill", True) for s in (tree.get("hard_skills") or [])]
            + [(s, "tool", True) for s in (tree.get("tools") or [])]
            + [(s, "project", True) for s in (tree.get("portfolio_projects") or [])]
            + [(s, "career", bool(gu.get("is_career_goal"))) for s in (tree.get("job_search_skills") or [])]
            + [(s, "soft_skill", False) for s in (tree.get("soft_skills") or [])[:2]]
        )
        items = []
        seen = set()
        for idx, (title, cat, must) in enumerate(raw_skills):
            t_clean = str(title or "").strip()
            if not t_clean or t_clean.lower() in seen:
                continue
            seen.add(t_clean.lower())
            is_known = any(k in t_clean.lower() or t_clean.lower() in k for k in known_lower if len(k) >= 2)
            items.append(OrderedSkillItem(
                title=t_clean,
                category=cat,
                prerequisites=[items[-1].title] if items and idx > 0 else [],
                must_have=must,
                priority_score=round(max(0.2, 1.0 - idx * 0.05), 2),
                already_known=is_known,
                why_this=(
                    "Matches recurring hiring requirements and proven-path sequence."
                    if must else "Differentiator noted by experienced practitioners."
                ),
            ))
        parsed = SynthesisSchema(ordered_skills=items, conflicts_resolved=[])

    # Ensure deterministic topological order
    ordered_dicts = topological_order_modules([s.model_dump() for s in parsed.ordered_skills])
    state["synthesis"] = {
        "ordered_skills": ordered_dicts,
        "conflicts_resolved": list(parsed.conflicts_resolved or []),
    }
    _update_step(
        state.get("gen_row"), 5, "done",
        f"Ordered {len(ordered_dicts)} skill block(s) respecting prerequisites",
    )
    return state


def _fallback_plan_from_templates_or_synthesis(state):
    """Build a rich GeneratedPlan dict offline using existing curated templates or synthesis."""
    from .roadmap_engine import match_template

    goal = state["goal"]
    gu = state["goal_understanding"]
    known_lower = {k.lower() for k in (gu.get("known_skills") or [])}
    rb = state.get("research_bundle") or {}
    allowed_urls = set(rb.get("allowed_urls") or ())
    proven = state.get("proven_path") or {}
    _key, tmpl = match_template(goal)

    phases = []
    if tmpl is not None:
        for p_idx, ms in enumerate(tmpl.get("milestones") or [], 1):
            modules = []
            for m_idx, item in enumerate(ms.get("items") or [], 1):
                title = item.get("title") or f"Module {m_idx}"
                is_known = any(k in title.lower() for k in known_lower if len(k) >= 2)
                subs = list(item.get("subtopics") or [])
                if len(subs) < 3:
                    subs = [
                        f"{title}: core concepts",
                        f"{title}: guided implementation",
                        f"{title}: debugging & practice",
                    ]
                tasks = []
                if is_known:
                    tasks.append({
                        "title": f"Verify: {title}",
                        "est_minutes": 20,
                        "type": "quiz",
                        "resource_links": [],
                        "completion_criteria": f"Pass a quick self-check proving fluency in {title}.",
                    })
                else:
                    for si, st in enumerate(subs):
                        tasks.append({
                            "title": st,
                            "est_minutes": 35 if si < len(subs) - 1 else 45,
                            "type": "practice" if si == len(subs) - 1 else "learn",
                            "resource_links": [],
                            "completion_criteria": f"Apply {st} in a working exercise.",
                        })
                    if item.get("practice"):
                        tasks.append({
                            "title": f"Practice: {item['practice'][:90]}",
                            "est_minutes": 45,
                            "type": "build",
                            "resource_links": [],
                            "completion_criteria": item["practice"][:160],
                        })
                raw_res = []
                if item.get("doc_title"):
                    raw_res.append({"title": item["doc_title"], "url": item.get("doc_url") or "", "type": "docs"})
                if item.get("video_title"):
                    raw_res.append({"title": item["video_title"], "url": item.get("video_url") or "", "type": "video"})
                modules.append({
                    "module_number": m_idx,
                    "title": title,
                    "description": item.get("description") or f"Master {title}.",
                    "difficulty": "beginner" if p_idx == 1 else ("intermediate" if p_idx == 2 else "advanced"),
                    "estimated_hours": round(sum(t["est_minutes"] for t in tasks) / 60.0, 1),
                    "prerequisites": [modules[-1]["title"]] if modules else [],
                    "why_this": (
                        f"Why this: Core step in the proven {goal} progression."
                        + (f" ({proven['accounts_analyzed']} sources)" if proven.get("accounts_analyzed") else "")
                    ),
                    "must_have": True,
                    "topics": subs,
                    "resources": _verify_resources(raw_res, allowed_urls),
                    "outcomes": [f"Confidently apply {title} in real {goal} work."],
                    "project": item.get("practice") or "",
                    "tasks": tasks,
                })
            if modules:
                phases.append({
                    "phase_number": p_idx,
                    "title": ms.get("title") or f"Phase {p_idx}",
                    "description": ms.get("description") or "",
                    "objective": ms.get("description") or f"Build solid command of {ms.get('title', 'this phase')}.",
                    "outcome": f"After this phase you can ship {ms.get('title', 'this phase')} deliverables independently.",
                    "exit_criteria": f"Complete the {ms.get('title', f'Phase {p_idx}')} checkpoint project.",
                    "checkpoint_project": f"{ms.get('title', f'Phase {p_idx}')} mini-project",
                    "modules": modules,
                })
    else:
        ordered = (state.get("synthesis") or {}).get("ordered_skills") or []
        chunks = [ordered[i : i + 3] for i in range(0, max(1, len(ordered)), 3)]
        phase_names = ["Foundations & Core Tools", "Applied Mastery & Projects", "Production, Portfolio & Readiness"]
        for p_idx, chunk in enumerate(chunks[:4], 1):
            p_title = phase_names[p_idx - 1] if p_idx <= len(phase_names) else f"Phase {p_idx}: Specialization"
            modules = []
            for m_idx, sk in enumerate(chunk, 1):
                sk_title = sk.get("title") or f"{goal} Module {m_idx}"
                if sk.get("already_known"):
                    tasks = [{
                        "title": f"Verify: {sk_title}",
                        "est_minutes": 20,
                        "type": "quiz",
                        "resource_links": [],
                        "completion_criteria": f"Confirm mastery of {sk_title} with a short practical check.",
                    }]
                    topics = [f"Verify {sk_title}"]
                else:
                    topics = [
                        f"{sk_title}: mental model & core concepts",
                        f"{sk_title}: hands-on exercises",
                        f"{sk_title}: common pitfalls & debugging",
                        f"{sk_title}: applied mini-task",
                    ]
                    tasks = [
                        {"title": topics[0], "est_minutes": 35, "type": "learn", "resource_links": [], "completion_criteria": "Write concise notes."},
                        {"title": topics[1], "est_minutes": 40, "type": "practice", "resource_links": [], "completion_criteria": "Complete exercises cleanly."},
                        {"title": topics[2], "est_minutes": 30, "type": "review", "resource_links": [], "completion_criteria": "Identify and fix 2 edge cases."},
                        {"title": topics[3], "est_minutes": 45, "type": "build", "resource_links": [], "completion_criteria": "Ship working output."},
                    ]
                # Attach up to 2 verified research sources
                res_list = [
                    {"title": s["title"][:90], "url": s["url"], "type": "article", "is_free": True}
                    for s in (rb.get("sources") or [])[:2]
                    if s.get("url") in allowed_urls
                ] or [{"title": f"{goal} {sk_title} official guide", "url": "", "type": "docs", "is_search_suggestion": True, "search_query": f"{goal} {sk_title} guide"}]
                modules.append({
                    "module_number": m_idx,
                    "title": sk_title,
                    "description": f"Build practical capability in {sk_title} for {goal}.",
                    "difficulty": "beginner" if p_idx == 1 else ("intermediate" if p_idx == 2 else "advanced"),
                    "estimated_hours": round(sum(t["est_minutes"] for t in tasks) / 60.0, 1),
                    "prerequisites": sk.get("prerequisites") or [],
                    "why_this": sk.get("why_this") or f"Why this: Core requirement for {goal}.",
                    "must_have": bool(sk.get("must_have", True)),
                    "topics": topics,
                    "resources": _verify_resources(res_list, allowed_urls),
                    "outcomes": [f"Demonstrate {sk_title} in real {goal} tasks."],
                    "project": f"Hands-on {sk_title} deliverable",
                    "tasks": tasks,
                })
            if modules:
                phases.append({
                    "phase_number": p_idx,
                    "title": p_title,
                    "description": f"Structured stage covering {', '.join(m['title'] for m in modules[:3])}.",
                    "objective": f"Master {p_title.lower()} for {goal}.",
                    "outcome": f"After this phase you can execute {p_title.lower()} workflows.",
                    "exit_criteria": f"Complete the {p_title} checkpoint deliverable.",
                    "checkpoint_project": f"{goal} {p_title} checkpoint",
                    "modules": modules,
                })

    # Always ensure an interview/capstone/networking module exists for career goals
    if gu.get("is_career_goal") and phases:
        last_mods = phases[-1]["modules"]
        has_cap = any("capstone" in m["title"].lower() or "interview" in m["title"].lower() for m in last_mods)
        if not has_cap:
            last_mods.append({
                "module_number": len(last_mods) + 1,
                "title": f"{goal} Capstone, Portfolio & Interview Readiness",
                "description": "Ship a flagship capstone project, polish portfolio/networking, and drill role interviews.",
                "difficulty": "advanced",
                "estimated_hours": 3.5,
                "prerequisites": [last_mods[-1]["title"]] if last_mods else [],
                "why_this": "Why this: Hiring managers and proven paths consistently rank portfolio proof + mock interviews as the deciding factor.",
                "must_have": True,
                "topics": [
                    f"Flagship {goal} capstone build",
                    "Portfolio README, case study & public demo",
                    f"{goal} technical & behavioral interview prep",
                    "Targeted networking & application outreach",
                ],
                "resources": _verify_resources(
                    [{"title": f"{goal} interview preparation guide", "url": "", "type": "article", "search_query": f"{goal} interview questions 2026"}],
                    allowed_urls,
                ),
                "outcomes": [f"Present a job-ready {goal} capstone and pass realistic mock interviews."],
                "project": f"Flagship deployed {goal} capstone project",
                "tasks": [
                    {"title": f"Build flagship {goal} capstone", "est_minutes": 90, "type": "build", "resource_links": [], "completion_criteria": "Deployed/documented end-to-end capstone."},
                    {"title": "Write portfolio case study & networking outreach", "est_minutes": 45, "type": "practice", "resource_links": [], "completion_criteria": "Publish case study and send 5 tailored messages."},
                    {"title": f"{goal} mock interview & system walkthrough", "est_minutes": 60, "type": "interview-prep", "resource_links": [], "completion_criteria": "Complete 5 timed role questions aloud."},
                ],
            })

    return {
        "roadmap_title": f"{goal} Roadmap",
        "goal": goal,
        "summary": f"A verified, dependency-ordered learning plan to reach {goal} through hands-on modules, checkpoints, and real-world projects.",
        "phases": phases,
    }


def _stage6_plan_generation(state):
    _check_cancelled(state.get("gen_row"))
    _update_step(state.get("gen_row"), 6, "active", "Building phases, modules, atomic tasks, and projects")
    goal = state["goal"]
    rb = state.get("research_bundle") or {}
    allowed_urls = set(rb.get("allowed_urls") or ())
    synth = state.get("synthesis") or {}
    proven = state.get("proven_path") or {}
    custom_req = (state.get("custom_requirements") or "").strip()
    user_brief = (state.get("brief") or "").strip()

    rag_note = ""
    try:
        from knowledge.tavily import retrieve_rag_context

        rag_hits = retrieve_rag_context(
            rb.get("rag_chunks") or [],
            f"{goal} {custom_req} phases modules prerequisites".strip(),
            top_k=5,
        )
        if rag_hits:
            rag_note = "\n".join(f"- [{c['kind']}] {c['title']}: {c['text'][:240]}" for c in rag_hits)
    except Exception:
        rag_note = ""

    allowed_list = "\n".join(f"- {u}" for u in sorted(allowed_urls)[:14]) or "(none — leave url empty and set is_search_suggestion=true)"
    prompt = (
        f"Goal: {goal}\n"
        + (f"Learner Profile & Stack Choice:\n{user_brief[:600]}\n" if user_brief else "")
        + (f"Explicit Custom Requirements / Chosen Stack: {custom_req[:350]}\n" if custom_req else "")
        + f"Ordered skills: {json.dumps(synth.get('ordered_skills') or [])[:1500]}\n"
        + f"Proven path: {json.dumps(proven)[:800]}\n"
        + (f"RAG Evidence (web docs + top YouTube roadmap transcripts):\n{rag_note}\n" if rag_note else "")
        + f"Allowed researched URLs (NEVER invent any URL not in this list):\n{allowed_list}\n\n"
        "Generate a complete roadmap JSON: {roadmap_title, goal, summary, phases: [{phase_number, title, "
        "description, objective, outcome, exit_criteria, checkpoint_project, modules: [{module_number, "
        "title, description, difficulty, estimated_hours, prerequisites, why_this, must_have, topics, "
        "resources: [{title, url, type, is_free, is_search_suggestion, search_query}], outcomes, project, "
        "tasks: [{title, est_minutes (15-90), type (learn|practice|build|review|quiz|interview-prep), "
        "resource_links, completion_criteria}]}]}]}.\n"
        "STRICT ATOMIC MODULE, NAMING & REALISTIC TIME RULES:\n"
        "- Divide into logical Phases, and divide each Phase into ATOMIC single-skill Modules (one focused skill/technology per module, e.g. 'HTML', 'CSS', 'JavaScript', 'React', 'PostgreSQL', 'Django', so a dedicated YouTube course matches each module cleanly; NEVER bundle 3 frameworks into one module).\n"
        "- Module titles MUST be short standard skill names (1-4 words), e.g. 'HTML', 'Python for AI Engineer', "
        "'NumPy & Pandas', 'PyTorch Fundamentals', 'RAG Systems'. NEVER include prefixes like 'Module 1 —' "
        "or long colon subtopic lists.\n"
        "- Keep each module realistic: estimated_hours between 2.0 and 6.0 hours (total task minutes "
        "120-360 min per module; never inflate to 15-30 hours per module).\n"
        "- Each module's `topics` MUST list 5-8 specific, unique, non-generic technical topics ordered strictly "
        "in beginner-to-advanced student learning sequence (fundamentals/variables/syntax first -> core semantics/scope -> "
        "data structures -> functions/patterns -> OOP/modules -> file I/O & error handling -> async/APIs -> testing & deployment).\n"
        "Include fundamentals, tools, projects, portfolio, interview/application prep (if career goal), "
        "and a final capstone. Never include calendar dates or weekdays."
    )
    parsed = _run_structured_stage(
        state["user"], "plan_generation", prompt,
        "You are an expert curriculum designer crafting a complete, actionable roadmap.",
        GeneratedPlanSchema, role="reasoning", max_retries=2,
        language=state.get("language", "en"),
    )
    if parsed is not None:
        from roadmaps.serializers import clean_module_title

        plan_dict = parsed.model_dump()
        # Enforce zero hallucinated URLs, clean standard module titles & realistic module durations
        for ph in plan_dict.get("phases") or []:
            for mod in ph.get("modules") or []:
                mod["title"] = clean_module_title(mod.get("title"), goal)
                mod["resources"] = _verify_resources(mod.get("resources"), allowed_urls)
                mod_tasks = mod.get("tasks") or []
                total_t = sum(int(t.get("est_minutes") or 30) for t in mod_tasks)
                if total_t > 360 and mod_tasks:
                    scale = 360.0 / float(total_t)
                    for t in mod_tasks:
                        t["est_minutes"] = max(15, int(round(int(t.get("est_minutes") or 30) * scale)))
                mod["estimated_hours"] = round(
                    max(1.0, min(7.0, sum(int(t.get("est_minutes") or 30) for t in mod_tasks) / 60.0)),
                    1,
                )
                for t in mod_tasks:
                    t["resource_links"] = [u for u in (t.get("resource_links") or []) if u in allowed_urls]
    else:
        plan_dict = _fallback_plan_from_templates_or_synthesis(state)
        from roadmaps.serializers import clean_module_title
        for ph in plan_dict.get("phases") or []:
            for mod in ph.get("modules") or []:
                mod["title"] = clean_module_title(mod.get("title"), goal)

    state["draft_plan"] = plan_dict
    mod_count = sum(len(p.get("modules") or []) for p in plan_dict.get("phases") or [])
    _update_step(
        state.get("gen_row"), 6, "done",
        f"Drafted {len(plan_dict.get('phases') or [])} phase(s) and {mod_count} module(s)",
    )
    return state


def _apply_critique_patches(plan_dict, patches):
    """Apply structured patches from the self-critique pass onto `plan_dict`."""
    phases = plan_dict.get("phases") or []
    if not phases:
        return 0
    applied = 0
    for patch in patches or []:
        p = patch.model_dump() if isinstance(patch, BaseModel) else dict(patch or {})
        p_num = int(p.get("phase_number") or len(phases))
        target_phase = next(
            (ph for ph in phases if int(ph.get("phase_number") or 0) == p_num),
            phases[-1],
        )
        action = (p.get("action") or "add_task").strip().lower()
        if action == "add_module" and p.get("title"):
            existing_titles = {
                m.get("title", "").lower()
                for ph in phases for m in (ph.get("modules") or [])
            }
            if p["title"].lower() not in existing_titles:
                mods = target_phase.setdefault("modules", [])
                mods.append({
                    "module_number": len(mods) + 1,
                    "title": p["title"],
                    "description": p.get("why_this") or f"Added during self-critique to close gap: {p['title']}.",
                    "difficulty": "intermediate",
                    "estimated_hours": max(1.0, round(int(p.get("est_minutes") or 60) / 60.0, 1)),
                    "prerequisites": [],
                    "why_this": p.get("why_this") or "Added by self-critique to ensure complete coverage.",
                    "must_have": True,
                    "topics": [p["title"], f"{p['title']} practice"],
                    "resources": [],
                    "outcomes": [f"Demonstrate {p['title']}."],
                    "project": "",
                    "tasks": [{
                        "title": p["title"],
                        "est_minutes": max(15, min(120, int(p.get("est_minutes") or 45))),
                        "type": p.get("type") or "learn",
                        "resource_links": [],
                        "completion_criteria": f"Complete and verify {p['title']}.",
                    }],
                })
                applied += 1
        elif action == "add_task" and p.get("title"):
            mods = target_phase.get("modules") or []
            if mods:
                target_mod = next(
                    (m for m in mods if p.get("module_title") and p["module_title"].lower() in m.get("title", "").lower()),
                    mods[-1],
                )
                target_mod.setdefault("tasks", []).append({
                    "title": p["title"],
                    "est_minutes": max(15, min(120, int(p.get("est_minutes") or 30))),
                    "type": p.get("type") or "practice",
                    "resource_links": [],
                    "completion_criteria": f"Complete {p['title']}.",
                })
                target_mod.setdefault("topics", []).append(p["title"])
                applied += 1
        elif action == "update_why" and p.get("module_title") and p.get("why_this"):
            for m in target_phase.get("modules") or []:
                if p["module_title"].lower() in m.get("title", "").lower():
                    m["why_this"] = p["why_this"]
                    applied += 1
                    break
    return applied


def _stage7_self_critique(state):
    _check_cancelled(state.get("gen_row"))
    _update_step(state.get("gen_row"), 7, "active", "Critiquing plan for gaps, order, duplicates, and realism")
    plan_dict = state["draft_plan"]
    tree = state.get("competency_tree") or {}
    proven = state.get("proven_path") or {}
    decisions = []
    total_patches = 0

    # Deterministic hygiene first: deduplicate module titles across phases
    seen_titles = set()
    for ph in plan_dict.get("phases") or []:
        dedup_mods = []
        for m in ph.get("modules") or []:
            t_key = (m.get("title") or "").strip().lower()
            if not t_key or t_key in seen_titles:
                continue
            seen_titles.add(t_key)
            dedup_mods.append(m)
        if dedup_mods:
            ph["modules"] = dedup_mods

    # Up to 2 skeptical LLM review iterations
    for iteration in range(1, 3):
        _check_cancelled(state.get("gen_row"))
        prompt = (
            f"Review iteration {iteration} for goal: {state['goal']}\n"
            f"Competency tree: {json.dumps(tree)[:900]}\n"
            f"Proven path: {json.dumps(proven)[:700]}\n"
            f"Draft plan summary: {json.dumps([{'phase': p['phase_number'], 'title': p['title'], 'modules': [m['title'] for m in p.get('modules', [])]} for p in plan_dict.get('phases', [])])[:1200]}\n\n"
            "Act as a skeptical senior reviewer. Check for missing must-have skills, "
            "missing portfolio/interview steps, prerequisite violations, or duplicates.\n"
            "Return JSON: {passed: bool, defects: [str], patches: [{phase_number, action ('add_task'|'add_module'|'update_why'), "
            "module_title, title, est_minutes, type, why_this}], reasoning_summary: '2-3 concise sentences of key planning decisions'}."
        )
        critique = _run_structured_stage(
            state["user"], f"self_critique_{iteration}", prompt,
            "You are a rigorous curriculum reviewer finding and patching gaps.",
            CritiqueReportSchema, role="reasoning", max_retries=1,
            language=state.get("language", "en"),
        )
        if critique is None:
            break
        if critique.reasoning_summary:
            decisions.append(critique.reasoning_summary.strip())
        if critique.passed or not critique.patches:
            break
        patched = _apply_critique_patches(plan_dict, critique.patches)
        total_patches += patched
        if patched == 0:
            break

    summary = (
        " ".join(decisions)[:600]
        if decisions
        else (
            f"Structured {state['goal']} into {len(plan_dict.get('phases') or [])} progressive phases "
            "ordered by prerequisites, grounded in researched requirements and proven-path projects, "
            "with known skills shortened to quick verification checks."
        )
    )
    state["reasoning_summary"] = summary
    _update_step(
        state.get("gen_row"), 7, "done",
        f"Self-critique complete ({total_patches} patch(es) applied)",
    )
    return state


def _stage8_day_scheduling(state):
    _check_cancelled(state.get("gen_row"))
    _update_step(state.get("gen_row"), 8, "active", "Packing tasks into date-free Day 1..N with review & checkpoint days")
    daily_minutes = max(15, min(1080, int(state.get("daily_minutes") or 60)))
    plan_dict = state["draft_plan"]
    sched = schedule_roadmap_days(plan_dict.get("phases") or [], daily_minutes=daily_minutes)
    state["schedule"] = sched

    # Attach day_range labels (Day 1-14, ZERO calendar dates) to phases & modules
    p_map = {pr["phase_number"]: pr for pr in sched["phase_ranges"]}
    m_map = {(mr["phase_number"], mr["module_number"]): mr for mr in sched["module_ranges"]}
    for ph in plan_dict.get("phases") or []:
        pr = p_map.get(ph.get("phase_number"))
        if pr:
            ph["day_start"] = pr["day_start"]
            ph["day_end"] = pr["day_end"]
            ph["day_range"] = pr["day_range"]
        for m_idx, mod in enumerate(ph.get("modules") or [], 1):
            mr = m_map.get((ph.get("phase_number"), m_idx))
            if mr:
                mod["day_start"] = mr["day_start"]
                mod["day_end"] = mr["day_end"]
                mod["day_range"] = mr["day_range"]

    _update_step(
        state.get("gen_row"), 8, "done",
        f"Scheduled {len(sched['tasks'])} tasks across {sched['total_days']} day(s) at {daily_minutes} min/day",
    )
    return state


def _stage9_validate_and_save(state):
    _check_cancelled(state.get("gen_row"))
    user = state["user"]
    plan_dict = state["draft_plan"]
    sched = state["schedule"]
    rb = state.get("research_bundle") or {}
    proven = state.get("proven_path") or {}
    daily_minutes = max(15, min(1080, int(state.get("daily_minutes") or 60)))

    # Strict validation before saving
    errors = []
    phases = plan_dict.get("phases") or []
    if not phases:
        errors.append("Plan has no phases.")
    seen_mod = set()
    for ph in phases:
        mods = ph.get("modules") or []
        if not mods:
            errors.append(f"Phase '{ph.get('title')}' has no modules.")
        for mod in mods:
            tk = (mod.get("title") or "").strip().lower()
            if not tk:
                errors.append("Module missing title.")
            elif tk in seen_mod:
                errors.append(f"Duplicate module title: {mod.get('title')}")
            seen_mod.add(tk)
    for d in sched.get("days") or []:
        if d["total_minutes"] > daily_minutes:
            errors.append(f"Day {d['day_number']} exceeds {daily_minutes} min budget.")
    for t in sched.get("tasks") or []:
        if not t.get("est_minutes") or not t.get("day_index"):
            errors.append(f"Task '{t.get('title')}' missing est_minutes or day_index.")
    if sched.get("total_days", 0) < 1:
        errors.append("Total days must be at least 1.")
    if errors:
        raise ValueError("Roadmap failed validation: " + "; ".join(errors[:5]))

    # Save settings if working_days / daily_minutes provided
    settings_row = _models.get_settings(user)
    settings_row.daily_minutes = daily_minutes
    settings_row.daily_minutes_explicit = True
    if state.get("working_days"):
        settings_row.working_days = list(state["working_days"])
    settings_row.save(update_fields=["daily_minutes", "daily_minutes_explicit", "working_days"])

    # Convert to Roadmap + Milestone rows (storing rich module data, ZERO dates in display data)
    Roadmap = _models.model("roadmaps", "Roadmap")
    Milestone = _models.model("roadmaps", "Milestone")
    DailyTask = _models.model("tasks", "DailyTask")

    replace_old = bool(state.get("replace_old", True))
    old = _models.active_roadmap(user)
    highest = Roadmap.objects.filter(user=user).order_by("-version").first()
    version = (highest.version + 1) if highest is not None else 1
    is_primary = True
    if old is not None and replace_old:
        old.status = "Archived"
        old.save(update_fields=["status"])
    elif old is not None and not replace_old:
        is_primary = False

    start_date_val = state.get("start_date") or _date.today()
    if isinstance(start_date_val, str):
        try:
            start_date_val = _date.fromisoformat(start_date_val)
        except ValueError:
            start_date_val = _date.today()

    sources_payload = {
        "research": rb.get("sources_used") or [
            {"kind": "deep_research", "url": "", "status": "used", "detail": "Structured competency & curriculum synthesis"}
        ],
        "verified_urls": [
            {"title": s["title"], "url": s["url"], "retrieved_at": s.get("retrieved_at", "")}
            for s in (rb.get("sources") or [])[:12]
        ],
    }

    roadmap = Roadmap.objects.create(
        user=user,
        title=plan_dict.get("roadmap_title") or f"{state['goal']} Roadmap",
        description=plan_dict.get("summary") or f"Deep-researched roadmap for {state['goal']}.",
        total_days=sched["total_days"],
        version=version,
        status="Active",
        is_primary=is_primary,
        style="custom",
        source="Generated",
        build_mode="customised",
        change_reason="Deep Reasoning Build",
        change_summary=f"Deep-researched {state['goal']} roadmap ({sched['total_days']} days, {len(phases)} phases).",
        sources=sources_payload,
        proven_path=proven,
        reasoning_summary=state.get("reasoning_summary") or "",
        confidence=proven.get("confidence") or "medium",
        start_date=start_date_val,
    )

    # Save Milestones (Phases) + enrich each module with:
    # 1. Standard concise module title ("Python for AI Engineer", not verbose colon dumps)
    # 2. Researched unique topics list for that module
    # 3. Best recent YouTube video chosen by comparing transcripts of multiple candidates
    # 4. Brief summary + merged unique topics + official docs + realistic learning minutes (60-420 min)
    from knowledge.tavily import (
        extract_video_summary_and_topics,
        research_module_unique_topics,
        select_best_module_video,
        sequence_module_topics,
    )
    from roadmaps.serializers import clean_module_title
    from .llm import llm_available

    allow_media_llm = False
    try:
        allow_media_llm = bool(llm_available())
    except Exception:
        allow_media_llm = False

    _update_step(
        state.get("gen_row"), 9, "active",
        "Enriching modules & comparing YouTube videos in parallel across phases",
    )

    from concurrent.futures import ThreadPoolExecutor

    def _enrich_one_module(job):
        p_idx, m_idx, mod, clean_title, mod_mins, mod_tasks = job
        topic_research = research_module_unique_topics(
            state["goal"],
            clean_title,
            existing_topics=mod.get("topics") or [],
            allow_llm=allow_media_llm,
        )
        researched_topics = topic_research.get("topics") or []

        best_vid = select_best_module_video(
            state["goal"],
            clean_title,
            target_topics=researched_topics,
            allow_llm=allow_media_llm,
            exclude_video_ids=(),
            min_candidates=4,
        )
        vid_url = best_vid["url"] if best_vid else ""
        vid_title = best_vid["title"] if best_vid else ""
        vid_reason = best_vid.get("selection_reason") or "" if best_vid else ""
        vid_compared = int(best_vid.get("candidates_compared") or 0) if best_vid else 0
        vid_recommended = list(best_vid.get("recommended_videos") or [])[:3] if best_vid else []
        vid_transcript = (best_vid.get("transcript") or "") if best_vid else ""
        vid_segments = (best_vid.get("segments") or []) if best_vid else []

        media = extract_video_summary_and_topics(
            state["goal"],
            clean_title,
            video_url=vid_url,
            existing_topics=researched_topics or (mod.get("topics") or []),
            allow_llm=allow_media_llm,
            prefetched_transcript=vid_transcript,
            prefetched_segments=vid_segments,
            module_topics=researched_topics or (mod.get("topics") or []),
        )

        # Deterministic pedagogical sequencing (topics are already LLM-curated in step 1)
        sequenced_entries = sequence_module_topics(
            clean_title,
            researched_topics or list(mod.get("topics") or []),
            video_topics=media.get("video_topics") or [],
            missing_topics=media.get("missing_topics") or [],
            goal_text=state["goal"],
            allow_llm=False,
        )
        return (p_idx, m_idx, {
            "clean_title": clean_title,
            "mod": mod,
            "mod_mins": mod_mins,
            "mod_tasks": mod_tasks,
            "topic_research": topic_research,
            "best_vid": best_vid,
            "vid_url": vid_url,
            "vid_title": vid_title,
            "vid_reason": vid_reason,
            "vid_compared": vid_compared,
            "vid_recommended": vid_recommended,
            "media": media,
            "merged_topics": [e["title"] for e in sequenced_entries],
        })

    mod_jobs = []
    for order, ph in enumerate(phases):
        for m_idx, mod in enumerate(ph.get("modules") or []):
            mod_tasks = mod.get("tasks") or []
            raw_mins = sum(int(t.get("est_minutes") or 30) for t in mod_tasks)
            mod_mins = max(30, min(420, raw_mins)) if raw_mins else 120
            clean_title = clean_module_title(mod["title"], state["goal"])
            mod_jobs.append((order, m_idx, mod, clean_title, mod_mins, mod_tasks))

    if len(mod_jobs) > 1:
        with ThreadPoolExecutor(max_workers=min(5, len(mod_jobs))) as mod_pool:
            enriched_list = list(mod_pool.map(_enrich_one_module, mod_jobs))
    else:
        enriched_list = [_enrich_one_module(j) for j in mod_jobs]

    enriched_by_phase = {}
    for p_idx, m_idx, res in enriched_list:
        enriched_by_phase.setdefault(p_idx, []).append((m_idx, res))

    phase_to_ms = {}
    used_video_ids = set()
    for order, ph in enumerate(phases):
        items = []
        for _m_idx, res in sorted(enriched_by_phase.get(order, []), key=lambda pair: pair[0]):
            mod = res["mod"]
            clean_title = res["clean_title"]
            mod_mins = res["mod_mins"]
            mod_tasks = res["mod_tasks"]
            topic_research = res["topic_research"]
            best_vid = res["best_vid"]
            vid_url = res["vid_url"]
            vid_title = res["vid_title"]
            vid_reason = res["vid_reason"]
            vid_compared = res["vid_compared"]
            vid_recommended = list(res["vid_recommended"])
            media = res["media"]
            merged_topics = res["merged_topics"]

            # Deduplicate primary video across modules while promoting unused alternates cleanly
            primary_vid_id = best_vid.get("video_id") if best_vid else ""
            if primary_vid_id and primary_vid_id in used_video_ids:
                alt = next((v for v in vid_recommended if v.get("video_id") and v["video_id"] not in used_video_ids), None)
                if alt is not None:
                    primary_vid_id = alt["video_id"]
                    vid_url = alt["url"]
                    vid_title = alt["title"]
                    vid_recommended = [alt] + [v for v in vid_recommended if v.get("video_id") != primary_vid_id]
            if primary_vid_id:
                used_video_ids.add(primary_vid_id)

            mod_resources = list(mod.get("resources") or [])
            if vid_url and not any(r.get("url") == vid_url for r in mod_resources if isinstance(r, dict)):
                mod_resources.insert(0, {
                    "title": vid_title,
                    "url": vid_url,
                    "type": "video",
                    "is_free": True,
                    "is_search_suggestion": False,
                })
            for d in (list(topic_research.get("docs") or []) + list(media.get("docs") or [])):
                if d.get("url") and not any(r.get("url") == d["url"] for r in mod_resources if isinstance(r, dict)):
                    mod_resources.append(d)

            items.append({
                "title": clean_title,
                "description": mod.get("description") or "",
                "minutes": mod_mins,
                "estimated_hours": round(mod_mins / 60.0, 1),
                "difficulty": mod.get("difficulty") or "beginner",
                "prerequisites": mod.get("prerequisites") or [],
                "why_this": mod.get("why_this") or "",
                "must_have": bool(mod.get("must_have", True)),
                "day_start": mod.get("day_start"),
                "day_end": mod.get("day_end"),
                "day_range": mod.get("day_range") or "",
                "video_url": vid_url,
                "video_title": vid_title,
                "recommended_videos": vid_recommended,
                "video_summary": media.get("video_summary") or topic_research.get("research_summary") or "",
                "video_selection_reason": vid_reason,
                "video_candidates_compared": vid_compared,
                "transcript_extracted": bool(media.get("transcript_extracted", False)),
                "video_topics": list(media.get("video_topics") or []),
                "missing_topics": list(media.get("missing_topics") or []),
                "subtopics": merged_topics[:12] or list(mod.get("topics") or []),
                "topics_sequenced": bool(allow_media_llm and merged_topics),
                "resources": mod_resources,
                "outcomes": list(mod.get("outcomes") or []),
                "project": mod.get("project") or "",
                "tasks": mod_tasks,
            })
        ms = Milestone.objects.create(
            roadmap=roadmap,
            title=ph["title"],
            description=ph.get("objective") or ph.get("description") or "",
            order=order,
            start_date=None,
            end_date=None,
            items=items,
            mistakes_to_avoid="; ".join((proven.get("frequent_mistakes") or [])[:2]),
            effective_way=ph.get("outcome") or "",
        )
        phase_to_ms[ph.get("phase_number") or (order + 1)] = ms

    # Assign DailyTasks mapped via Tracker's working-day calendar (keeps Roadmap date-free!)
    from tasks.forecast import plan_day_to_date

    working_days = settings_row.working_days or ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
    DailyTask.objects.filter(user=user, status="Pending", date__gte=_date.today()).delete()
    task_objs = []
    for t in sched["tasks"]:
        day_idx = int(t["day_index"])
        task_date = plan_day_to_date(start_date_val, day_idx, working_days)
        task_objs.append(
            DailyTask(
                user=user,
                milestone=phase_to_ms.get(t.get("phase_number")),
                title=str(t["title"])[:200],
                date=task_date,
                minutes=int(t["est_minutes"]),
                est_minutes=int(t["est_minutes"]),
                day_index=day_idx,
                assigned_day=day_idx,
                status="Pending",
            )
        )
    if task_objs:
        DailyTask.objects.bulk_create(task_objs)

    gen_row = state.get("gen_row")
    if gen_row is not None:
        gen_row.roadmap = roadmap
        gen_row.reasoning_summary = state.get("reasoning_summary") or ""
        gen_row.status = "done"
        gen_row.finished_at = timezone.now()
        gen_row.save(update_fields=["roadmap", "reasoning_summary", "status", "finished_at"])
        _update_step(
            gen_row, 9, "done",
            f"Saved {roadmap.title} ({roadmap.total_days} days, confidence: {roadmap.confidence})",
        )

    # Announce completion in chat when initiated from a chat session
    session_id = state.get("session_id")
    if session_id:
        try:
            from chat.models import ChatSession, Message

            sess = ChatSession.objects.filter(id=session_id, user=user).first()
            if sess is not None:
                msg_text = (
                    f"Your **{roadmap.title}** is ready ({roadmap.total_days} days across {len(phases)} phases, "
                    f"confidence: {roadmap.confidence}).\n"
                    f"{roadmap.description}\n"
                    "Open the Roadmap tab to explore your day-by-day plan and proven path."
                )
                Message.objects.create(
                    user=user, role=Message.Role.ASSISTANT, text=msg_text, session=sess
                )
                sess.updated_at = timezone.now()
                sess.save(update_fields=["updated_at"])
        except Exception:
            pass

    state["roadmap"] = roadmap
    _models.log_agent(user, "roadmap", "deep_build_done", f"roadmap={roadmap.id} days={roadmap.total_days}")
    return state


# ---------------------------------------------------------------------------
# LangGraph subgraph assembly (with plain-function fallback)
# ---------------------------------------------------------------------------

_STAGE_FUNCS = (
    ("goal_understanding", _stage1_goal_understanding),
    ("competency_decomposition", _stage2_competency_decomposition),
    ("deep_research", _stage3_deep_research),
    ("success_path", _stage4_success_path_learning),
    ("synthesis_order", _stage5_synthesis_and_ordering),
    ("plan_generation", _stage6_plan_generation),
    ("self_critique", _stage7_self_critique),
    ("day_scheduling", _stage8_day_scheduling),
    ("validate_and_save", _stage9_validate_and_save),
)


def _build_deep_subgraph():
    if not _LANGGRAPH_OK:
        return None
    try:
        class DeepState(TypedDict, total=False):
            user: Any
            goal: str
            daily_minutes: int
            working_days: Any
            start_date: Any
            level: str
            language: str
            replace_old: bool
            session_id: Any
            gen_row: Any
            goal_understanding: Dict[str, Any]
            competency_tree: Dict[str, Any]
            research_bundle: Dict[str, Any]
            proven_path: Dict[str, Any]
            synthesis: Dict[str, Any]
            draft_plan: Dict[str, Any]
            reasoning_summary: str
            custom_requirements: str
            brief: str
            schedule: Dict[str, Any]
            roadmap: Any

        graph = StateGraph(DeepState)
        for name, fn in _STAGE_FUNCS:
            graph.add_node(name, fn)
        graph.add_edge(START, _STAGE_FUNCS[0][0])
        for i in range(len(_STAGE_FUNCS) - 1):
            graph.add_edge(_STAGE_FUNCS[i][0], _STAGE_FUNCS[i + 1][0])
        graph.add_edge(_STAGE_FUNCS[-1][0], END)
        return graph.compile()
    except Exception:
        return None


_COMPILED_SUBGRAPH = None


def run_deep_roadmap_pipeline(
    user,
    *,
    goal,
    daily_minutes=60,
    working_days=None,
    start_date=None,
    level="",
    language=None,
    replace_old=True,
    session_id=None,
    generation_row=None,
    custom_requirements="",
    brief="",
):
    """Execute the full 9-stage deep-reasoning roadmap pipeline.

    Returns the built Roadmap row (or None if cancelled).
    Raises ValueError on validation/build failure (after marking generation_row failed).
    """
    global _COMPILED_SUBGRAPH
    from .supervisor import detect_language

    lang = language or detect_language(goal or "")
    gen_row = generation_row
    if gen_row is not None:
        gen_row.status = "processing"
        gen_row.started_at = gen_row.started_at or timezone.now()
        if not gen_row.steps or len(gen_row.steps) != len(DEEP_PIPELINE_STEPS):
            gen_row.steps = initial_deep_steps()
        gen_row.save(update_fields=["status", "started_at", "steps"])

    state = {
        "user": user,
        "goal": (goal or "").strip() or "Frontend Developer",
        "daily_minutes": max(15, min(480, int(daily_minutes or 60))),
        "working_days": working_days,
        "start_date": start_date,
        "level": level or "",
        "language": lang,
        "replace_old": replace_old,
        "session_id": session_id,
        "gen_row": gen_row,
        "custom_requirements": custom_requirements or "",
        "brief": brief or "",
    }

    try:
        if _COMPILED_SUBGRAPH is None and _LANGGRAPH_OK:
            _COMPILED_SUBGRAPH = _build_deep_subgraph()
        if _COMPILED_SUBGRAPH is not None:
            final_state = _COMPILED_SUBGRAPH.invoke(state)
        else:
            final_state = state
            for _name, fn in _STAGE_FUNCS:
                final_state = fn(final_state)
        return final_state.get("roadmap")
    except GenerationCancelled:
        if gen_row is not None:
            gen_row.status = "cancelled"
            gen_row.cancelled = True
            gen_row.finished_at = timezone.now()
            gen_row.save(update_fields=["status", "cancelled", "finished_at"])
        return None
    except Exception as exc:
        if gen_row is not None:
            gen_row.status = "failed"
            gen_row.error = str(exc)[:500]
            gen_row.finished_at = timezone.now()
            steps = list(gen_row.steps or [])
            for st in steps:
                if st.get("status") == "active":
                    st["status"] = "failed"
            gen_row.steps = steps
            gen_row.save(update_fields=["status", "error", "finished_at", "steps"])
        raise ValueError(str(exc)) from exc
