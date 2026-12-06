"""API views for the Two-Tier Multi-Agent Roadmap Engine.

Admin endpoints (IsAdminRole):
  - GET  /api/v1/admin/roadmaps/stale/
  - GET  /api/v1/admin/roadmaps/core/
  - POST /api/v1/admin/roadmaps/core/
  - POST /api/v1/admin/roadmaps/core/<slug:role_slug>/refresh/

User endpoints (IsAuthenticated + IsUnlocked):
  - GET  /api/v1/roadmaps/personalized/
  - POST /api/v1/roadmaps/personalized/
  - POST /api/v1/roadmaps/personalized/<uuid:roadmap_id>/nodes/<str:node_id>/progress/
"""
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsUnlocked
from agents.core_roadmap_agent import (
    get_or_create_core_roadmap,
    get_stale_core_roadmaps,
    refresh_core_roadmap,
)
from agents.delta_personalization import (
    create_or_update_user_personalized_roadmap,
    update_node_progress,
)
from llm_providers.permissions import IsAdminRole
from roadmaps.models import CoreRoadmap, UserPersonalizedRoadmap


def _serialize_core(core):
    data = core.roadmap_data or {}
    phases = data.get("phases") or []
    node_count = sum(len(p.get("nodes") or []) for p in phases)
    return {
        "id": str(core.id),
        "role_slug": core.role_slug,
        "role_title": core.role_title,
        "market_summary": data.get("market_summary", ""),
        "version": core.version,
        "last_updated": core.last_updated.isoformat(),
        "created_at": core.created_at.isoformat(),
        "age_days": core.age_days,
        "is_stale": core.is_stale,
        "phase_count": len(phases),
        "node_count": node_count,
        "search_sources": core.search_sources or [],
        "roadmap_data": data,
    }


def _serialize_user_roadmap(user_roadmap):
    logs = [
        {
            "node_id": log.node_id,
            "status": log.status,
            "score": log.score,
            "completed_at": log.completed_at.isoformat() if log.completed_at else None,
        }
        for log in user_roadmap.progress_logs.all()
    ]
    return {
        "id": str(user_roadmap.id),
        "user_id": str(user_roadmap.user_id),
        "core_roadmap_id": str(user_roadmap.core_roadmap_id),
        "role_slug": user_roadmap.core_roadmap.role_slug,
        "role_title": user_roadmap.core_roadmap.role_title,
        "core_version": user_roadmap.core_roadmap.version,
        "core_is_stale": user_roadmap.core_roadmap.is_stale,
        "progress_percentage": float(user_roadmap.progress_percentage),
        "status": user_roadmap.status,
        "personalized_data": user_roadmap.personalized_data or {},
        "progress_logs": logs,
        "created_at": user_roadmap.created_at.isoformat(),
        "updated_at": user_roadmap.updated_at.isoformat(),
    }


class AdminCoreRoadmapStaleView(APIView):
    """GET /api/v1/admin/roadmaps/stale/ — Tier 1 roadmaps older than 30 days."""

    permission_classes = [IsAdminRole]

    def get(self, request):
        stale = get_stale_core_roadmaps()
        return Response({
            "ttl_days": 30,
            "count": stale.count(),
            "stale_roadmaps": [_serialize_core(c) for c in stale],
        })


