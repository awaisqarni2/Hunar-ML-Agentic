"""World's Top 100 Skills Curricula aggregator & web-source enricher."""

from __future__ import annotations

from typing import Any

from .communication_design import build_communication_design_roadmaps
from .management_business import build_management_business_roadmaps
from .marketing_sales import build_marketing_sales_roadmaps
from .tech_core import build_tech_core_roadmaps
from .tech_specialized import build_tech_specialized_roadmaps

DOMAIN_TRACK_ALIASES: dict[str, set[str]] = {
    "python": {"python", "python_developer"},
    "javascript": {"frontend", "full_stack", "javascript_typescript"},
    "frontend": {"frontend", "full_stack", "ui_ux"},
    "backend": {"backend", "full_stack", "sql_databases", "python"},
    "ai_ml": {"ai_engineer", "ml_engineer", "mlops", "nlp_engineer", "computer_vision", "data_science"},
    "data": {"data_analyst", "data_science", "data_engineering", "sql_databases"},
    "cloud_devops": {"devops", "cloud", "git_github"},
    "security": {"cyber_security"},
    "mobile": {"android", "flutter"},
    "systems": {"cpp_dsa", "backend", "interview_prep"},
    "management": {"management", "product_manager", "project_manager", "agile"},
    "finance": {"finance", "accounting", "supply_chain"},
    "marketing": {"marketing", "seo", "digital_marketing"},
    "sales": {"sales", "crm", "negotiation"},
    "communication": {"communication", "technical_writing", "soft_skills"},
    "design": {"ui_ux", "design", "video_editing"},
}


def build_top100_roadmaps(scraped_docs: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Return the complete 100 research-verified skill roadmaps enriched with scraped URLs."""
    roadmaps: list[dict[str, Any]] = []
    roadmaps.extend(build_tech_core_roadmaps())
    roadmaps.extend(build_tech_specialized_roadmaps())
    roadmaps.extend(build_management_business_roadmaps())
    roadmaps.extend(build_marketing_sales_roadmaps())
    roadmaps.extend(build_communication_design_roadmaps())

    if len(roadmaps) != 100:
        raise ValueError(f"Expected 100 curated roadmaps, got {len(roadmaps)}")
    seen_ids: set[str] = set()
    for rm in roadmaps:
        rid = str(rm["id"])
        if rid in seen_ids:
            raise ValueError(f"Duplicate curriculum id: {rid}")
        seen_ids.add(rid)

    if scraped_docs:
        docs_by_track: dict[str, list[dict[str, str]]] = {}
        for d in scraped_docs:
            trk = str(d.get("track") or "").strip().lower()
            url = str(d.get("url") or "").strip()
            title = str(d.get("title") or "").strip()
            if trk and url.startswith(("http://", "https://")):
                docs_by_track.setdefault(trk, []).append({"title": title or url, "url": url})

        for rm in roadmaps:
            dom = str(rm.get("domain_key") or "").lower()
            candidate_tracks = {rm["id"], dom} | DOMAIN_TRACK_ALIASES.get(dom, set())
            extra_docs: list[dict[str, str]] = []
            seen_u: set[str] = set()
            for trk in sorted(candidate_tracks):
                for item in docs_by_track.get(trk, []):
                    if item["url"] not in seen_u:
                        seen_u.add(item["url"])
                        extra_docs.append(item)
            if extra_docs:
                for p_idx, phase in enumerate(rm.get("phases") or []):
                    for m_idx, mod in enumerate(phase.get("modules") or []):
                        mod_docs = list(mod.get("docs") or [])
                        existing_urls = {d.get("url") for d in mod_docs}
                        pick = extra_docs[(p_idx + m_idx) % len(extra_docs)]
                        if pick["url"] not in existing_urls:
                            mod_docs.append(pick)
                        mod["docs"] = mod_docs[:3]

    return roadmaps
