"""Shared verified resource registry and schema builder for World's Top 100 Skills KB."""

from __future__ import annotations

from typing import Any

# Every URL here is a real, canonical learning resource (official docs, Wikipedia,
# MDN, Atlassian, Google Search Central, HubSpot, Figma, roadmap.sh, etc.).
VERIFIED_DOMAIN_DOCS: dict[str, list[tuple[str, str]]] = {
    "python": [
        ("Python Official Tutorial", "https://docs.python.org/3/tutorial/"),
        ("Python Data Structures", "https://docs.python.org/3/tutorial/datastructures.html"),
        ("Python Classes & OOP", "https://docs.python.org/3/tutorial/classes.html"),
        ("Python Virtual Environments", "https://docs.python.org/3/tutorial/venv.html"),
        ("roadmap.sh Python Guide", "https://roadmap.sh/python"),
    ],
    "javascript": [
        ("MDN JavaScript Guide", "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide"),
        ("TypeScript Handbook", "https://www.typescriptlang.org/docs/handbook/intro.html"),
        ("MDN Asynchronous JS", "https://developer.mozilla.org/en-US/docs/Learn_web_development/Extensions/Async_JS"),
    ],
    "frontend": [
        ("MDN HTML Basics", "https://developer.mozilla.org/en-US/docs/Learn_web_development/Core/Structuring_content"),
        ("MDN CSS Styling & Layout", "https://developer.mozilla.org/en-US/docs/Learn_web_development/Core/Styling_basics"),
        ("React Official Learn", "https://react.dev/learn"),
        ("MDN Web Accessibility", "https://developer.mozilla.org/en-US/docs/Web/Accessibility"),
    ],
    "backend": [
        ("Django Official Tutorial", "https://docs.djangoproject.com/en/stable/intro/tutorial01/"),
        ("FastAPI User Guide", "https://fastapi.tiangolo.com/tutorial/"),
        ("PostgreSQL Documentation", "https://www.postgresql.org/docs/current/"),
        ("MDN HTTP & REST Overview", "https://developer.mozilla.org/en-US/docs/Web/HTTP"),
    ],
    "ai_ml": [
        ("Scikit-Learn User Guide", "https://scikit-learn.org/stable/user_guide.html"),
        ("PyTorch Official Tutorials", "https://pytorch.org/tutorials/"),
        ("Hugging Face NLP Course", "https://huggingface.co/learn/nlp-course/chapter1/1"),
        ("Wikipedia: Large Language Model", "https://en.wikipedia.org/wiki/Large_language_model"),
    ],
    "data": [
        ("Pandas Getting Started", "https://pandas.pydata.org/docs/getting_started/index.html"),
        ("NumPy Quickstart", "https://numpy.org/doc/stable/user/quickstart.html"),
        ("PostgreSQL SQL Tutorial", "https://www.postgresql.org/docs/current/tutorial.html"),
        ("Wikipedia: Exploratory Data Analysis", "https://en.wikipedia.org/wiki/Exploratory_data_analysis"),
    ],
    "cloud_devops": [
        ("Docker Get Started", "https://docs.docker.com/get-started/"),
        ("Kubernetes Documentation", "https://kubernetes.io/docs/concepts/overview/"),
        ("AWS Well-Architected Framework", "https://docs.aws.amazon.com/wellarchitected/latest/framework/welcome.html"),
        ("Git Official Book", "https://git-scm.com/book/en/v2"),
    ],
    "security": [
        ("OWASP Top Ten", "https://owasp.org/www-project-top-ten/"),
        ("Wikipedia: Computer Security", "https://en.wikipedia.org/wiki/Computer_security"),
        ("Wikipedia: Penetration Testing", "https://en.wikipedia.org/wiki/Penetration_test"),
    ],
    "mobile": [
        ("Android Developers Docs", "https://developer.android.com/guide"),
        ("Flutter Documentation", "https://docs.flutter.dev/get-started/codelab"),
        ("Swift Official Tour", "https://docs.swift.org/swift-book/documentation/the-swift-programming-language/guidedtour/"),
        ("React Native Docs", "https://reactnative.dev/docs/getting-started"),
    ],
    "systems": [
        ("cppreference C++ Guide", "https://en.cppreference.com/w/cpp/language"),
        ("Go Official Documentation", "https://go.dev/doc/"),
        ("The Rust Programming Language", "https://doc.rust-lang.org/book/"),
        ("Wikipedia: Systems Design", "https://en.wikipedia.org/wiki/Systems_design"),
    ],
    "management": [
        ("Atlassian Agile Coach", "https://www.atlassian.com/agile"),
        ("Wikipedia: Product Management", "https://en.wikipedia.org/wiki/Product_management"),
        ("Wikipedia: Project Management", "https://en.wikipedia.org/wiki/Project_management"),
        ("Wikipedia: Strategic Management", "https://en.wikipedia.org/wiki/Strategic_management"),
    ],
    "finance": [
        ("Wikipedia: Financial Modeling", "https://en.wikipedia.org/wiki/Financial_modeling"),
        ("Wikipedia: Corporate Finance", "https://en.wikipedia.org/wiki/Corporate_finance"),
        ("Wikipedia: Financial Accounting", "https://en.wikipedia.org/wiki/Financial_accounting"),
        ("Wikipedia: Supply Chain Management", "https://en.wikipedia.org/wiki/Supply_chain_management"),
    ],
    "marketing": [
        ("Google Search Central SEO Starter Guide", "https://developers.google.com/search/docs/fundamentals/seo-starter-guide"),
        ("HubSpot Marketing Blog", "https://blog.hubspot.com/marketing"),
        ("Wikipedia: Digital Marketing", "https://en.wikipedia.org/wiki/Digital_marketing"),
        ("Wikipedia: Content Marketing", "https://en.wikipedia.org/wiki/Content_marketing"),
    ],
    "sales": [
        ("HubSpot Sales Guides", "https://blog.hubspot.com/sales"),
        ("Wikipedia: Sales", "https://en.wikipedia.org/wiki/Sales"),
        ("Wikipedia: Customer Relationship Management", "https://en.wikipedia.org/wiki/Customer_relationship_management"),
        ("Wikipedia: Negotiation", "https://en.wikipedia.org/wiki/Negotiation"),
    ],
    "communication": [
        ("Wikipedia: Public Speaking", "https://en.wikipedia.org/wiki/Public_speaking"),
        ("Wikipedia: Emotional Intelligence", "https://en.wikipedia.org/wiki/Emotional_intelligence"),
        ("Wikipedia: Critical Thinking", "https://en.wikipedia.org/wiki/Critical_thinking"),
        ("Wikipedia: Technical Writing", "https://en.wikipedia.org/wiki/Technical_writing"),
    ],
    "design": [
        ("Figma Learn Design", "https://help.figma.com/hc/en-us/categories/360002051613"),
        ("W3C Web Accessibility Initiative", "https://www.w3.org/WAI/fundamentals/accessibility-intro/"),
        ("Wikipedia: User Experience Design", "https://en.wikipedia.org/wiki/User_experience_design"),
        ("Wikipedia: Graphic Design", "https://en.wikipedia.org/wiki/Graphic_design"),
    ],
}