class AdminCoreRoadmapListCreateView(APIView):
    """GET/POST /api/v1/admin/roadmaps/core/ — list or seed Tier 1 Core Roadmaps."""

    permission_classes = [IsAdminRole]

    def get(self, request):
        rows = CoreRoadmap.objects.all().order_by("-last_updated")
        serialized = [_serialize_core(c) for c in rows]
        stale_count = sum(1 for item in serialized if item["is_stale"])
        return Response({
            "total": len(serialized),
            "stale_count": stale_count,
            "core_roadmaps": serialized,
        })

    def post(self, request):
        role_title = str(
            request.data.get("role_title") or request.data.get("goal") or ""
        ).strip()
        if not role_title:
            return Response(
                {"detail": "role_title is required (e.g. 'AI Engineer')."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        force_refresh = bool(request.data.get("force_refresh", False))
        core, meta = get_or_create_core_roadmap(
            role_title,
            force_refresh=force_refresh,
            trigger_background_refresh=False,
        )
        code = (
            status.HTTP_201_CREATED
            if meta.get("cache") == "cold_start"
            else status.HTTP_200_OK
        )
        return Response(
            {"core_roadmap": _serialize_core(core), "meta": meta},
            status=code,
        )


class AdminCoreRoadmapRefreshView(APIView):
    """POST /api/v1/admin/roadmaps/core/<slug:role_slug>/refresh/ — One-Click Refresh."""

    permission_classes = [IsAdminRole]

    def post(self, request, role_slug):
        core, info = refresh_core_roadmap(role_slug)
        return Response({
            "core_roadmap": _serialize_core(core),
            "refresh": info,
        })


class AdminCoreRoadmapDetailView(APIView):
    """DELETE /api/v1/admin/roadmaps/core/<slug:role_slug>/ — delete any CoreRoadmap."""

    permission_classes = [IsAdminRole]

    def delete(self, request, role_slug):
        core = CoreRoadmap.objects.filter(role_slug=role_slug).first()
        if core is None:
            return Response(
                {"detail": f"Core roadmap '{role_slug}' not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        # Remove linked Tier 2 user roadmaps first so PROTECT does not block admin delete.
        UserPersonalizedRoadmap.objects.filter(core_roadmap=core).delete()
        title = core.role_title
        core.delete()
        return Response({"detail": f"Deleted core roadmap '{title}' ({role_slug})."})


class AdminPersonalizedRoadmapListView(APIView):
    """GET /api/v1/admin/roadmaps/personalized/ — list all Tier 2 user roadmaps."""

    permission_classes = [IsAdminRole]

    def get(self, request):
        rows = (
            UserPersonalizedRoadmap.objects.select_related("user", "core_roadmap")
            .prefetch_related("progress_logs")
            .order_by("-created_at")[:100]
        )
        items = []
        for row in rows:
            data = _serialize_user_roadmap(row)
            data["owner"] = row.user.username
            items.append(data)
        return Response({"total": len(items), "personalized_roadmaps": items})


class AdminPersonalizedRoadmapDetailView(APIView):
    """DELETE /api/v1/admin/roadmaps/personalized/<uuid:roadmap_id>/ — delete any Tier 2 roadmap."""

    permission_classes = [IsAdminRole]

    def delete(self, request, roadmap_id):
        row = UserPersonalizedRoadmap.objects.filter(id=roadmap_id).first()
        if row is None:
            return Response(
                {"detail": "Personalized roadmap not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        row.delete()
        return Response({"detail": "Personalized roadmap deleted."})


class PersonalizedRoadmapView(APIView):
    """GET/POST /api/v1/roadmaps/personalized/ — Tier 2 user personalized plan."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        row = (
            UserPersonalizedRoadmap.objects.select_related("core_roadmap")
            .prefetch_related("progress_logs")
            .filter(user=request.user, status=UserPersonalizedRoadmap.Status.ACTIVE)
            .first()
        )
        if row is None:
            row = (
                UserPersonalizedRoadmap.objects.select_related("core_roadmap")
                .prefetch_related("progress_logs")
                .filter(user=request.user)
                .first()
            )
        if row is None:
            return Response(
                {"detail": "No personalized roadmap yet."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(_serialize_user_roadmap(row))

    def post(self, request):
        goal = str(
            request.data.get("goal")
            or request.data.get("role_title")
            or getattr(getattr(request.user, "profile", None), "goal", "")
            or ""
        ).strip()
        if not goal:
            return Response(
                {"detail": "goal is required to build a personalized roadmap."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        use_llm = bool(request.data.get("use_llm", True))
        force_refresh = bool(request.data.get("force_refresh_core", False))
        user_roadmap, meta = create_or_update_user_personalized_roadmap(
            request.user,
            goal,
            use_llm=use_llm,
            force_refresh_core=force_refresh,
        )
        return Response(
            {"roadmap": _serialize_user_roadmap(user_roadmap), "meta": meta},
            status=status.HTTP_201_CREATED,
        )


class PersonalizedNodeProgressView(APIView):
    """POST /api/v1/roadmaps/personalized/<uuid:roadmap_id>/nodes/<str:node_id>/progress/"""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, roadmap_id, node_id):
        user_roadmap = (
            UserPersonalizedRoadmap.objects.select_related("core_roadmap")
            .prefetch_related("progress_logs")
            .filter(id=roadmap_id, user=request.user)
            .first()
        )
        if user_roadmap is None:
            return Response(
                {"detail": "Personalized roadmap not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        new_status = request.data.get("status")
        score = request.data.get("score", None)
        try:
            updated, unlocked = update_node_progress(
                user_roadmap, node_id, new_status, score=score
            )
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({
            "roadmap": _serialize_user_roadmap(updated),
            "unlocked_nodes": unlocked,
        })


def _fallback_code_example(topic, milestone="", goal=""):
    """Return a clean, runnable commented code example when the topic involves programming/data/ML."""
    blob = f"{topic} {milestone} {goal}".lower()
    clean_t = str(topic or "Topic").strip()

    if any(k in blob for k in ("sql", "database", "query", "join", "cte", "window function", "postgres")):
        return [{
            "title": f"SQL – {clean_t}",
            "language": "SQL",
            "code": (
                f"-- Practical example for {clean_t}\n"
                "SELECT learner_id, module_name, completed_tasks\n"
                "FROM learning_progress\n"
                "WHERE status = 'active'\n"
                "ORDER BY completed_tasks DESC\n"
                "LIMIT 5;"
            ),
            "explanation": "Queries active learners ordered by completed progress.",
        }]

    if any(k in blob for k in ("javascript", "react", "hook", "usestate", "useeffect", "jsx", "typescript", "node", "frontend")):
        return [{
            "title": f"JavaScript – {clean_t}",
            "language": "JavaScript",
            "code": (
                f"// Clean starter example for {clean_t}\n"
                "function greetLearner(name, skills) {\n"
                "  const count = skills.length;\n"
                "  return `${name} is mastering ${count} core skills`;\n"
                "}\n\n"
                'const message = greetLearner("Awais", ["JavaScript", "React", "APIs"]);\n'
                "console.log(message);"
            ),
            "explanation": "Shows clean data handling and formatted output in modern JavaScript.",
        }]

    if any(k in blob for k in ("docker", "git", "linux", "cli", "bash", "shell", "deploy", "venv", "pip", "uv")):
        return [{
            "title": f"Terminal – {clean_t}",
            "language": "Bash",
            "code": (
                f"# Step-by-step workflow for {clean_t}\n"
                "python -m venv .venv\n"
                "source .venv/bin/activate  # On Windows: .venv\\Scripts\\activate\n"
                "pip install --upgrade pip\n"
                "python --version"
            ),
            "explanation": "Reproducible terminal commands you can run step by step.",
        }]

    if any(k in blob for k in ("html", "css", "tailwind", "layout", "flexbox", "grid")):
        return [{
            "title": f"HTML & CSS – {clean_t}",
            "language": "HTML",
            "code": (
                f"<!-- Minimal example for {clean_t} -->\n"
                '<div class="card">\n'
                f'  <h2>{clean_t}</h2>\n'
                '  <p>Build cleanly, inspect in DevTools, and test responsive widths.</p>\n'
                "</div>"
            ),
            "explanation": "Semantic markup pattern ready to inspect in the browser.",
        }]

    if any(k in blob for k in (
        "python", "variable", "data type", "scope", "legb", "list", "tuple",
        "dict", "set", "function", "oop", "class", "async", "pytest", "pandas",
        "numpy", "pytorch", "tensor", "rag", "llm", "embedding", "api", "django",
        "fastapi", "code", "algorithm", "data structure",
    )):
        if "scope" in blob or "legb" in blob:
            code = (
                "# Global scope\n"
                'course_name = "AI Engineering"\n\n'
                "def outer_module():\n"
                "    # Enclosing scope\n"
                "    topic = \"LEGB Rule\"\n\n"
                "    def inner_lesson():\n"
                "        # Local scope\n"
                "        step = 1\n"
                "        print(step, topic, course_name, len(topic))  # L -> E -> G -> B\n\n"
                "    inner_lesson()\n\n"
                "outer_module()"
            )
        elif any(k in blob for k in ("list", "tuple", "dict", "set", "data structure")):
            code = (
                "# Lists (ordered, mutable) & Tuples (ordered, immutable)\n"
                'skills = ["Python", "AI", "APIs"]\n'
                "coordinates = (10, 20)\n\n"
                "# Sets (unique items) & Dictionaries (key -> value pairs)\n"
                'unique_tags = {"python", "ml", "python"}\n'
                'profile = {"name": "Awais", "hours_per_day": 2, "skills": skills}\n\n'
                "print(type(skills), unique_tags, profile[\"name\"])"
            )
        elif any(k in blob for k in ("async", "http", "api")):
            code = (
                "import asyncio\n\n"
                "async def fetch_topic(name: str) -> dict:\n"
                "    await asyncio.sleep(0.1)  # non-blocking wait\n"
                '    return {"topic": name, "status": "ready"}\n\n'
                "async def main():\n"
                f'    result = await fetch_topic("{clean_t}")\n'
                "    print(result)\n\n"
                "asyncio.run(main())"
            )
        else:
            code = (
                "# Declare variables with different data types\n"
                "age = 22\n"
                "height = 5.9\n"
                'name = "Awais"\n'
                "is_student = True\n"
                'skills = ["Python", "AI", "MERN"]\n\n'
                "# Inspect values and types\n"
                "print(type(age), type(name), type(skills))\n"
                'print(f"{name} ({age}) is learning {len(skills)} skills")'
            )
        return [{
            "title": f"Python – {clean_t}",
            "language": "Python",
            "code": code,
            "explanation": f"Run this small example and inspect each output line to master {clean_t}.",
        }]

    return []


def _search_youtube_fallback(query: str, *, timeout: float = 4.0) -> list[dict[str, Any]]:
    """Lightweight YouTube HTML search fallback when Tavily returns no videos."""
    import os
    import re
    import urllib.parse
    import urllib.request

    if os.environ.get("HUNAR_ML_OFFLINE") == "1" or not str(query or "").strip():
        return []
    url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(str(query).strip())
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) HunarBot/1.0",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            html = resp.read(2_500_000).decode("utf-8", errors="ignore")
    except Exception:
        return []

    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for match in re.finditer(
        r'"videoId"\s*:\s*"([A-Za-z0-9_-]{11})".{0,1200}?"title"\s*:\s*\{"runs"\s*:\s*\[\{"text"\s*:\s*"([^"]{3,160})"',
        html,
        re.DOTALL,
    ):
        vid = match.group(1)
        if vid in seen:
            continue
        seen.add(vid)
        title = match.group(2).encode("utf-8", errors="ignore").decode("unicode_escape", errors="ignore")
        results.append(
            {
                "video_id": vid,
                "title": title.strip() or f"{query} Tutorial",
                "url": f"https://www.youtube.com/watch?v={vid}",
                "embed_url": f"https://www.youtube.com/embed/{vid}?rel=0&playsinline=1",
                "content": title.strip(),
                "start_seconds": 0,
            }
        )
        if len(results) >= 5:
            break
    return results


class TopicExplainView(APIView):
    """POST /api/v1/roadmaps/topic/explain/ — Supervisor Agent deep topic teaching.

    Body: {topic, milestone?, goal?, subtopics?, module_video?}.
    1. Uses Tavily live research to gather official documentation links, snippets,
       and relevant YouTube tutorial videos for the exact clicked topic.
    2. Selects a playable top YouTube video (fresh topic tutorial or matched module timestamp).
    3. Synthesizes an easy-wording detailed explanation + properly formatted runnable
       code examples + practical examples + key takeaways.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request):
        from agents.llm import ask_llm_with_source
        from agents.roadmap_engine import _extract_json_object
        from knowledge.tavily import _SEARCH_URL, _post_json, extract_youtube_id, get_tavily_api_key
        from .models import TopicLessonCache

        topic = str(request.data.get("topic") or "").strip()
        if not topic:
            return Response(
                {"detail": "topic is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        goal = str(request.data.get("goal") or "").strip()
        milestone = str(request.data.get("milestone") or "").strip()
        force_refresh = bool(request.data.get("force_refresh", False))
        topic_key = " ".join(topic.lower().split())[:255]
        milestone_key = " ".join(milestone.lower().split())[:255]

        # Return persisted DB lesson immediately on repeat clicks (zero duplicate Tavily/LLM calls)
        if not force_refresh:
            cached = TopicLessonCache.objects.filter(
                user=request.user,
                topic_key=topic_key,
                milestone_key=milestone_key,
            ).first()
            if cached and isinstance(cached.payload, dict) and cached.payload.get("summary"):
                return Response({**cached.payload, "cached": True})

        subtopics = request.data.get("subtopics") or []
        if not isinstance(subtopics, list):
            subtopics = []
        sub_names = [
            str(s.get("title") if isinstance(s, dict) else s).strip()
            for s in subtopics
            if str(s.get("title") if isinstance(s, dict) else s or "").strip()
        ][:8]

        raw_mod_vid = request.data.get("module_video")
        module_video = None
        if isinstance(raw_mod_vid, dict):
            mv_id = extract_youtube_id(raw_mod_vid.get("video_id") or raw_mod_vid.get("url") or "")
            if mv_id:
                start_s = max(0, int(raw_mod_vid.get("start_seconds") or 0))
                module_video = {
                    "video_id": mv_id,
                    "title": str(raw_mod_vid.get("title") or f"{topic} — Module Tutorial").strip(),
                    "url": f"https://www.youtube.com/watch?v={mv_id}" + (f"&t={start_s}s" if start_s > 0 else ""),
                    "embed_url": f"https://www.youtube.com/embed/{mv_id}?rel=0&playsinline=1",
                    "start_seconds": start_s,
                    "timestamp": str(raw_mod_vid.get("timestamp") or ""),
                }

        # 1) Parallel Live Research: Hybrid RAG + Hunar Live Web Scraper + Tavily + YouTube Video Search
        import os
        from concurrent.futures import ThreadPoolExecutor
        from hunar_ml.rag import filter_relevant_evidence, retrieve_with_live_web
        from knowledge.tavily import (
            _SEARCH_URL,
            _extract_primary_tech,
            _is_generic_full_course,
            _post_json,
            _topic_keywords,
            extract_youtube_id,
            get_tavily_api_key,
            score_focused_topic_video,
        )

        primary_tech = _extract_primary_tech(milestone, goal)
        yt_query = (
            f"{primary_tech} {topic} tutorial"
            if primary_tech and primary_tech.lower() not in topic.lower()
            else f"{topic} {goal} tutorial"
        ).strip()
        rag_query = f"{primary_tech} {topic} {goal}".strip()

        youtube_candidates = []
        study_resources = []
        research_snippets = []
        tavily_used = False
        live_scrape_used = False
        api_key = get_tavily_api_key()

        queries = []
        if api_key:
            queries = [
                f"{primary_tech} {topic} official documentation guide examples".strip()
                if primary_tech and primary_tech.lower() not in topic.lower()
                else f"{topic} {goal} official documentation guide examples".strip(),
                f"{yt_query} youtube explained".strip(),
            ]
            if primary_tech and primary_tech.lower() not in topic.lower():
                queries.append(f"{topic} in {primary_tech} tutorial youtube".strip())

        def _fetch_topic_q(q_text):
            return _post_json(
                _SEARCH_URL,
                {"query": q_text, "max_results": 5, "search_depth": "basic", "time_range": "year"},
                api_key,
            )

        with ThreadPoolExecutor(max_workers=5) as research_pool:
            rag_future = research_pool.submit(
                retrieve_with_live_web,
                rag_query,
                track=goal.lower().replace(" ", "_") or None,
                top_k=5,
                allow_live_scrape=os.environ.get("HUNAR_ML_OFFLINE") != "1",
                live_timeout=4.5,
            )
            tavily_futures = [research_pool.submit(_fetch_topic_q, q_text) for q_text in queries]
            yt_fallback_future = (
                research_pool.submit(_search_youtube_fallback, yt_query, timeout=4.0)
                if not api_key
                else None
            )

            try:
                rag_hits = rag_future.result(timeout=6.0)
            except Exception:
                rag_hits = []
            query_replies = []
            for fut in tavily_futures:
                try:
                    query_replies.append(fut.result(timeout=8.0))
                except Exception:
                    query_replies.append((0, None))
            yt_fallback_hits = []
            if yt_fallback_future is not None:
                try:
                    yt_fallback_hits = yt_fallback_future.result(timeout=5.0)
                except Exception:
                    yt_fallback_hits = []

        seen_urls = set()
        seen_vid_ids = set()

        for _code, data in query_replies:
            if not data:
                continue
            tavily_used = True
            for res in data.get("results") or []:
                if not isinstance(res, dict):
                    continue
                url = str(res.get("url") or "").strip()
                title = str(res.get("title") or url).strip()
                snippet = str(res.get("content") or "").strip()[:320]
                if not url.startswith(("http://", "https://")) or url in seen_urls:
                    continue
                seen_urls.add(url)
                if "youtube.com" in url.lower() or "youtu.be" in url.lower():
                    if "/shorts/" in url.lower():
                        continue
                    vid = extract_youtube_id(url)
                    if vid and vid not in seen_vid_ids:
                        seen_vid_ids.add(vid)
                        cand = {
                            "video_id": vid,
                            "title": title,
                            "url": f"https://www.youtube.com/watch?v={vid}",
                            "embed_url": f"https://www.youtube.com/embed/{vid}?rel=0&playsinline=1",
                            "content": snippet,
                            "start_seconds": 0,
                        }
                        cand["focus_score"] = score_focused_topic_video(
                            cand, topic, module_title=milestone or primary_tech
                        )
                        youtube_candidates.append(cand)
                else:
                    study_resources.append({
                        "title": title,
                        "url": url,
                        "snippet": snippet[:220],
                    })
                    if snippet:
                        research_snippets.append(f"- {title}: {snippet}")

        # Merge Hybrid RAG & Hunar Live Web Scraper docs (official docs + fresh web scrapes)
        filtered_rag = filter_relevant_evidence(rag_query, rag_hits) or rag_hits[:3]
        for item in filtered_rag:
            url = str(item.get("url") or "").strip()
            title = str(item.get("title") or url).strip()
            snippet = str(item.get("snippet") or "").strip()
            if "live web" in str(item.get("source_name") or "").lower():
                live_scrape_used = True
            if url.startswith(("http://", "https://")) and url not in seen_urls:
                seen_urls.add(url)
                study_resources.append({
                    "title": title,
                    "url": url,
                    "snippet": snippet[:220],
                })
            if snippet:
                research_snippets.append(f"- {title}: {snippet[:260]}")

        # If Tavily found no YouTube videos, populate via live YouTube search fallback
        if not youtube_candidates:
            if not yt_fallback_hits and api_key:
                yt_fallback_hits = _search_youtube_fallback(yt_query, timeout=4.0)
            for cand in yt_fallback_hits:
                vid = cand.get("video_id")
                if vid and vid not in seen_vid_ids:
                    seen_vid_ids.add(vid)
                    cand["focus_score"] = score_focused_topic_video(
                        cand, topic, module_title=milestone or primary_tech
                    )
                    youtube_candidates.append(cand)

        # Rank topic videos so focused tutorials beat generic 10-hour full courses
        if len(youtube_candidates) > 1:
            youtube_candidates.sort(key=lambda c: c.get("focus_score", 0.0), reverse=True)
        youtube_resources = [
            {
                "video_id": c["video_id"],
                "title": c["title"],
                "url": c["url"],
                "embed_url": c["embed_url"],
                "start_seconds": 0,
            }
            for c in youtube_candidates[:3]
        ]
        # Keep silent unused import linters happy if referenced cleanly
        _ = (_is_generic_full_course, _topic_keywords)

        # Choose primary playable video at the top of the drawer:
        # Prefer module_video when it has a specific matched timestamp for this topic, else top researched YouTube video.
        if module_video and module_video.get("start_seconds", 0) > 0:
            primary_video = module_video
        elif youtube_resources:
            primary_video = youtube_resources[0]
        elif module_video:
            primary_video = module_video
        else:
            primary_video = None

        # 2) Supervisor Teaching Agent (LLM grounded in research snippets)
        llm_used = False
        summary = ""
        detailed_explanation = ""
        code_examples = []
        examples = []
        key_takeaways = []
        study_tip = ""

        sub_ctx = f" Sub-topics covered: {', '.join(sub_names)}." if sub_names else ""
        research_ctx = "\n".join(research_snippets[:6])
        prompt = (
            f"Teach the topic '{topic}'"
            + (f" (inside module '{milestone}')" if milestone else "")
            + (f" for a student preparing to become a {goal}" if goal else "")
            + f".{sub_ctx}\n\n"
            + (f"Live Researched Reference Notes:\n{research_ctx}\n\n" if research_ctx else "")
            + "Write like a patient mentor teaching a beginner clearly and thoroughly.\n"
            + "Return ONLY valid JSON with these exact keys:\n"
            + '{"summary": "2-3 crisp sentences giving the big picture in plain English", '
            + '"detailed_explanation": "A rich, easy-to-follow multi-paragraph explanation (2-3 paragraphs or bullet breakdown using simple wording, intuition, how it works step by step, and common mistake to avoid)", '
            + '"code_examples": [{"title": "Language - Short Example Title", "language": "Python|JavaScript|SQL|Bash|HTML|CSS", "code": "clean formatted multi-line code with helpful # or // comments", "explanation": "1-2 sentences explaining what the code prints or demonstrates"}], '
            + '"examples": ["Short real-world analogy or practical scenario 1", "Practical scenario 2"], '
            + '"key_takeaways": ["3 to 5 clear things the student must master"], '
            + '"study_tip": "one hands-on mini exercise to test understanding"}\n'
            + "Rules: If the topic involves code, queries, commands, or markup, ALWAYS include 1-2 clean, properly indented runnable snippets in code_examples (use [] ONLY for purely non-coding conceptual/career topics)."
        )
        text, _prov, _model, _label = ask_llm_with_source(
            prompt,
            system="You are Hunar's Supervisor AI Tutor. Research and teach technical concepts clearly in easy wording with well-formatted commented code examples. Output JSON only.",
            role="general",
        )
        if text:
            parsed = _extract_json_object(text)
            if isinstance(parsed, dict) and str(parsed.get("summary") or "").strip():
                llm_used = True
                summary = str(parsed.get("summary") or "").strip()
                detailed_explanation = str(parsed.get("detailed_explanation") or "").strip()
                raw_code = parsed.get("code_examples") or []
                if isinstance(raw_code, list):
                    for ce in raw_code[:3]:
                        if isinstance(ce, dict) and str(ce.get("code") or "").strip():
                            code_examples.append({
                                "title": str(ce.get("title") or f"{topic} — Code Example").strip(),
                                "language": str(ce.get("language") or "Python").strip(),
                                "code": str(ce.get("code") or "").rstrip(),
                                "explanation": str(ce.get("explanation") or "").strip(),
                            })
                raw_ex = parsed.get("examples") or []
                if isinstance(raw_ex, list):
                    examples = [str(ex).strip() for ex in raw_ex if str(ex or "").strip()][:3]
                raw_kt = parsed.get("key_takeaways") or []
                if isinstance(raw_kt, list):
                    key_takeaways = [str(k).strip() for k in raw_kt if str(k or "").strip()][:6]
                study_tip = str(parsed.get("study_tip") or "").strip()

        if not summary:
            summary = (
                f"{topic} is an essential concept"
                + (f" in {milestone}" if milestone else "")
                + (f" for {goal}" if goal else "")
                + ". Mastering it step by step helps you write cleaner, more predictable solutions instead of memorizing syntax."
            )
        if not detailed_explanation:
            snippet_note = (
                f"\n\nFrom current documentation & guides: {research_snippets[0][2:]}"
                if research_snippets
                else ""
            )
            detailed_explanation = (
                f"**How to understand {topic} easily:**\n"
                f"Start by focusing on *what problem `{topic}` solves* and *what inputs/outputs it uses*. "
                f"When building real features, break `{topic}` into small isolated steps so you can test each behavior immediately.\n\n"
                f"Watch the top tutorial video first to see the workflow in action, type out the code example line by line without copy-pasting, "
                f"and inspect what changes when you modify one input.{snippet_note}"
            )
        if not code_examples:
            code_examples = _fallback_code_example(topic, milestone=milestone, goal=goal)
        if not examples:
            examples = [
                f"Minimal test: Try {topic} on tiny sample inputs first and inspect the exact output before adding it to a project.",
                f"Real-world use case: Apply {topic} inside a small {goal or 'software'} workflow and verify edge cases.",
            ]
        if not key_takeaways:
            key_takeaways = sub_names[:5] or [
                f"Core mental model and syntax of {topic}",
                f"Common real-world patterns using {topic}",
                f"Edge cases, debugging, and hands-on practice in {topic}",
            ]
        if not study_tip:
            study_tip = f"After watching the video and reading the example, rebuild a tiny version of {topic} from scratch without looking at notes."

        agent_steps = [
            f"Searched live web docs & Hybrid RAG ({len(study_resources)} sources found)"
            if (tavily_used or live_scrape_used or study_resources)
            else "Used built-in curriculum references",
            f"Matched playable YouTube tutorial{' at ' + primary_video['timestamp'] if primary_video and primary_video.get('timestamp') else ''}" if primary_video else "Prepared concept walkthrough",
            f"Generated easy-wording lesson{' & formatted code example' if code_examples else ''}",
        ]

        # 3) Stage 2 Learning Workspace (learning_objectives + 4 activities + 3-MCQ quiz)
        workspace = {}
        try:
            from agents.qwen_roadmap_builder import build_qwen_topic_workspace

            level = "Beginner"
            try:
                level = request.user.profile.level or "Beginner"
            except Exception:
                pass
            workspace = build_qwen_topic_workspace(
                topic,
                milestone=milestone,
                goal=goal,
                level=level,
            )
        except Exception:
            workspace = {}

        payload = {
            "topic": topic,
            "summary": summary,
            "detailed_explanation": detailed_explanation,
            "code_examples": code_examples,
            "examples": examples,
            "key_takeaways": key_takeaways,
            "study_tip": study_tip,
            "learning_objectives": workspace.get("learning_objectives") or key_takeaways[:3],
            "activities": workspace.get("activities") or [],
            "video": primary_video,
            "youtube_resources": youtube_resources[:3],
            "study_resources": study_resources[:4],
            "agent": "Supervisor Research Agent",
            "agent_steps": agent_steps,
            "powered_by": {"llm": llm_used or bool(workspace.get("llm_used")), "tavily": tavily_used},
        }
        TopicLessonCache.objects.update_or_create(
            user=request.user,
            topic_key=topic_key,
            milestone_key=milestone_key,
            defaults={
                "topic": topic[:255],
                "milestone": milestone[:255],
                "goal": goal[:255],
                "payload": payload,
            },
        )
        return Response({**payload, "cached": False})
