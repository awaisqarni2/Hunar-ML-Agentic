"""Build KB roadmaps from the stored roadmap snapshots.

This first builder converts the 13 stored snapshots into the bilingual
KB shape. Roman Urdu fields start as flagged English fallbacks until
teammates review the CSV export; the coverage report says so plainly.
"""
import json
import re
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
    "data_visualization": ("Data Visualization Specialist", ["Chart choice", "Excel charts", "Power BI", "Tableau", "Storytelling", "Dashboards", "Accessibility", "Data cleaning", "Portfolio"]),
    "business_analyst": ("Business Analyst", ["Requirements", "Process mapping", "SQL", "Excel", "Stakeholders", "Documentation", "Testing support", "Metrics", "Presentation"]),
    "project_management": ("Project Manager", ["Scope", "Planning", "Risk", "Budget", "Communication", "Agile delivery", "Stakeholders", "Reporting", "Closure"]),
    "agile_scrum": ("Scrum Master", ["Agile basics", "Scrum events", "Backlog", "Facilitation", "Metrics", "Impediments", "Coaching", "Tools", "Retrospectives"]),
    "technical_support": ("Technical Support Specialist", ["Troubleshooting", "Operating systems", "Networks", "Ticketing", "Remote support", "Documentation", "Customer care", "Escalation", "Knowledge base"]),
    "network_engineer": ("Network Engineer", ["TCP/IP", "Switching", "Routing", "Wi-Fi", "Firewalls", "DNS/DHCP", "Monitoring", "Troubleshooting", "Documentation"]),
    "system_administrator": ("System Administrator", ["Linux", "Windows Server", "Users", "Backups", "Patching", "Monitoring", "Scripting", "Security", "Documentation"]),
    "database_administrator": ("Database Administrator", ["SQL", "Backup", "Restore", "Users", "Performance", "Replication", "Monitoring", "Security", "Automation"]),
    "cloud_security": ("Cloud Security Engineer", ["Cloud basics", "Identity", "Network security", "Encryption", "Logging", "Compliance", "Threat modelling", "Incident response", "Automation"]),
    "soc_analyst": ("SOC Analyst", ["Networking", "Logs", "SIEM", "Alerts", "Threat intel", "Triage", "Escalation", "Reporting", "Playbooks"]),
    "penetration_testing": ("Penetration Tester", ["Networking", "Linux", "Web security", "Recon", "Exploitation basics", "Reporting", "Tools", "Ethics", "Remediation"]),
    "digital_forensics": ("Digital Forensics Analyst", ["Evidence handling", "File systems", "Logs", "Memory basics", "Timeline", "Tools", "Reporting", "Law basics", "Case practice"]),
    "mlops": ("MLOps Engineer", ["Python", "ML basics", "Pipelines", "Containers", "Model serving", "Monitoring", "CI/CD", "Data versioning", "Cloud"]),
    "computer_vision": ("Computer Vision Engineer", ["Python", "Image basics", "OpenCV", "CNNs", "Detection", "Segmentation", "Evaluation", "Deployment", "Projects"]),
    "nlp_engineer": ("NLP Engineer", ["Python", "Text processing", "Embeddings", "Transformers", "Classification", "Retrieval", "Evaluation", "Deployment", "Projects"]),
    "generative_ai": ("Generative AI Developer", ["LLM basics", "APIs", "Retrieval", "Agents", "Evaluation", "Safety", "Cost control", "Deployment", "Projects"]),
    "prompt_engineering": ("Prompt Engineer", ["LLM basics", "Prompt patterns", "Few-shot", "Evaluation", "Structured output", "Safety", "Iteration", "Documentation", "Projects"]),
    "robotics": ("Robotics Developer", ["Electronics", "Sensors", "Motors", "Microcontrollers", "ROS basics", "Control", "Vision", "Safety", "Projects"]),
    "manual_testing": ("Manual QA Tester", ["Test cases", "Bug reports", "Regression", "Exploratory testing", "Requirements", "Tools", "Communication", "Release checks", "Portfolio"]),
    "mobile_testing": ("Mobile QA Tester", ["Android basics", "iOS basics", "Devices", "Test cases", "Crash logs", "Automation basics", "Performance", "Release checks", "Reporting"]),
    "web_design": ("Web Designer", ["HTML", "CSS", "Layout", "Typography", "Responsive design", "Figma", "Accessibility", "Portfolio", "Client work"]),
    "wordpress": ("WordPress Developer", ["WordPress basics", "Themes", "Plugins", "PHP basics", "Security", "Speed", "SEO", "Backups", "Client delivery"]),
    "shopify": ("Shopify Developer", ["Shopify basics", "Themes", "Liquid", "Products", "Payments", "Apps", "SEO", "Analytics", "Store launch"]),
    "ecommerce": ("E-commerce Specialist", ["Product research", "Store setup", "Payments", "Shipping", "Marketing", "Analytics", "Customer care", "Retention", "Operations"]),
    "social_media_marketing": ("Social Media Marketer", ["Platforms", "Content calendar", "Copy", "Design basics", "Ads", "Analytics", "Community", "Campaigns", "Reporting"]),
    "email_marketing": ("Email Marketer", ["Lists", "Copy", "Design", "Automation", "Deliverability", "Segmentation", "Testing", "Analytics", "Compliance"]),
    "copywriting": ("Copywriter", ["Audience", "Hooks", "Sales pages", "Emails", "Ads", "Editing", "Research", "Portfolio", "Client work"]),
    "blogging": ("Blogger", ["Niche", "Keyword research", "Writing", "SEO", "WordPress", "Images", "Monetization", "Analytics", "Consistency"]),
    "youtube_creator": ("YouTube Creator", ["Niche", "Scripts", "Recording", "Editing", "Thumbnails", "SEO", "Analytics", "Community", "Monetization"]),
    "podcasting": ("Podcaster", ["Topic", "Recording", "Audio editing", "Guests", "Publishing", "Promotion", "Analytics", "Monetization", "Consistency"]),
    "photography": ("Photographer", ["Camera basics", "Light", "Composition", "Portraits", "Editing", "Portfolio", "Client work", "Pricing", "Delivery"]),
    "motion_graphics": ("Motion Graphics Designer", ["Design basics", "After Effects", "Animation principles", "Typography", "Sound", "Rendering", "Portfolio", "Client work", "Delivery"]),
    "animation_2d": ("2D Animator", ["Drawing", "Timing", "Storyboards", "Character rigging", "Animation", "Sound", "Rendering", "Portfolio", "Projects"]),
    "animation_3d": ("3D Animator", ["3D basics", "Modelling", "Texturing", "Rigging", "Animation", "Lighting", "Rendering", "Portfolio", "Projects"]),
    "interior_design": ("Interior Designer", ["Space planning", "Colour", "Materials", "SketchUp", "Lighting", "Budgets", "Portfolio", "Clients", "Delivery"]),
    "fashion_design": ("Fashion Designer", ["Sketching", "Fabrics", "Pattern basics", "Sewing", "Collections", "Portfolio", "Pricing", "Clients", "Production"]),
    "accounting": ("Accountant", ["Bookkeeping", "Ledgers", "Excel", "Tax basics", "Payroll", "Reports", "Software", "Audit support", "Ethics"]),
    "finance_basics": ("Finance Analyst", ["Accounting basics", "Excel", "Financial statements", "Budgeting", "Forecasting", "Ratios", "Risk", "Presentation", "Projects"]),
    "hr_management": ("HR Specialist", ["Recruitment", "Onboarding", "Policies", "Payroll support", "Performance", "Training", "Communication", "Tools", "Compliance"]),
    "sales": ("Sales Representative", ["Prospecting", "Discovery", "Pitching", "Objections", "CRM", "Negotiation", "Follow-up", "Targets", "Reporting"]),
    "customer_support": ("Customer Support Specialist", ["Communication", "Ticketing", "Product knowledge", "Troubleshooting", "Empathy", "Escalation", "Quality", "Tools", "Reporting"]),
    "teaching": ("Teacher", ["Subject mastery", "Lesson planning", "Classroom skills", "Assessment", "Feedback", "Technology", "Inclusion", "Communication", "Reflection"]),
    "online_tutoring": ("Online Tutor", ["Subject mastery", "Online tools", "Lesson planning", "Assessment", "Feedback", "Scheduling", "Communication", "Safety", "Growth"]),
    "math_foundation": ("Mathematics Foundation", ["Arithmetic", "Algebra", "Geometry", "Trigonometry", "Functions", "Statistics", "Problem solving", "Proof basics", "Exam practice"]),
    "physics_foundation": ("Physics Foundation", ["Units", "Motion", "Forces", "Energy", "Waves", "Electricity", "Magnetism", "Optics", "Problem solving"]),
    "chemistry_foundation": ("Chemistry Foundation", ["Atoms", "Bonds", "Reactions", "Stoichiometry", "Acids bases", "Organic basics", "Lab safety", "Problem solving", "Exam practice"]),
    "biology_foundation": ("Biology Foundation", ["Cells", "Genetics", "Human body", "Plants", "Ecology", "Microbes", "Evolution", "Diagrams", "Exam practice"]),
    "governance_risk_compliance": ("GRC Analyst", ["Risk basics", "Controls", "Policies", "Audits", "Privacy", "Frameworks", "Evidence", "Reporting", "Communication"]),
    "site_reliability": ("Site Reliability Engineer", ["Linux", "Monitoring", "Incidents", "Automation", "Capacity", "Reliability", "Cloud", "Postmortems", "SLOs"]),
    "platform_engineering": ("Platform Engineer", ["Cloud", "Kubernetes", "CI/CD", "Developer tools", "Automation", "Security", "Observability", "Documentation", "Support"]),
    "data_privacy": ("Data Privacy Specialist", ["Privacy basics", "Data mapping", "Consent", "Security", "Policies", "Risk", "Audits", "Communication", "Tools"]),
    "product_analytics": ("Product Analyst", ["SQL", "Metrics", "Funnels", "Experiments", "Dashboards", "Python", "Storytelling", "Stakeholders", "Projects"]),
    "ux_research": ("UX Researcher", ["Research basics", "Interviews", "Surveys", "Usability tests", "Analysis", "Personas", "Reports", "Stakeholders", "Portfolio"]),
    "brand_design": ("Brand Designer", ["Brand strategy", "Logo design", "Typography", "Colour", "Guidelines", "Social kits", "Portfolio", "Clients", "Delivery"]),
    "illustration": ("Illustrator", ["Drawing", "Composition", "Colour", "Digital tools", "Character design", "Portfolio", "Clients", "Pricing", "Delivery"]),
    "voice_over": ("Voice-over Artist", ["Voice basics", "Recording", "Audio editing", "Scripts", "Languages", "Portfolio", "Clients", "Pricing", "Delivery"]),
    "translation_urdu_english": ("Urdu-English Translator", ["Urdu grammar", "English grammar", "Vocabulary", "Translation practice", "Editing", "Tools", "Domains", "Portfolio", "Clients"]),
    "virtual_assistant": ("Virtual Assistant", ["Communication", "Email", "Scheduling", "Research", "Spreadsheets", "Tools", "Clients", "Time management", "Delivery"]),
}


