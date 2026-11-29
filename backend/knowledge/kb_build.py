"""Build KB roadmaps from the stored roadmap snapshots.

This first builder converts the 13 stored snapshots into the bilingual
KB shape. Roman Urdu fields start as flagged English fallbacks until
teammates review the CSV export; the coverage report says so plainly.
"""
import json
from pathlib import Path

from .kb_schema import validate_roadmap_kb

ROADMAP_DIR = Path(__file__).parent / "roadmaps"

# Role catalogue for the 40+ KB target. Stored snapshots provide rich
# content for 13 roles; the catalogue adds honest skeletons for the
# remaining roles until scraper/review fills them with evidence.
ROLE_CATALOG = {
    "frontend": ("Frontend Developer", ["HTML", "CSS", "JavaScript", "React", "Testing"]),
    "backend": ("Backend Developer", ["APIs", "Databases", "Auth", "Caching", "Deployment"]),
    "full_stack": ("Full-Stack Developer", ["Frontend", "Backend", "Databases", "DevOps", "Projects"]),
    "python": ("Python Developer", ["Python basics", "OOP", "APIs", "Testing", "Projects"]),
    "javascript_typescript": ("JavaScript/TypeScript Developer", ["JavaScript", "TypeScript", "DOM", "Node", "Testing"]),
    "java": ("Java Developer", ["Java basics", "OOP", "Spring", "Databases", "Testing"]),
    "cpp_dsa": ("C++ and DSA", ["C++ basics", "Arrays", "Trees", "Graphs", "Problem solving"]),
    "data_analyst": ("Data Analyst", ["Excel", "SQL", "Python", "Dashboards", "Statistics"]),
    "data_science": ("Data Scientist", ["Statistics", "Python", "Machine learning", "Experiments", "Communication"]),
    "ml_engineer": ("ML Engineer", ["Python", "ML models", "Evaluation", "Deployment", "Monitoring"]),
    "ai_engineer": ("AI Engineer", ["Python", "ML foundations", "LLM apps", "Evaluation", "Deployment"]),
    "llm_apps": ("LLM Application Developer", ["APIs", "Retrieval", "Prompt design", "Evaluation", "Safety"]),
    "devops": ("DevOps Engineer", ["Linux", "CI/CD", "Containers", "Cloud", "Monitoring"]),
    "cloud": ("Cloud Engineer", ["Cloud basics", "Networking", "Compute", "Storage", "Security"]),
    "cyber_security": ("Cybersecurity Analyst", ["Networking", "Linux", "Threats", "Tools", "Incident response"]),
    "qa": ("QA Automation Engineer", ["Testing basics", "Automation", "APIs", "CI", "Reporting"]),
    "android": ("Android Developer", ["Kotlin", "UI", "APIs", "Storage", "Publishing"]),
    "ios": ("iOS Developer", ["Swift", "SwiftUI", "APIs", "Storage", "Publishing"]),
    "flutter": ("Flutter Developer", ["Dart", "Widgets", "State", "APIs", "Publishing"]),
    "react_native": ("React Native Developer", ["React", "Mobile UI", "APIs", "Storage", "Publishing"]),
    "ui_ux": ("UI/UX Designer", ["Design basics", "Research", "Wireframes", "Prototypes", "Portfolio"]),
    "graphic_design": ("Graphic Designer", ["Design tools", "Typography", "Branding", "Social media", "Portfolio"]),
    "video_editing": ("Video Editor", ["Editing basics", "Audio", "Motion", "Color", "Portfolio"]),
    "digital_marketing": ("Digital Marketer", ["SEO", "Ads", "Content", "Analytics", "Campaigns"]),
    "seo": ("SEO Specialist", ["Keyword research", "On-page SEO", "Technical SEO", "Links", "Analytics"]),
    "content_writing": ("Content Writer", ["Writing basics", "Research", "SEO writing", "Editing", "Portfolio"]),
    "freelancing": ("Freelancer", ["Profile", "Gigs", "Clients", "Delivery", "Reviews"]),
    "product_management": ("Product Manager", ["Discovery", "Roadmaps", "Metrics", "Stakeholders", "Delivery"]),
    "sql_databases": ("SQL and Databases", ["SQL basics", "Joins", "Design", "Performance", "Projects"]),
    "game_dev": ("Game Developer", ["Game basics", "Engine", "Physics", "UI", "Publishing"]),
    "embedded_iot": ("Embedded/IoT Developer", ["C basics", "Microcontrollers", "Sensors", "Networking", "Projects"]),
    "blockchain": ("Blockchain Developer", ["Blockchain basics", "Solidity", "Wallets", "Security", "Projects"]),
    "excel_power_bi": ("Excel and Power BI Analyst", ["Excel", "Power Query", "DAX", "Dashboards", "Storytelling"]),
    "english_ielts": ("English and IELTS", ["Vocabulary", "Listening", "Reading", "Writing", "Speaking"]),
    "interview_prep": ("Interview Preparation", ["Resume", "DSA", "System design", "Behavioural", "Mock interviews"]),
    "programming_basics": ("Programming Basics", ["Variables", "Loops", "Functions", "Data structures", "Projects"]),
    "web_basics": ("Web Basics", ["Internet", "HTML", "CSS", "JavaScript", "Hosting"]),
    "git_github": ("Git and GitHub", ["Git basics", "Branches", "Pull requests", "Collaboration", "Portfolio"]),
    "linux": ("Linux Essentials", ["Shell", "Files", "Permissions", "Processes", "Networking"]),
    "api_development": ("API Developer", ["HTTP", "REST", "Auth", "Testing", "Docs"]),
    "data_engineering": ("Data Engineer", ["SQL", "Pipelines", "Warehouses", "Quality", "Orchestration"]),
}