def make_topic_activities(
    topic_id: str,
    title: str,
    details: str,
    module_title: str,
    doc_url: str | None,
    est_minutes: int,
) -> list[dict[str, Any]]:
    """Build 4 concrete learning activities (read, practice, quiz, project) for a topic."""
    return [
        {
            "id": f"{topic_id}-read",
            "type": "read",
            "title": f"Study: {title}",
            "instructions": f"Master {title}: {details}. Take concise structured notes comparing key rules and trade-offs.",
            "est_minutes": max(15, min(35, est_minutes // 2)),
            "url": doc_url,
        },
        {
            "id": f"{topic_id}-practice",
            "type": "practice",
            "title": f"Hands-On Drill: {title}",
            "instructions": f"Apply {title} ({details}) on a focused 20-minute practical exercise inside {module_title} without copy-pasting.",
            "est_minutes": max(20, min(45, est_minutes)),
        },
        {
            "id": f"{topic_id}-quiz",
            "type": "quiz",
            "title": f"Check: {title} Mastery Quiz",
            "instructions": f"Verify understanding of {title} (>=70% pass score required to unlock next concept cleanly).",
            "est_minutes": 10,
        },
        {
            "id": f"{topic_id}-project",
            "type": "project",
            "title": f"Deliverable: {title} Mini-Build",
            "instructions": f"Produce a concrete portfolio artifact or documented output demonstrating {title} within {module_title}.",
            "est_minutes": max(25, est_minutes),
        },
    ]


def make_roadmap(
    *,
    skill_id: str,
    title: str,
    category: str,
    domain_key: str,
    aliases: list[str],
    summary: str,
    phases_spec: list[dict[str, Any]],
) -> dict[str, Any]:
    """Assemble a full 5-level research-verified KB roadmap object for one skill."""
    domain_docs = VERIFIED_DOMAIN_DOCS.get(domain_key, VERIFIED_DOMAIN_DOCS["python"])
    phases: list[dict[str, Any]] = []
    mod_counter = 1

    for p_idx, p_spec in enumerate(phases_spec, start=1):
        p_id = f"{skill_id}-p{p_idx}"
        p_title = str(p_spec["title"]).strip()
        p_obj = str(p_spec["objective"]).strip()
        modules_out: list[dict[str, Any]] = []

        for m_spec in p_spec["modules"]:
            m_id = f"m{mod_counter}"
            mod_counter += 1
            m_title = str(m_spec["title"]).strip()
            how_to_learn = str(m_spec["how_to_learn"]).strip()
            est_hours = int(m_spec.get("est_hours") or max(4, min(14, len(m_spec["topics"]) * 2 + p_idx)))

            mod_urls = m_spec.get("docs") or domain_docs[:2]
            docs_list = [{"title": d[0], "url": d[1]} for d in mod_urls if isinstance(d, (tuple, list)) and len(d) >= 2]
            if not docs_list:
                docs_list = [{"title": d[0], "url": d[1]} for d in domain_docs[:2]]
            primary_url = docs_list[0]["url"] if docs_list else None

            topics_out: list[dict[str, Any]] = []
            topic_titles_for_desc: list[str] = []
            for t_idx, t_item in enumerate(m_spec["topics"], start=1):
                if isinstance(t_item, (tuple, list)):
                    t_title = str(t_item[0]).strip()
                    t_details = str(t_item[1]).strip() if len(t_item) > 1 else f"Core concepts and practical application of {t_title}"
                    t_mins = int(t_item[2]) if len(t_item) > 2 else 35
                elif isinstance(t_item, dict):
                    t_title = str(t_item["title"]).strip()
                    t_details = str(t_item.get("details") or f"Core concepts of {t_title}").strip()
                    t_mins = int(t_item.get("est_minutes") or 35)
                else:
                    t_title = str(t_item).strip()
                    t_details = f"Core principles, workflows, and hands-on application of {t_title}"
                    t_mins = 35

                t_id = f"{skill_id}-{m_id}-t{t_idx}"
                topic_titles_for_desc.append(t_title)
                topics_out.append(
                    {
                        "id": t_id,
                        "title": {"en": t_title},
                        "details": t_details,
                        "est_minutes": t_mins,
                        "activities": make_topic_activities(t_id, t_title, t_details, m_title, primary_url, t_mins),
                    }
                )

            desc_text = f"{how_to_learn} Main topics: {', '.join(topic_titles_for_desc)}."
            modules_out.append(
                {
                    "id": m_id,
                    "title": {"en": m_title},
                    "description": {"en": desc_text},
                    "how_to_learn": how_to_learn,
                    "difficulty": "beginner" if p_idx <= 2 else ("intermediate" if p_idx <= 4 else "advanced"),
                    "est_hours": est_hours,
                    "must_have": True,
                    "docs": docs_list,
                    "topics": topics_out,
                }
            )

        phases.append(
            {
                "id": p_id,
                "title": {"en": p_title},
                "objective": {"en": p_obj},
                "milestone": f"Pass {p_title} practical project and >=70% mastery assessment.",
                "modules": modules_out,
            }
        )

    return {
        "id": skill_id,
        "title": {"en": title},
        "category": category,
        "domain_key": domain_key,
        "aliases": aliases,
        "summary": summary,
        "phases": phases,
    }