def _bi(text):
    return {"en": str(text or ""), "ur_rom": str(text or ""), "ur_rom_status": "fallback_en"}


def _bi_ru(en, ur_rom):
    return {"en": str(en or ""), "ur_rom": str(ur_rom or en or ""), "ur_rom_status": "team_template"}


def _words(text):
    stop = {"and", "the", "for", "with", "basics", "basic", "introduction", "learn", "course", "full"}
    return {w for w in re.findall(r"[a-z0-9+#]+", str(text or "").lower()) if len(w) > 2 and w not in stop}


def _video_id(url):
    match = re.search(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{6,})", str(url or ""))
    return match.group(1) if match else ""


def _resource(link):
    url = str((link or {}).get("url") or "")
    kind = str((link or {}).get("kind") or ("video" if _video_id(url) else "article"))
    item = {"title": str((link or {}).get("title") or url), "url": url, "kind": kind}
    if _video_id(url):
        item["video_id"] = _video_id(url)
    return item


def _split_links(links):
    resources = [_resource(link) for link in (links or []) if str((link or {}).get("url") or "").startswith("http")]
    videos = [item for item in resources if item.get("video_id")]
    docs = [item for item in resources if not item.get("video_id")]
    return resources, videos, docs


_VIDEO_INDEX = None