def _bi(text):
    return {"en": str(text or ""), "ur_rom": str(text or ""), "ur_rom_status": "fallback_en"}


def convert_snapshot(snapshot):
    modules = []
    for index, topic in enumerate(snapshot.get("topics", []), start=1):
        topics = []
        for sub_index, sub in enumerate(topic.get("subtopics", []), start=1):
            title = sub.get("title") if isinstance(sub, dict) else str(sub)
            topics.append({"id": f"t{index}-{sub_index}", "title": _bi(title),
                           "est_minutes": 30, "type": "learn", "keywords": [str(title).lower()],
                           "completion_criteria": _bi("Can explain and practise this topic."),
                           "recommendations": [], "docs": [], "books": [], "practice": []})
        modules.append({"id": f"m{index}", "title": _bi(topic.get("title")),
                        "description": _bi(topic.get("description") or topic.get("title")),
                        "difficulty": "beginner", "est_hours": 2, "prerequisites": [],
                        "must_have": True, "why_it_matters": _bi("This topic is part of the roadmap sequence."),
                        "recommendations": [], "topics": topics})
    return {"id": snapshot.get("key") or snapshot.get("roadmap_sh_slug") or "roadmap",
            "title": _bi(snapshot.get("title")), "aliases": [str(snapshot.get("title", "")).lower()],
            "level_range": "beginner-advanced", "total_hours": max(1, len(modules) * 2),
            "volatility": "medium",
            "phases": [{"id": "p1", "title": _bi("Core sequence"), "objective": _bi("Learn in order."),
                        "outcome": _bi("Core topics covered."), "checkpoint_project": _bi("Build a small project."),
                        "modules": modules}],
            "success_patterns": {"common_sequence": [], "typical_duration": "", "must_have_projects": [],
                                 "frequent_mistakes": [], "differentiators": [], "evidence": [], "confidence": "low"}}


def catalogue_roadmap(key, title, skills):
    modules = []
    for index, skill in enumerate(skills, start=1):
        modules.append({"id": f"m{index}", "title": _bi(skill),
                        "description": _bi(f"Learn {skill} with practice and a small project."),
                        "difficulty": "beginner", "est_hours": 4, "prerequisites": [],
                        "must_have": True, "why_it_matters": _bi(f"{skill} is a core skill for {title}."),
                        "recommendations": [],
                        "topics": [{"id": f"t{index}-1", "title": _bi(skill), "est_minutes": 45,
                                    "type": "learn", "keywords": [skill.lower()],
                                    "completion_criteria": _bi("Can explain and practise this topic."),
                                    "recommendations": [], "docs": [], "books": [], "practice": []}]})
    return {"id": key, "title": _bi(title), "aliases": [title.lower(), key.replace("_", " ")],
            "level_range": "beginner-advanced", "total_hours": len(modules) * 4,
            "volatility": "medium",
            "phases": [{"id": "p1", "title": _bi("Core sequence"), "objective": _bi("Learn in order."),
                        "outcome": _bi("Core skills covered."), "checkpoint_project": _bi("Build a portfolio project."),
                        "modules": modules}],
            "success_patterns": {"common_sequence": skills, "typical_duration": "", "must_have_projects": [],
                                 "frequent_mistakes": [], "differentiators": [], "evidence": [], "confidence": "low"}}


def translation_rows(roadmaps):
    """Rows for native-speaker Roman Urdu review: en text + ur_rom cell."""
    rows = []
    for roadmap in roadmaps:
        rows.append({"roadmap": roadmap["id"], "field": "title", "en": roadmap["title"]["en"], "ur_rom": ""})
        for phase in roadmap.get("phases", []):
            for module in phase.get("modules", []):
                rows.append({"roadmap": roadmap["id"], "field": f"{module['id']}.title",
                             "en": module["title"]["en"], "ur_rom": ""})
    return rows


def build_kb(roadmap_dir=ROADMAP_DIR):
    roadmaps, report = [], {"built": 0, "errors": {}, "ur_rom_fallback_fields": 0, "roles": 0}
    seen = set()
    for path in sorted(Path(roadmap_dir).glob("*.json")):
        roadmap = convert_snapshot(json.loads(path.read_text(encoding="utf-8")))
        errors = validate_roadmap_kb(roadmap)
        if errors:
            report["errors"][path.name] = errors
            continue
        roadmaps.append(roadmap); seen.add(roadmap["id"]); report["built"] += 1
    for key, (title, skills) in ROLE_CATALOG.items():
        if key in seen:
            continue
        roadmap = catalogue_roadmap(key, title, skills)
        errors = validate_roadmap_kb(roadmap)
        if errors:
            report["errors"][key] = errors
            continue
        roadmaps.append(roadmap); report["built"] += 1
    report["roles"] = len(roadmaps)
    report["ur_rom_fallback_fields"] = len(translation_rows(roadmaps))
    return roadmaps, report
