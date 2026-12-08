"""Pre-warm offline RAG index and multi-layer SQLite cache for ThinkPad T450 / Wi-Fi-OFF viva."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from django.core.management.base import BaseCommand

_REPO_ROOT = Path(__file__).resolve().parents[4]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
if str(_REPO_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "backend"))

from hunar_lm.rag.cache import MultiLayerCache
from hunar_lm.rag.index import OfflineRAGIndex
from tools.tavily_tool import web_search_with_fallback

DEFAULT_GOALS = ["Python Developer", "Frontend Web Developer", "AI Engineer", "Data Analyst"]


class Command(BaseCommand):
    help = "Pre-index verified KB, cached media, module details, lessons, and optional web results for offline viva mode."

    def add_arguments(self, parser):
        parser.add_argument("--goals", nargs="+", default=DEFAULT_GOALS)
        parser.add_argument("--offline-kb-only", action="store_true", default=False)
        parser.add_argument("--cache-db", default="")
        parser.add_argument("--rag-db", default="")

    def handle(self, *args, **options):
        cache = MultiLayerCache(options["cache_db"]) if options["cache_db"] else MultiLayerCache()
        rag = OfflineRAGIndex(options["rag_db"]) if options["rag_db"] else OfflineRAGIndex()

        kb_chunks = rag.index_kb(_REPO_ROOT / "hunar_lm" / "data" / "verified_kb_v3.json")

        media_kb_path = _REPO_ROOT / "hunar_lm" / "data" / "verified_kb_v4_media.json"
        if not media_kb_path.exists():
            media_kb_path = _REPO_ROOT / "hunar_lm" / "data" / "verified_kb_v3.json"
        kb = json.loads(media_kb_path.read_text(encoding="utf-8"))

        goals_low = {g.strip().lower() for g in (options["goals"] or [])}
        cached_modules = 0
        cached_lessons = 0
        cached_media = 0
        web_queries = 0

        for rm in kb.get("roadmaps", []):
            title = rm["title"]["en"] if isinstance(rm.get("title"), dict) else str(rm.get("title") or "")
            rid = str(rm.get("id") or "")
            if title.lower() not in goals_low and rid.lower() not in goals_low:
                continue

            if not options["offline_kb_only"]:
                res = web_search_with_fallback(
                    f"{title} roadmap skills modules",
                    cache=cache,
                    rag_index=rag,
                    offline=False,
                    max_results=4,
                    allow_dotenv_fallback=True,
                )
                if res.get("ok"):
                    web_queries += 1

            for ph in rm.get("phases") or []:
                for mod in ph.get("modules") or []:
                    m_title = mod["title"]["en"] if isinstance(mod.get("title"), dict) else str(mod.get("title") or "")
                    htl = mod.get("how_to_learn", {})
                    htl_en = htl.get("en", "") if isinstance(htl, dict) else str(htl or "")
                    mod_payload = {
                        "module_id": mod.get("id") or m_title.lower().replace(" ", "_"),
                        "title": m_title,
                        "overview": {"what_is_it": htl_en or f"Core foundations for {m_title}.", "how_to_learn": htl_en or "Study topics sequentially and complete hands-on exercises."},
                        "topics": [],
                        "source": "stored template",
                    }
                    for v in mod.get("videos") or []:
                        if isinstance(v, dict) and v.get("url"):
                            cache.set_media(v["url"], kind="video", metadata=v, status="ok", verified_at=v.get("verified_at"))
                            cached_media += 1
                    for d in mod.get("docs") or []:
                        if isinstance(d, dict) and d.get("url"):
                            cache.set_media(d["url"], kind="doc", metadata=d, status="ok", verified_at=d.get("verified_at"))
                            cached_media += 1

                    for t in (mod.get("topics") or [])[:8]:
                        t_title = t["title"]["en"] if isinstance(t.get("title"), dict) else str(t.get("title") or t)
                        t_det = t.get("details", {})
                        t_det_en = t_det.get("en", "") if isinstance(t_det, dict) else str(t_det or "")
                        mod_payload["topics"].append(
                            {
                                "title": t_title,
                                "details": t_det_en or f"Learn and practice {t_title}.",
                                "est_minutes": int(t.get("est_minutes") or 30),
                                "type": "learn",
                            }
                        )
                        lesson_payload = {
                            "topic": t_title,
                            "module": m_title,
                            "goal": title,
                            "summary": t_det_en or f"{t_title} is a core building block of {m_title}.",
                            "videos": t.get("videos") or mod.get("videos") or [],
                            "docs": mod.get("docs") or [],
                        }
                        cache.set_content("topic_lesson", f"{rid}:{t_title}", lesson_payload)
                        rag.index_document(
                            doc_id=f"lesson_{rid}_{m_title[:16]}_{t_title[:24]}",
                            text=f"Topic: {t_title}. Module: {m_title} ({title}). {lesson_payload['summary']}",
                            title=f"{t_title} - {m_title}",
                            topic=f"{title} {t_title}",
                            volatility="evergreen",
                            source_type="lesson",
                        )
                        cached_lessons += 1

                    cache.set_content("module_details", f"{rid}:{m_title}", mod_payload)
                    cached_modules += 1

        self.stdout.write(
            json.dumps(
                {
                    "kb_chunks_indexed": kb_chunks,
                    "cached_modules": cached_modules,
                    "cached_lessons": cached_lessons,
                    "cached_media": cached_media,
                    "web_queries_prefetched": web_queries,
                    "rag_stats": rag.stats(),
                    "cache_stats": cache.stats(),
                },
                indent=2,
            )
        )