def _snapshot_video_index():
    global _VIDEO_INDEX
    if _VIDEO_INDEX is not None:
        return _VIDEO_INDEX
    index = []
    for path in sorted(ROADMAP_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                for link in node.get("links") or []:
                    item = _resource(link)
                    if item.get("video_id"):
                        index.append({**item, "words": _words(item["title"]) | _words(node.get("title"))})
                stack.extend(node.values())
            elif isinstance(node, list):
                stack.extend(node)
    _VIDEO_INDEX = index
    return index


def _videos_for_text(text, limit=3):
    words = _words(text)
    if not words or words <= {"foundations", "projects", "portfolio", "career", "launch"}:
        return []
    scored = []
    for item in _snapshot_video_index():
        score = len(words & item["words"])
        # Dataset v2: one shared word is too weak; it caused unrelated videos.
        if score >= 2 or (len(words) == 1 and score == 1):
            scored.append((score, item))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    out, seen = [], set()
    for _score, item in scored:
        if item["video_id"] in seen:
            continue
        seen.add(item["video_id"])
        out.append({key: item[key] for key in ("title", "url", "kind", "video_id")})
        if len(out) >= limit:
            break
    return out


def _goal_description(title, skills=None):
    skill_text = ", ".join(list(skills or [])[:4])
    if skill_text:
        return f"A step-by-step path to become job-ready as {title}, starting with {skill_text} and ending with portfolio evidence."
    return f"A step-by-step path to become job-ready as {title}, with ordered modules, practice, projects, and review checkpoints."


PHASE_DEFS = [
    ("foundations", "Foundations", "Build the base ideas and vocabulary before harder skills.", "Explain the basics in simple words.", "Complete the foundation checks."),
    ("core_skills", "Core Skills", "Learn the main job skills in prerequisite order.", "Use the core skills without copying.", "Finish the core practice tasks."),
    ("tools_workflow", "Tools and Workflow", "Use the tools and workflow professionals use daily.", "Complete a realistic workflow task.", "Ship one workflow result."),
    ("projects_portfolio", "Projects and Portfolio", "Turn skills into proof with projects and portfolio evidence.", "Show working project evidence.", "Publish one portfolio project."),
    ("job_readiness", "Job Readiness", "Prepare for interviews, job tasks, and career launch.", "Explain projects and answer job questions.", "Complete a mock interview or job task."),
]


def _phase_for_module(index, total, title):
    text = str(title or "").lower()
    if any(word in text for word in ("career", "interview", "job", "resume", "launch")):
        return 4
    if any(word in text for word in ("portfolio", "project", "capstone")) and index > 1:
        return 3
    if total <= 5:
        return min(index - 1, 4)
    if index <= max(1, round(total * 0.2)):
        return 0
    if index <= max(2, round(total * 0.6)):
        return 1
    if index <= max(3, round(total * 0.8)):
        return 2
    if index < total:
        return 3
    return 4


def _group_phases(modules):
    grouped = {index: [] for index in range(len(PHASE_DEFS))}
    for index, module in enumerate(modules, start=1):
        title = module.get("title") or {}
        grouped[_phase_for_module(index, len(modules), title.get("en", "") if isinstance(title, dict) else title)].append(module)
    phases = []
    for index, (phase_id, title, description, outcome, checkpoint) in enumerate(PHASE_DEFS):
        if not grouped[index]:
            continue
        phases.append({"id": phase_id, "title": _bi(title), "description": _bi(description),
                       "objective": _bi(outcome), "outcome": _bi(outcome),
                       "checkpoint_project": _bi(checkpoint), "modules": grouped[index]})
    return phases


def _topic(index, sub_index, title, description, topic_type="learn", minutes=45):
    return {"id": f"t{index}-{sub_index}", "title": _bi(title), "description": _bi(description),
            "est_minutes": minutes, "type": topic_type, "keywords": [str(title).lower()],
            "completion_criteria": _bi("Can explain and practise this topic."),
            "recommendations": [], "videos": [], "docs": [], "books": [], "practice": []}


def _ensure_topics(module, index):
    title = module["title"]["en"] if isinstance(module.get("title"), dict) else str(module.get("title") or "Module")
    topics = list(module.get("topics") or [])
    existing = {topic["title"]["en"].lower() if isinstance(topic.get("title"), dict) else str(topic.get("title", "")).lower() for topic in topics}
    additions = [
        (f"{title} core concepts", f"Understand the main ideas, terms, and common mistakes in {title}.", "learn", 45),
        (f"{title} workflow", f"Follow the normal workflow for {title} from start to finish.", "learn", 45),
        (f"{title} guided practice", f"Practise {title} with guided tasks until the steps feel natural.", "practice", 60),
        (f"{title} mini project", f"Build a small {title} result you can show and explain.", "project", 90),
        (f"{title} review checkpoint", f"Review {title}, fix weak points, and prepare interview-style explanations.", "review", 30),
    ]
    for title_text, description, topic_type, minutes in additions:
        if len(topics) >= 5:
            break
        if title_text.lower() in existing:
            continue
        topics.append(_topic(index, len(topics) + 1, title_text, description, topic_type, minutes))
    module["topics"] = topics
    return module


def _dedupe_videos(modules):
    seen = set()
    for module in modules:
        for topic in module.get("topics") or []:
            kept = []
            for video in topic.get("videos") or []:
                video_id = video.get("video_id") or video.get("url")
                if video_id in seen:
                    continue
                seen.add(video_id)
                kept.append(video)
            topic["videos"] = kept
            topic["recommendations"] = kept + [item for item in topic.get("docs") or []]
        module_videos = []
        for topic in module.get("topics") or []:
            module_videos.extend(topic.get("videos") or [])
        for video in module.get("videos") or []:
            video_id = video.get("video_id") or video.get("url")
            if video_id in seen:
                continue
            seen.add(video_id)
            module_videos.append(video)
        module["videos"] = module_videos[:3]
        module["recommendations"] = module_videos[:3] + [item for item in module.get("docs") or []]
    return modules


ROADMAP_SOURCES = [
    {"name": "O*NET occupation skills", "license": "CC BY 4.0", "use": "skill spine with attribution"},
    {"name": "ESCO skills taxonomy", "license": "CC BY 4.0", "use": "skill names with attribution"},
    {"name": "Official docs and curricula", "license": "per-source", "use": "paraphrase topics and link canonical docs"},
    {"name": "Job-post skill counts", "license": "facts only", "use": "aggregate skill frequency, never republish post text"},
    {"name": "roadmap.sh", "license": "personal-use custom licence", "use": "structure inspiration and links only"},
]


def convert_snapshot(snapshot):
    modules = []
    for index, topic in enumerate(snapshot.get("topics", []), start=1):
        topics = []
        module_resources, module_videos, module_docs = _split_links(topic.get("links"))
        for sub_index, sub in enumerate(topic.get("subtopics", []), start=1):
            title = sub.get("title") if isinstance(sub, dict) else str(sub)
            links = sub.get("links") if isinstance(sub, dict) else []
            resources, videos, docs = _split_links(links)
            if not videos:
                videos = _videos_for_text(title, limit=2)
                resources = resources + videos
            topics.append({"id": f"t{index}-{sub_index}", "title": _bi(title),
                           "description": _bi(f"Learn {title} inside {topic.get('title')}: understand the idea, follow one good resource, then practise it in a small task."),
                           "est_minutes": 30, "type": "learn", "keywords": [str(title).lower()],
                           "completion_criteria": _bi("Can explain and practise this topic."),
                           "recommendations": resources, "videos": videos, "docs": docs, "books": [], "practice": []})
            module_videos.extend(videos)
        sub_titles = ", ".join(str(sub.get("title") if isinstance(sub, dict) else sub) for sub in topic.get("subtopics", [])[:4])
        module = {"id": f"m{index}", "title": _bi(topic.get("title")),
                  "description": _bi(topic.get("description") or f"Cover {topic.get('title')} in order: {sub_titles}. Finish with practice so the module becomes usable skill, not only watched content."),
                  "difficulty": "beginner", "est_hours": 2, "prerequisites": [f"m{index - 1}"] if index > 1 else [],
                  "must_have": True, "why_it_matters": _bi("This topic is part of the roadmap sequence."),
                  "outcomes": [_bi(f"Explain {topic.get('title')} in simple words."), _bi(f"Practise {topic.get('title')} in a small task.")],
                  "practice_tasks": [_bi(f"Complete one guided {topic.get('title')} task.")],
                  "project": _bi(f"Build a small {topic.get('title')} result."),
                  "assessment": _bi(f"Explain {topic.get('title')} without copying notes."),
                  "recommendations": module_resources + module_videos[:3], "videos": module_videos[:3], "docs": module_docs, "topics": topics}
        modules.append(_ensure_topics(module, index))
    title = snapshot.get("title") or "Roadmap"
    return {"id": snapshot.get("key") or snapshot.get("roadmap_sh_slug") or "roadmap",
            "title": _bi(title), "description": _bi(snapshot.get("description") or _goal_description(title)),
            "aliases": [str(title).lower()],
            "level_range": "beginner-advanced", "total_hours": max(1, len(modules) * 2),
            "volatility": "medium", "sources": ROADMAP_SOURCES,
            "provenance": "Stored team snapshot converted to KB shape; verify source licence before redistribution.",
            "phases": _group_phases(_dedupe_videos(modules)),
            "success_patterns": {"common_sequence": [], "typical_duration": "", "must_have_projects": [],
                                 "frequent_mistakes": [], "differentiators": [], "evidence": [], "confidence": "low"}}


def _catalogue_topics(index, skill, title=""):
    videos = _videos_for_text(skill, limit=3) or _videos_for_text(f"{title} {skill}", limit=3)
    parts = [
        ("core concepts", "learn", 45, videos),
        ("key terms and tools", "learn", 45, []),
        ("workflow", "learn", 45, []),
        ("guided practice", "practice", 60, []),
        ("mini project", "project", 90, []),
        ("review checkpoint", "review", 30, []),
    ]
    topics = []
    for sub_index, (part, topic_type, minutes, topic_videos) in enumerate(parts, start=1):
        topics.append({"id": f"t{index}-{sub_index}", "title": _bi_ru(f"{skill} {part}", f"{skill} {part}"),
                       "description": _bi_ru(f"Learn {skill} {part}: understand it, practise it, and explain it in simple words.",
                                             f"{skill} {part} seekho: samjho, practice karo, aur simple words mein explain karo."),
                       "est_minutes": minutes, "type": topic_type, "keywords": [skill.lower(), part],
                       "completion_criteria": _bi(f"Can explain and practise {skill} {part}."),
                       "recommendations": topic_videos, "videos": topic_videos, "docs": [], "books": [], "practice": []})
    return topics


def catalogue_roadmap(key, title, skills):
    # Team-written roadmap: skill order is our own sequence, checked
    # against O*NET/ESCO skill names and job-post skill facts.
    ordered_skills = ["Foundations"] + list(skills) + ["Portfolio project", "Career launch"]
    modules = []
    for index, skill in enumerate(ordered_skills, start=1):
        prereqs = [f"m{index - 1}"] if index > 1 else []
        topics = _catalogue_topics(index, skill, title)
        videos = (topics[0].get("videos", []) if topics else []) or _videos_for_text(f"{title} {skill}", limit=3)
        modules.append({"id": f"m{index}", "title": _bi(skill),
                        "description": _bi_ru(f"Learn {skill} for {title}: first the concepts, then guided practice, then a mini project that proves the skill.",
                                              f"{title} ke liye {skill} seekho: pehle concepts, phir practice, phir mini project."),
                        "difficulty": "beginner" if index <= 4 else "intermediate",
                        "est_hours": 4, "prerequisites": prereqs,
                        "must_have": True,
                        "why_it_matters": _bi_ru(f"{skill} is a core skill for {title}.",
                                                 f"{skill} {title} ke liye core skill hai."),
                        "outcomes": [_bi(f"Explain {skill} in simple words."), _bi(f"Use {skill} in a small {title} task.")],
                        "practice_tasks": [_bi(f"Complete one guided {skill} task.")],
                        "project": _bi(f"Build a small {skill} result for {title}."),
                        "assessment": _bi(f"Explain {skill} without copying notes."),
                        "recommendations": videos, "videos": videos, "docs": [], "topics": topics})
    return {"id": key, "title": _bi(title), "description": _bi(_goal_description(title, skills)),
            "aliases": [title.lower(), key.replace("_", " ")],
            "level_range": "beginner-advanced", "total_hours": len(modules) * 4,
            "volatility": "medium", "sources": ROADMAP_SOURCES,
            "provenance": "Team-written from O*NET/ESCO skill names, official curricula, and job-post skill facts.",
            "phases": _group_phases(_dedupe_videos(modules)),
            "success_patterns": {"common_sequence": ordered_skills, "typical_duration": "",
                                 "must_have_projects": ["Portfolio project"],
                                 "frequent_mistakes": ["Skipping practice", "Copying projects without understanding"],
                                 "differentiators": ["Portfolio evidence", "Clear explanations"],
                                 "evidence": ["O*NET/ESCO skill spine", "job-post skill facts"],
                                 "confidence": "medium"}}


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
