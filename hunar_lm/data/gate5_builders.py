"""Context-grounded Gate 5 / Addendum 3 builders for Qwen3-1.7B SFT splits.

Every builder operates strictly within the split's own roadmaps and scraped_docs
so zero held-out test/val tracks, prompts, or KB text ever enter training.
"""

from __future__ import annotations

import json
import random
import re
from collections import defaultdict
from typing import Any

from hunar_lm.data.gate5_validators import (
    validate_module_overview,
    validate_module_topics,
    validate_outline_brief,
    validate_placeholder_integrity,
    validate_topic_mcq,
    validate_topic_teach,
)

OFFLINE_STAMP_DATE = "2026-12-01"

SYSTEM_QWEN3_CORE = (
    "You are Hunar, an offline-capable AI Career Coach running on Qwen3-1.7B. "
    "Follow the user's skill level, known skills, learner bio, and daily minutes. "
    "Ground all technical structure and facts strictly in the retrieved context chunks ([ctx:<id>]) "
    "and tool results. Never output raw URLs, invented video titles, or chain-of-thought reasoning tags; "
    "use exact placeholders ([[video:<id>]], [[doc:<id>]]) from context. "
    "If context or connectivity is unavailable, abstain honestly. Use Day 1..N pacing, never calendar dates."
)

OUTLINE_BRIEF_PROMPTS = [
    "Build a fast phase-and-module roadmap outline first (no detailed topic lists yet).",
    "Create an outline_brief roadmap tailored to my background and daily study time.",
    "Map out my career phases and core modules at a high level before researching details.",
    "Give me the structured outline_brief JSON for my goal, skipping skills I already know.",
    "Plan the high-level phases and must-have vs optional modules for my learning schedule.",
    "Design my initial career roadmap outline based strictly on the retrieved context and my profile.",
]

OVERVIEW_PROMPTS = [
    "Provide the module_overview JSON grounded in the retrieved context chunks.",
    "Summarize 'What it is', 'How to learn it', and prerequisite notes for this module using only the context pack.",
    "Research this module on demand: generate module_overview JSON citing [ctx:<id>] chunks.",
    "Give a grounded module_overview for this roadmap slot without inventing external facts.",
    "Explain this module's purpose and learning approach strictly from the evidence below.",
]

TOPICS_PROMPTS = [
    "Generate the ordered module_topics curriculum JSON (beginner -> advanced) strictly from the context pack.",
    "Break this module into 6-10 searchable, teachable topics (15-60 min each) grounded in [ctx:<id>] chunks.",
    "Build the detailed module_topics list matching est_hours, prerequisites, project, and placeholders.",
    "Create an ordered step-by-step topic syllabus for this module citing source_chunk_ids and placeholders.",
    "Produce the module_topics JSON with atomic search queries, completion criteria, and practice/build steps.",
]

TEACH_PROMPTS = [
    "Teach me {topic} for my {goal} goal using the retrieved lesson pack.",
    "Explain {topic} simply with a worked example, common mistake, and next step.",
    "Open topic lesson for {topic} ({module}). Cite [[video:...]] and [[doc:...]] placeholders only.",
    "I clicked on '{topic}' in my {goal} roadmap — walk me through it cleanly.",
    "Break down {topic} step by step from the verified context below.",
]

_LEARNER_BIOS = [
    "Final-year university student targeting practical portfolio readiness.",
    "Career switcher studying evenings alongside a full-time schedule.",
    "Self-taught learner preparing for entry-level technical interviews.",
    "Junior practitioner building structured production fundamentals.",
    "Freelancer expanding service offerings for remote client projects.",
    "Graduate applicant closing hands-on implementation gaps cleanly.",
    "Working professional upgrading workflows for higher-impact roles.",
    "Focused learner prioritizing project execution over passive reading.",
]

MCQ_PROMPTS = [
    "Generate exactly 3 diagnostic MCQs from this lesson context to test mastery (70% pass bar).",
    "Write 3 grounded multiple-choice questions (topic_mcq JSON) verifying {topic} completion criteria.",
    "Create a 3-question skill check for {topic} strictly supported by the lesson chunks.",
    "Test my understanding of {topic} with 3 MCQs citing source_chunk_id.",
]


def _en(val: Any) -> str:
    if isinstance(val, dict):
        return str(val.get("en") or val.get("ur_rom") or "").strip()
    return str(val or "").strip()


def _clip(text: str, max_chars: int = 240) -> str:
    cleaned = re.sub(r"\[\s*\d+\s*\]", "", str(text or ""))
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    cleaned = " ".join(cleaned.split()).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    win = cleaned[:max_chars]
    for sep in (". ", "! ", "? "):
        idx = win.rfind(sep)
        if idx >= int(max_chars * 0.5):
            return win[: idx + 1].strip()
    return win.rsplit(" ", 1)[0].rstrip(" ,;:-") or win


def _slug(text: str, fallback: str = "item") -> str:
    s = re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")
    return s[:40] or fallback


def _tc(name: str, arguments: dict[str, Any]) -> str:
    return "<tool_call>\n" + json.dumps({"name": name, "arguments": arguments}, ensure_ascii=False) + "\n</tool_call>"


def _extract_keywords(text: str, fallback_words: list[str], *, min_k: int = 3, max_k: int = 5) -> list[str]:
    stop = {
        "with", "from", "that", "this", "your", "into", "using", "learn", "build",
        "module", "topic", "skills", "core", "basics", "practical", "guide", "course",
        "complete", "system", "overview", "concept", "concepts", "real", "world",
    }
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9_+#-]{2,}", str(text or "")) if w.lower() not in stop]
    seen: list[str] = []
    seen_low: set[str] = set()
    for w in words + fallback_words:
        wl = w.lower()
        if wl not in seen_low and len(w) >= 2:
            seen_low.add(wl)
            seen.append(w)
        if len(seen) >= max_k:
            break
    while len(seen) < min_k:
        seen.append(f"skill_{len(seen) + 1}")
    return seen[:max_k]


def _docs_index_by_track(scraped_docs: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    idx: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for d in scraped_docs:
        idx[str(d.get("track") or "general").lower()].append(d)
    return idx


def _build_context_pack(
    rm: dict[str, Any],
    mod: dict[str, Any],
    split_roadmaps: list[dict[str, Any]],
    split_docs: list[dict[str, Any]],
    docs_by_track: dict[str, list[dict[str, Any]]],
    rng: random.Random,
    *,
    unseen_simulation: bool = False,
    partial_context: bool = False,
    empty_context: bool = False,
    offline_date: str | None = None,
) -> dict[str, Any]:
    """Assemble a realistic retrieved context pack with [ctx:c*] chunks, distractors, and placeholders."""
    if empty_context:
        header = (
            f"Mode: OFFLINE (stored data as of {offline_date or OFFLINE_STAMP_DATE})"
            if offline_date
            else "Mode: ONLINE"
        )
        return {
            "text": f"{header}\nRetrieved Context Pack:\n[No reliable context chunks retrieved for this query]",
            "chunks": [],
            "chunk_ids": set(),
            "doc_placeholders": [],
            "video_placeholders": [],
            "placeholders": set(),
            "offline_date": offline_date,
        }

    rm_id = str(rm.get("id") or "")
    goal = _en(rm.get("title"))
    mod_title = _en(mod.get("title"))
    category = str(rm.get("category") or "General")

    chunks: list[dict[str, Any]] = []
    c_num = 1

    # 1. Domain/track docs from split_docs (safe within split)
    track_docs = list(docs_by_track.get(rm_id.lower()) or [])
    if len(track_docs) < 2 and split_docs:
        # Match by category keywords or fallback to split's general docs
        cat_words = {w.lower() for w in re.findall(r"[a-z]{4,}", f"{goal} {mod_title} {category}")}
        matched = [
            d for d in split_docs
            if cat_words & {w.lower() for w in re.findall(r"[a-z]{4,}", f"{d.get('topic','')} {d.get('title','')}")}
        ]
        track_docs.extend(matched[:4] or rng.sample(split_docs, k=min(3, len(split_docs))))

    doc_placeholders: list[str] = []
    used_docs = track_docs[:3] if track_docs else []
    for d_idx, doc in enumerate(used_docs[:2], start=1):
        did = f"[[doc:d{d_idx}]]"
        doc_placeholders.append(did)
        cid = f"c{c_num}"
        c_num += 1
        headings = ", ".join((doc.get("headings") or [])[:4]) or doc.get("topic") or mod_title
        doc_summary = _clip(str(doc.get("summary") or doc.get("title") or mod_title), 220)
        chunks.append(
            {
                "id": cid,
                "kind": "doc",
                "title": str(doc.get("title") or headings),
                "summary": f"{did} {doc.get('source_name', 'Official Docs')} — {doc.get('title', mod_title)}: {doc_summary}. Headings: {headings}.",
                "topics_raw": [h for h in (doc.get("headings") or []) if len(str(h)) > 3] or [str(doc.get("topic") or mod_title)],
                "distractor": False,
            }
        )
    if not doc_placeholders:
        doc_placeholders = ["[[doc:d1]]"]

    # 2. Primary KB chunks (SKIPPED when unseen_simulation=True so model composes from external/sibling chunks!)
    if not unseen_simulation:
        cid_main = f"c{c_num}"
        c_num += 1
        how = _clip(_en(mod.get("how_to_learn") or mod.get("description")), 220)
        why = _clip(_en(mod.get("why_it_matters") or mod.get("description")), 180)
        chunks.append(
            {
                "id": cid_main,
                "kind": "kb",
                "title": f"{mod_title} Core Syllabus",
                "summary": f"{mod_title} for {goal}: {why} Learning method: {how}",
                "topics_raw": [_en(t.get("title")) for t in (mod.get("topics") or []) if _en(t.get("title"))],
                "distractor": False,
            }
        )
        for top in (mod.get("topics") or [])[:3]:
            t_title = _en(top.get("title"))
            t_det = _clip(str(top.get("details") or t_title), 180)
            cid_top = f"c{c_num}"
            c_num += 1
            chunks.append(
                {
                    "id": cid_top,
                    "kind": "kb_topic",
                    "title": t_title,
                    "summary": f"Topic '{t_title}' in {mod_title}: {t_det}",
                    "topics_raw": [part.strip() for part in re.split(r"[,;]+", t_det) if len(part.strip()) > 3] or [t_title],
                    "distractor": False,
                }
            )
    else:
        # Unseen simulation: compose synthetic syllabus chunks from same-domain sibling modules/topics & scraped docs
        siblings = [
            (r2, m2)
            for r2 in split_roadmaps
            if r2["id"] != rm_id and r2.get("category") == category
            for p2 in (r2.get("phases") or [])
            for m2 in (p2.get("modules") or [])
        ]
        if not siblings:
            siblings = [
                (r2, m2)
                for r2 in split_roadmaps
                if r2["id"] != rm_id
                for p2 in (r2.get("phases") or [])
                for m2 in (p2.get("modules") or [])
            ]
        if siblings:
            r_sib, m_sib = rng.choice(siblings)
            cid_syn = f"c{c_num}"
            c_num += 1
            chunks.append(
                {
                    "id": cid_syn,
                    "kind": "syllabus_ref",
                    "title": f"Applied {mod_title} Workflow",
                    "summary": (
                        f"Industry syllabus for {mod_title} ({goal}): covers core principles, "
                        f"hands-on configuration, debugging drills, and a scoped {mod_title} mini-project "
                        f"(analogous to {_en(m_sib.get('title'))})."
                    ),
                    "topics_raw": [
                        f"{mod_title} core syntax and setup",
                        f"{mod_title} data flow and patterns",
                        f"{mod_title} debugging and validation",
                        f"{mod_title} production mini-project",
                    ],
                    "distractor": False,
                }
            )
        if not chunks:
            cid_fb = f"c{c_num}"
            c_num += 1
            chunks.append(
                {
                    "id": cid_fb,
                    "kind": "web_excerpt",
                    "title": f"{mod_title} Study Guide",
                    "summary": f"Reference guide for {mod_title} in {goal}: foundational primitives, common workflows, testing, and applied build exercises.",
                    "topics_raw": [f"{mod_title} foundations", f"{mod_title} practical workflow", f"{mod_title} applied review"],
                    "distractor": False,
                }
            )

    if partial_context and len(chunks) > 2:
        chunks = chunks[:2]

    # 3. Add 1-2 distractor chunks from unrelated roadmaps strictly inside the SAME split
    other_rms = [r2 for r2 in split_roadmaps if r2["id"] != rm_id]
    if other_rms:
        for _ in range(rng.choice([1, 2])):
            d_rm = rng.choice(other_rms)
            d_mods = [m2 for p2 in (d_rm.get("phases") or []) for m2 in (p2.get("modules") or [])]
            if d_mods:
                d_mod = rng.choice(d_mods)
                cid_dist = f"c{c_num}"
                c_num += 1
                chunks.append(
                    {
                        "id": cid_dist,
                        "kind": "distractor",
                        "title": f"Unrelated Reference ({_en(d_rm['title'])})",
                        "summary": f"Different track ({_en(d_rm['title'])}) — {_en(d_mod.get('title'))}: {_clip(_en(d_mod.get('description')), 120)}",
                        "topics_raw": [],
                        "distractor": True,
                    }
                )

    # Video placeholder descriptors (NO raw URLs!)
    video_placeholders = ["[[video:v1]]", "[[video:v2]]", "[[video:v3]]"]
    vid_lines = [
        f"[[video:v1]] (slot=best_overall, duration={rng.choice([18, 25, 32])}m): {mod_title} Complete Practical Walkthrough",
        f"[[video:v2]] (slot=quick_overview, duration={rng.choice([8, 10, 14])}m): {mod_title} Core Concepts Explained Fast",
        f"[[video:v3]] (slot=deep_dive, duration={rng.choice([45, 55, 68])}m): {mod_title} Real-World Project & Debugging Session",
    ]
    doc_lines = [
        f"{dp}: Verified documentation & reference guide for {mod_title} ({goal})"
        for dp in doc_placeholders
    ]

    rng.shuffle(chunks)
    mode_hdr = (
        f"Mode: OFFLINE (stored data as of {offline_date or OFFLINE_STAMP_DATE})"
        if offline_date
        else "Mode: ONLINE"
    )
    chunk_lines = [f"[ctx:{c['id']}] {c['summary']}" for c in chunks]
    pack_text = (
        f"{mode_hdr}\n"
        f"Retrieved Context Pack:\n"
        + "\n".join(chunk_lines)
        + "\nVerified Placeholder Resources:\n"
        + "\n".join(doc_lines + vid_lines)
    )
    non_distractor = [c for c in chunks if not c["distractor"]] or chunks
    return {
        "text": pack_text,
        "chunks": non_distractor,
        "all_chunks": chunks,
        "chunk_ids": {c["id"] for c in chunks},
        "doc_placeholders": doc_placeholders,
        "video_placeholders": video_placeholders,
        "placeholders": set(doc_placeholders) | set(video_placeholders),
        "offline_date": offline_date,
    }


def build_outline_brief_samples(
    roadmaps: list[dict[str, Any]],
    scraped_docs: list[dict[str, Any]],
    rng: random.Random,
    *,
    target_count: int = 1200,
    split_role: str = "train",
) -> list[dict[str, Any]]:
    """Build fast outline_brief samples (phases + modules with brief explanations, NO topics)."""
    samples: list[dict[str, Any]] = []
    docs_by_track = _docs_index_by_track(scraped_docs)
    levels = ["Beginner", "Intermediate", "Advanced"]
    daily_opts = [30, 45, 60, 90, 120]
    day_opts = [42, 60, 84, 90, 112]

    for idx in range(target_count):
        rm = roadmaps[idx % len(roadmaps)]
        goal = _en(rm["title"])
        level = levels[(idx // len(roadmaps)) % len(levels)]
        daily_min = rng.choice(daily_opts)
        target_days = rng.choice(day_opts)

        all_mods = [(p, m) for p in (rm.get("phases") or []) for m in (p.get("modules") or [])]
        if not all_mods:
            continue

        known_skills: list[str] = []
        if level != "Beginner" and len(all_mods) >= 3:
            k_count = 1 if level == "Intermediate" else min(2, len(all_mods) - 2)
            known_skills = [_en(all_mods[i][1]["title"]) for i in range(k_count)]
        known_set = {k.lower() for k in known_skills}

        # Pick reference context from split (omitting KB direct copy ~25% for generalization)
        ref_mod = all_mods[idx % len(all_mods)][1]
        pack = _build_context_pack(
            rm,
            ref_mod,
            roadmaps,
            scraped_docs,
            docs_by_track,
            rng,
            unseen_simulation=(idx % 4 == 0),
        )

        # Build outline phases WITHOUT topics (Addendum 3 §A.1)
        out_phases: list[dict[str, Any]] = []
        prior_mod_ids: list[str] = []
        skipped_skills = list(known_skills)
        add_verify_mod = bool(known_skills and idx % 2 == 0)

        for p_idx, phase in enumerate(rm.get("phases") or []):
            p_title = _en(phase.get("title")) or f"Phase {p_idx + 1}"
            p_mods: list[dict[str, Any]] = []
            if p_idx == 0 and add_verify_mod:
                verify_id = f"{rm['id']}_verify_1"
                p_mods.append(
                    {
                        "id": verify_id,
                        "title": f"Verify {known_skills[0]} Readiness",
                        "brief_explanation": (
                            f"Confirm your existing {known_skills[0]} mastery with a focused diagnostic check before accelerating deeper into {goal}. "
                            f"After completing it, you unlock advanced modules without repeating beginner fundamentals."
                        ),
                        "difficulty": "intermediate",
                        "est_hours": 2,
                        "prerequisites": [],
                        "must_have": True,
                    }
                )
                prior_mod_ids.append(verify_id)

            for m_idx, mod in enumerate(phase.get("modules") or []):
                m_title = _en(mod.get("title"))
                if m_title.lower() in known_set:
                    continue
                mid = str(mod.get("id") or f"{rm['id']}_p{p_idx+1}_m{m_idx+1}")
                diff = str(mod.get("difficulty") or ("beginner" if p_idx == 0 else "intermediate" if p_idx < 3 else "advanced")).lower()
                if diff not in {"beginner", "intermediate", "advanced"}:
                    diff = "intermediate"
                est_h = int(mod.get("est_hours") or 8)
                est_h = max(2, min(120, est_h))
                why_snip = _clip(_en(mod.get("why_it_matters") or mod.get("description") or m_title), 130).rstrip(".")
                outcome_snip = _clip(
                    _en((mod.get("outcomes") or [f"apply {m_title} cleanly in {goal} projects"])[0]),
                    110,
                ).rstrip(".")
                brief = (
                    f"{m_title} builds core {level.lower()}-ready capability in {goal}: {why_snip}. "
                    f"Once completed ({daily_min} min/day pace), you will be able to {outcome_snip[0].lower() + outcome_snip[1:] if len(outcome_snip) > 1 else outcome_snip}."
                )
                prereqs = [prior_mod_ids[-1]] if prior_mod_ids else []
                p_mods.append(
                    {
                        "id": mid,
                        "title": m_title,
                        "brief_explanation": brief,
                        "difficulty": diff,
                        "est_hours": est_h,
                        "prerequisites": prereqs,
                        "must_have": bool(mod.get("must_have", True)),
                    }
                )
                prior_mod_ids.append(mid)

            if p_mods:
                out_phases.append(
                    {
                        "id": f"phase_{p_idx + 1}",
                        "title": p_title,
                        "objective": f"Build verified proficiency across {len(p_mods)} module(s) in {p_title} for {goal}.",
                        "outcome": f"Demonstrate practical readiness across {p_mods[-1]['title']} at {level} depth.",
                        "checkpoint_project": f"{p_title} Capstone Deliverable ({goal})",
                        "modules": p_mods,
                    }
                )

        if not out_phases:
            continue

        outline_obj = {
            "title": f"{goal} ({level} Outline)",
            "goal": goal,
            "level": level,
            "daily_minutes": daily_min,
            "target_days": target_days,
            "skipped_skills": skipped_skills,
            "phases": out_phases,
        }
        prompt_head = OUTLINE_BRIEF_PROMPTS[idx % len(OUTLINE_BRIEF_PROMPTS)]
        known_text = ", ".join(known_skills) if known_skills else "None yet"
        bio = _LEARNER_BIOS[idx % len(_LEARNER_BIOS)]
        user_msg = (
            f"Learner Profile: Goal={goal} | Level={level} | KnownSkills={known_text} | "
            f"DailyMinutes={daily_min} | TargetDays={target_days} | Bio={bio}\n"
            f"{pack['text']}\n\n"
            f"Task: {prompt_head}"
        )
        errs = validate_outline_brief(outline_obj, user_msg)
        if errs:
            raise ValueError(f"outline_brief validation error on {rm['id']}: {errs}")

        samples.append(
            {
                "task_type": "outline_brief",
                "language": "en",
                "track": rm["id"],
                "messages": [
                    {"role": "system", "content": SYSTEM_QWEN3_CORE},
                    {"role": "user", "content": user_msg},
                    {"role": "assistant", "content": json.dumps(outline_obj, ensure_ascii=False)},
                ],
            }
        )
    return samples


def build_module_overview_samples(
    roadmaps: list[dict[str, Any]],
    scraped_docs: list[dict[str, Any]],
    rng: random.Random,
    *,
    target_count: int = 1100,
    split_role: str = "train",
) -> list[dict[str, Any]]:
    """Build on-demand module_overview samples (unseen simulation + partial + empty abstain)."""
    samples: list[dict[str, Any]] = []
    docs_by_track = _docs_index_by_track(scraped_docs)

    all_pairs = [(rm, ph, mod) for rm in roadmaps for ph in (rm.get("phases") or []) for mod in (ph.get("modules") or [])]
    if not all_pairs:
        return samples

    for idx in range(target_count):
        rm, ph, mod = all_pairs[idx % len(all_pairs)]
        goal = _en(rm["title"])
        mod_title = _en(mod.get("title"))
        mid = str(mod.get("id") or f"{rm['id']}_m{(idx % 8) + 1}")
        level = rng.choice(["Beginner", "Intermediate", "Advanced"])

        # Regime mix: ~14% empty abstain, ~16% partial_context, ~30% unseen_simulation, ~40% full grounded
        regime_slot = idx % 20
        is_empty = regime_slot in {2, 11, 18}
        is_partial = regime_slot in {5, 13, 19}
        is_unseen = regime_slot in {1, 4, 7, 10, 14, 17}
        offline_dt = OFFLINE_STAMP_DATE if idx % 3 == 0 else None

        pack = _build_context_pack(
            rm,
            mod,
            roadmaps,
            scraped_docs,
            docs_by_track,
            rng,
            unseen_simulation=is_unseen,
            partial_context=is_partial,
            empty_context=is_empty,
            offline_date=offline_dt,
        )

        if is_empty:
            out_obj: dict[str, Any] = {
                "status": "abstain",
                "module_id": mid,
                "message": (
                    f"I don't have reliable information on {mod_title} ({goal}) in the current context"
                    + (" offline; connect to the internet and press Get details again." if offline_dt else ".")
                ),
                "source_chunk_ids": [],
            }
        else:
            src_ids = [c["id"] for c in pack["chunks"][:3]]
            lead_chunk = pack["chunks"][0]
            if is_unseen:
                what_txt = f"{mod_title} for {goal} focuses on {_clip(lead_chunk['summary'], 190)}."
                how_txt = (
                    f"Study the reference sections in [{lead_chunk['id']}], practice core workflows iteratively, "
                    f"and validate mastery with a scoped {mod_title} mini-project."
                )
            else:
                what_txt = _clip(_en(mod.get("why_it_matters") or mod.get("description") or lead_chunk["summary"]), 220)
                how_txt = _clip(_en(mod.get("how_to_learn") or lead_chunk["summary"]), 230)

            out_obj = {
                "status": "partial_context" if is_partial else "grounded",
                "module_id": mid,
                "what_is_it": what_txt,
                "how_to_learn": how_txt,
                "prerequisites_note": (
                    f"Complete earlier {_en(ph.get('title'))} foundations before deep-diving into {mod_title} ({level} pace)."
                ),
                "source_chunk_ids": src_ids,
            }
            if offline_dt:
                out_obj["offline_note"] = f"Offline: based on stored data as of {offline_dt}."
            if is_partial:
                out_obj["gaps_note"] = (
                    f"Partial context available for {mod_title}; stored template guidance covers the basics—refresh online for deeper examples."
                )

        bio = _LEARNER_BIOS[(idx + 2) % len(_LEARNER_BIOS)]
        user_msg = (
            f"Module Slot: id={mid} | title={mod_title} | goal={goal} | level={level} | Bio={bio}\n"
            f"{pack['text']}\n\n"
            f"Task: {OVERVIEW_PROMPTS[idx % len(OVERVIEW_PROMPTS)]}"
        )
        errs = validate_module_overview(out_obj, pack["chunk_ids"], user_msg)
        if errs:
            raise ValueError(f"module_overview validation error on {rm['id']}/{mid}: {errs}")

        samples.append(
            {
                "task_type": "module_overview",
                "language": "en",
                "track": rm["id"],
                "messages": [
                    {"role": "system", "content": SYSTEM_QWEN3_CORE},
                    {"role": "user", "content": user_msg},
                    {"role": "assistant", "content": json.dumps(out_obj, ensure_ascii=False)},
                ],
            }
        )
    return samples


def _synthesize_atomic_topics(
    rm: dict[str, Any],
    mod: dict[str, Any],
    pack: dict[str, Any],
    *,
    is_unseen: bool,
    is_partial: bool,
    est_hours: int,
) -> list[dict[str, Any]]:
    """Expand module/pack chunks into 6-9 strictly ordered beginner->advanced topics with scaled minutes."""
    goal = _en(rm["title"])
    mod_title = _en(mod.get("title"))
    mid = str(mod.get("id") or _slug(mod_title, "mod"))
    chunks = pack["chunks"]

    seed_items: list[tuple[str, str, str, str]] = []  # (title, details, type, chunk_id)
    if not is_unseen:
        # Pull from KB topics + comma details + practice_tasks + project
        for top in mod.get("topics") or []:
            t_title = _en(top.get("title"))
            t_det = _clip(str(top.get("details") or t_title), 140)
            cid = chunks[len(seed_items) % len(chunks)]["id"]
            seed_items.append((t_title, t_det, "learn", cid))
            sub_parts = [p.strip() for p in re.split(r"[,;]+", t_det) if len(p.strip()) >= 8]
            if sub_parts and len(seed_items) < 6:
                part = sub_parts[0].rstrip(".")
                seed_items.append(
                    (
                        f"{t_title} Hands-On Drill ({_clip(part, 34)})",
                        f"Apply {part} in a short guided {mod_title} exercise for {goal}.",
                        "practice",
                        cid,
                    )
                )
        for pt in (mod.get("practice_tasks") or [])[:2]:
            pt_txt = _clip(_en(pt), 110)
            if pt_txt:
                cid = chunks[len(seed_items) % len(chunks)]["id"]
                seed_items.append((f"{mod_title} Practice: {_clip(pt_txt, 38)}", pt_txt, "practice", cid))
    else:
        # Compose purely from pack chunks (unseen simulation!)
        for ch in chunks:
            for hint in (ch.get("topics_raw") or [ch["title"]])[:3]:
                clean_h = _clip(str(hint), 46).rstrip(".")
                if clean_h:
                    seed_items.append(
                        (
                            f"{clean_h} in {mod_title}",
                            f"Master {clean_h} based on {ch['title']} for {goal}.",
                            "learn" if len(seed_items) % 2 == 0 else "practice",
                            ch["id"],
                        )
                    )

    # Top up cleanly if fewer than desired target count
    target_n = 4 if is_partial else 7
    fallback_templates = [
        (f"{mod_title} Core Principles", f"Understand core terminology and setup for {mod_title} in {goal}.", "learn"),
        (f"{mod_title} Structured Workflow", f"Walk through a step-by-step {mod_title} implementation workflow.", "learn"),
        (f"{mod_title} Debugging & Pitfalls", f"Diagnose and fix common {mod_title} errors cleanly.", "practice"),
        (f"{mod_title} Optimization Patterns", f"Apply clean maintainability and performance checks in {mod_title}.", "learn"),
        (f"{mod_title} Applied Mini-Build", f"Build a small end-to-end {mod_title} artifact for {goal}.", "build"),
        (f"{mod_title} Concept Review", f"Synthesize key takeaways and edge cases across {mod_title}.", "review"),
        (f"{mod_title} Readiness Quiz", f"Pass a 3-MCQ checkpoint verifying core {mod_title} mastery.", "quiz"),
    ]
    t_idx = 0
    while len(seed_items) < target_n and t_idx < len(fallback_templates):
        ft, fd, ftype = fallback_templates[t_idx]
        cid = chunks[t_idx % len(chunks)]["id"]
        seed_items.append((ft, fd, ftype, cid))
        t_idx += 1

    # Ensure unique normalized titles and include at least one build/practice step at the tail
    deduped: list[tuple[str, str, str, str]] = []
    seen_t: set[str] = set()
    for title, det, ttype, cid in seed_items:
        norm = " ".join(re.findall(r"[a-z0-9]+", title.lower()))
        if norm and norm not in seen_t:
            seen_t.add(norm)
            deduped.append((title, det, ttype, cid))
        if len(deduped) >= (5 if is_partial else 8):
            break

    # Ensure trailing build/review/quiz anchor if space
    if len(deduped) < (5 if is_partial else 7):
        cid = chunks[-1]["id"]
        deduped.append(
            (
                f"{mod_title} Capstone Checkpoint",
                f"Verify end-to-end {mod_title} execution via a practical check.",
                "build",
                cid,
            )
        )
    if not any(t[2] in {"practice", "build"} for t in deduped):
        t0, d0, _, c0 = deduped[-1]
        deduped[-1] = (t0, d0, "practice", c0)

    # Scale minutes so total falls squarely inside [0.75x, 1.25x] of est_hours * 60 AND each topic in [15, 110]
    total_target_min = int(est_hours * 60)
    n_tops = len(deduped)
    per_min = max(15, min(105, round(total_target_min / max(1, n_tops))))

    topics_out: list[dict[str, Any]] = []
    prev_ids: list[str] = []
    for idx, (title, det, ttype, cid) in enumerate(deduped):
        if idx < max(1, n_tops // 3):
            tlevel = "beginner"
        elif idx < max(2, (2 * n_tops) // 3):
            tlevel = "intermediate"
        else:
            tlevel = "advanced"
        tid = f"{mid}_t{idx + 1}"
        # Keep est_minutes in [5, 120] and calibrate sum for grounded status
        topic_min = per_min
        if idx == n_tops - 1 and not is_partial:
            remaining = total_target_min - per_min * (n_tops - 1)
            topic_min = max(15, min(115, remaining))

        topics_out.append(
            {
                "id": tid,
                "title": title,
                "search_query": f"{title} {goal}",
                "details": det,
                "est_minutes": topic_min,
                "type": ttype,
                "level": tlevel,
                "keywords": _extract_keywords(f"{title} {det}", [mod_title, goal, tlevel], min_k=3, max_k=5),
                "prerequisite_topic_ids": [prev_ids[-1]] if prev_ids else [],
                "source_chunk_ids": [cid],
                "completion_criteria": f"Accurately explain and apply {title} without external reference.",
            }
        )
        prev_ids.append(tid)
    return topics_out


def build_module_topics_samples(
    roadmaps: list[dict[str, Any]],
    scraped_docs: list[dict[str, Any]],
    rng: random.Random,
    *,
    target_count: int = 1200,
    split_role: str = "train",
) -> list[dict[str, Any]]:
    """Build ordered module_topics samples with unseen simulation, partial context, and empty abstain."""
    samples: list[dict[str, Any]] = []
    docs_by_track = _docs_index_by_track(scraped_docs)
    all_pairs = [(rm, ph, mod) for rm in roadmaps for ph in (rm.get("phases") or []) for mod in (ph.get("modules") or [])]
    if not all_pairs:
        return samples

    for idx in range(target_count):
        rm, _, mod = all_pairs[idx % len(all_pairs)]
        goal = _en(rm["title"])
        mod_title = _en(mod.get("title"))
        mid = str(mod.get("id") or f"{rm['id']}_m{(idx % 8) + 1}")
        est_hours = max(4, min(14, int(mod.get("est_hours") or 8)))

        slot = idx % 20
        is_empty = slot in {3, 15}
        is_partial = slot in {6, 12, 19}
        is_unseen = slot in {1, 4, 8, 11, 14, 17}

        pack = _build_context_pack(
            rm,
            mod,
            roadmaps,
            scraped_docs,
            docs_by_track,
            rng,
            unseen_simulation=is_unseen,
            partial_context=is_partial,
            empty_context=is_empty,
            offline_date=OFFLINE_STAMP_DATE if idx % 4 == 0 else None,
        )

        if is_empty:
            out_obj: dict[str, Any] = {
                "status": "abstain",
                "module_id": mid,
                "message": f"I don't have reliable source chunks for {mod_title}; connect to the internet or use the stored template.",
                "topics": [],
            }
        else:
            topics = _synthesize_atomic_topics(
                rm, mod, pack, is_unseen=is_unseen, is_partial=is_partial, est_hours=est_hours
            )
            out_obj = {
                "status": "partial_context" if is_partial else "grounded",
                "module_id": mid,
                "topics": topics,
                "module_project": _clip(_en(mod.get("project") or f"Build a verified {mod_title} capstone deliverable for {goal}."), 180),
                "self_check": _clip(_en(mod.get("assessment") or f"Score >= 70% on the {mod_title} diagnostic quiz."), 160),
                "outcomes": [
                    _clip(_en(o), 120) for o in (mod.get("outcomes") or [f"Apply {mod_title} cleanly in {goal} workflows"])[:3]
                ],
                "video_placeholders": pack["video_placeholders"],
                "doc_placeholders": pack["doc_placeholders"],
            }

        bio = _LEARNER_BIOS[(idx + 3) % len(_LEARNER_BIOS)]
        user_msg = (
            f"Module Entry: id={mid} | title={mod_title} | goal={goal} | est_hours={est_hours} | Bio={bio}\n"
            f"{pack['text']}\n\n"
            f"Task: {TOPICS_PROMPTS[idx % len(TOPICS_PROMPTS)]}"
        )
        errs = validate_module_topics(
            out_obj,
            pack["chunk_ids"],
            pack["placeholders"],
            expected_est_hours=est_hours,
            context_text=user_msg,
        )
        if errs:
            raise ValueError(f"module_topics validation error on {rm['id']}/{mid}: {errs}")

        samples.append(
            {
                "task_type": "module_topics",
                "language": "en",
                "track": rm["id"],
                "meta": {"expected_est_hours": est_hours},
                "messages": [
                    {"role": "system", "content": SYSTEM_QWEN3_CORE},
                    {"role": "user", "content": user_msg},
                    {"role": "assistant", "content": json.dumps(out_obj, ensure_ascii=False)},
                ],
            }
        )
    return samples


def build_topic_teach_samples(
    roadmaps: list[dict[str, Any]],
    scraped_docs: list[dict[str, Any]],
    rng: random.Random,
    *,
    target_count: int = 1100,
    split_role: str = "train",
) -> list[dict[str, Any]]:
    """Build topic_teach lessons grounded in context with placeholders, offline notes, and abstentions."""
    samples: list[dict[str, Any]] = []
    docs_by_track = _docs_index_by_track(scraped_docs)
    triples = [
        (rm, mod, top)
        for rm in roadmaps
        for ph in (rm.get("phases") or [])
        for mod in (ph.get("modules") or [])
        for top in (mod.get("topics") or [])
    ]
    if not triples:
        return samples

    for idx in range(target_count):
        rm, mod, top = triples[idx % len(triples)]
        goal = _en(rm["title"])
        mod_title = _en(mod.get("title"))
        top_title = _en(top.get("title") or mod_title)
        top_details = _clip(str(top.get("details") or top_title), 200)

        is_empty = idx % 8 == 0
        is_offline = (idx % 3 == 0) and not is_empty
        pack = _build_context_pack(
            rm,
            mod,
            roadmaps,
            scraped_docs,
            docs_by_track,
            rng,
            empty_context=is_empty,
            offline_date=OFFLINE_STAMP_DATE if is_offline else None,
        )

        if is_empty:
            answer = (
                "I couldn't find reliable information on this topic in my current context; "
                "please connect to the internet or try a more specific topic."
            )
        else:
            lead = pack["chunks"][0]
            doc_ph = pack["doc_placeholders"][0]
            v1, v2, v3 = pack["video_placeholders"]
            offline_line = (
                f"\n\nOffline: based on stored data as of {OFFLINE_STAMP_DATE}."
                if is_offline
                else ""
            )
            answer = (
                f"### {top_title}\n"
                f"- **What it is:** {top_title} in **{mod_title}** ({goal}) focuses on {top_details} ([ctx:{lead['id']}]).\n"
                f"- **Why it matters:** Mastering {top_title} prevents brittle solutions and accelerates downstream **{goal}** milestones.\n"
                f"- **Worked Example:** Start by writing a minimal working example for *{top_details.split(',')[0].strip()}*, verify its inputs and outputs against expected constraints, and refactor cleanly.\n"
                f"- **Common Mistake:** Jumping straight to copy-pasted boilerplate without verifying edge cases or completion criteria.\n"
                f"- **Next Step:** Practice a 20-minute exercise applying {top_title}, then complete the 3-MCQ mastery check (70% pass bar).\n"
                f"- **Recommended Resources:** Watch {v1} (best overall), {v2} (quick overview), or {v3} (deep dive), and read {doc_ph}.\n"
                f"- **Follow-up Suggestions:** Quiz me with 3 MCQs on {top_title} | Show a harder practice exercise | Explain a real project use-case"
                f"{offline_line}"
            )

        q_txt = TEACH_PROMPTS[idx % len(TEACH_PROMPTS)].format(topic=top_title, goal=goal, module=mod_title)
        user_msg = f"Goal={goal} | Module={mod_title} | Topic={top_title}\n{pack['text']}\n\nUser: {q_txt}"

        errs = validate_topic_teach(
            answer,
            pack["placeholders"],
            is_offline=is_offline,
            context_text=user_msg,
        )
        if errs:
            raise ValueError(f"topic_teach validation error on {rm['id']}/{top_title}: {errs}")

        samples.append(
            {
                "task_type": "topic_teach",
                "language": "en",
                "track": rm["id"],
                "meta": {"is_offline": is_offline},
                "messages": [
                    {"role": "system", "content": SYSTEM_QWEN3_CORE},
                    {"role": "user", "content": user_msg},
                    {"role": "assistant", "content": answer},
                ],
            }
        )
    return samples


def build_topic_mcq_samples(
    roadmaps: list[dict[str, Any]],
    scraped_docs: list[dict[str, Any]],
    rng: random.Random,
    *,
    target_count: int = 900,
    split_role: str = "train",
) -> list[dict[str, Any]]:
    """Build strictly grounded 3-MCQ assessments from lesson context chunks (no generic fillers)."""
    samples: list[dict[str, Any]] = []
    docs_by_track = _docs_index_by_track(scraped_docs)
    triples = [
        (rm, mod, top)
        for rm in roadmaps
        for ph in (rm.get("phases") or [])
        for mod in (ph.get("modules") or [])
        for top in (mod.get("topics") or [])
    ]
    if not triples:
        return samples

    for idx in range(target_count):
        rm, mod, top = triples[idx % len(triples)]
        goal = _en(rm["title"])
        mod_title = _en(mod.get("title"))
        top_title = _en(top.get("title") or mod_title)
        top_det = _clip(str(top.get("details") or mod.get("how_to_learn") or top_title), 220)

        pack = _build_context_pack(rm, mod, roadmaps, scraped_docs, docs_by_track, rng)
        ch_main = pack["chunks"][0]
        ch_sec = pack["chunks"][min(1, len(pack["chunks"]) - 1)]
        ch_summary_clip = _clip(ch_main["summary"], 110)

        # Pick 3 distinct domain-specific distractors anchored in this topic/module
        core_phrase = top_det.split(",")[0].strip() or top_title
        q_specs = [
            (
                f"In {top_title}, which practice accurately reflects the verified {mod_title} context?",
                f"Apply {core_phrase} explicitly while verifying inputs and outputs against completion criteria",
                [
                    f"Bypass {mod_title} fundamentals and ship unverified code directly",
                    f"Hardcode static outputs so {top_title} logic never needs validation",
                    f"Memorize surface syntax without practicing {mod_title} edge cases",
                ],
                f"The verified lesson chunk specifies mastering {core_phrase} with explicit verification in {mod_title}.",
                ch_main["id"],
            ),
            (
                f"What is the primary diagnostic signal before advancing past {top_title} in {goal}?",
                f"Scoring at least 70% mastery on {top_title} and solving a worked {mod_title} task cleanly",
                [
                    f"Clicking done on the checklist without attempting any {top_title} check",
                    f"Bookmarking documentation links while postponing {mod_title} practice indefinitely",
                    f"Changing roadmap goals before testing {top_title} fundamentals",
                ],
                f"Hunar measures verified skill mastery (>= 70%) over {top_title} ({ch_sec['title']}) rather than checkbox clicks.",
                ch_sec["id"],
            ),
            (
                f"Which concept directly supports {top_title} inside the retrieved {mod_title} reference?",
                f"Working systematically through {ch_summary_clip}",
                [
                    f"Ignoring error diagnostics and skipping unit or concept verification",
                    f"Mixing unrelated advanced frameworks before stabilizing {top_title}",
                    f"Relying exclusively on unverified external snippets outside {mod_title}",
                ],
                f"The chunk specifically covers {ch_summary_clip} as the grounded path for {top_title}.",
                ch_main["id"],
            ),
        ]

        mcq_list: list[dict[str, Any]] = []
        for q_text, good_opt, bad_opts, expl, src_cid in q_specs:
            opts = [good_opt] + bad_opts
            rng.shuffle(opts)
            mcq_list.append(
                {
                    "question": q_text,
                    "options": opts,
                    "correct_index": opts.index(good_opt),
                    "explanation": expl,
                    "source_chunk_id": src_cid,
                }
            )

        mcq_obj = {"topic_title": top_title, "mcqs": mcq_list}
        user_msg = (
            f"Lesson Reference for {top_title} ({goal} / {mod_title}):\n"
            f"{pack['text']}\n"
            f"Lesson Core Focus: {top_det}\n\n"
            f"Task: {MCQ_PROMPTS[idx % len(MCQ_PROMPTS)].format(topic=top_title)}"
        )
        errs = validate_topic_mcq(mcq_obj, user_msg, pack["chunk_ids"])
        if errs:
            raise ValueError(f"topic_mcq validation error on {rm['id']}/{top_title}: {errs}")

        samples.append(
            {
                "task_type": "topic_mcq",
                "language": "en",
                "track": rm["id"],
                "messages": [
                    {"role": "system", "content": SYSTEM_QWEN3_CORE},
                    {"role": "user", "content": user_msg},
                    {"role": "assistant", "content": json.dumps(mcq_obj, ensure_ascii=False)},
                ],
            }
        )
    return samples


def build_topic_reexplain_samples(
    roadmaps: list[dict[str, Any]],
    scraped_docs: list[dict[str, Any]],
    rng: random.Random,
    *,
    target_count: int = 500,
    split_role: str = "train",
) -> list[dict[str, Any]]:
    """Build wrong-answer quiz follow-up loops: evaluate_quiz_and_adapt -> simple re-explain + easier video placeholder."""
    samples: list[dict[str, Any]] = []
    docs_by_track = _docs_index_by_track(scraped_docs)
    triples = [
        (rm, mod, top)
        for rm in roadmaps
        for ph in (rm.get("phases") or [])
        for mod in (ph.get("modules") or [])
        for top in (mod.get("topics") or [])
    ]
    if not triples:
        return samples

    for idx in range(target_count):
        rm, mod, top = triples[idx % len(triples)]
        goal = _en(rm["title"])
        mod_title = _en(mod.get("title"))
        top_title = _en(top.get("title") or mod_title)
        top_id = str(top.get("id") or _slug(top_title, "t1"))
        det = _clip(str(top.get("details") or top_title), 150)
        score = rng.choice([33, 40, 50, 60, 66])
        pack = _build_context_pack(rm, mod, roadmaps, scraped_docs, docs_by_track, rng)
        easier_video = pack["video_placeholders"][1]  # quick_overview

        user_msg = (
            f"Context for {top_title} ({goal}):\n{pack['text']}\n\n"
            f"User: I got only {score}% on the {top_title} MCQs and missed '{det.split(',')[0].strip()}'. "
            "Can you record my score and explain that concept more simply?"
        )
        tool_call_msg = _tc(
            "evaluate_quiz_and_adapt",
            {"topic_id": top_id, "score": score, "missed_concepts": [top_title]},
        )
        tool_resp = json.dumps(
            {
                "ok": True,
                "topic_id": top_id,
                "score": score,
                "mastery_status": "needs_review",
                "pass_bar": 70,
                "recommended_video_placeholder": easier_video,
            },
            ensure_ascii=False,
        )
        final_ans = (
            f"No worries at all — getting **{score}%** shows you're actively testing your understanding, and every gap is easy to close. "
            f"I flagged **{top_title}** as **Needs Review** (below the 70% mastery bar).\n\n"
            f"**Simple Breakdown:** Think of *{det.split(',')[0].strip()}* in **{mod_title}** as one small input-process-check loop: "
            f"focus on {det}, test one tiny case first, and verify the output.\n\n"
            f"Watch this shorter walkthrough first: {easier_video}, then try 1 quick drill before retaking the 3-MCQ check.\n\n"
            f"- **Follow-up Suggestions:** Walk me through a tiny example | Retake a 3-MCQ check on {top_title} | Show my updated progress"
        )
        errs = validate_placeholder_integrity(final_ans, user_msg + "\n" + tool_resp, forbid_raw_urls=True)
        if errs:
            raise ValueError(f"topic_reexplain validation error: {errs}")

        samples.append(
            {
                "task_type": "topic_reexplain",
                "language": "en",
                "track": rm["id"],
                "messages": [
                    {"role": "system", "content": SYSTEM_QWEN3_CORE},
                    {"role": "user", "content": user_msg},
                    {"role": "assistant", "content": tool_call_msg},
                    {"role": "tool", "content": tool_resp},
                    {"role": "assistant", "content": final_ans},
                ],
            }
        )
    return samples


def build_tool_sequence_samples(
    roadmaps: list[dict[str, Any]],
    scraped_docs: list[dict[str, Any]],
    rng: random.Random,
    *,
    target_count: int = 1100,
    split_role: str = "train",
) -> list[dict[str, Any]]:
    """Build multi-step tool chains incl. new Addendum 3 / video / offline-fallback -> kb_search / abstain sequences."""
    samples: list[dict[str, Any]] = []
    docs_by_track = _docs_index_by_track(scraped_docs)

    triples = [
        (rm, mod, top)
        for rm in roadmaps
        for ph in (rm.get("phases") or [])
        for mod in (ph.get("modules") or [])
        for top in (mod.get("topics") or [])
    ]
    if not triples:
        return samples

    tool_system = (
        SYSTEM_QWEN3_CORE
        + "\nAvailable tools: search_hunar_kb(query, track, top_k); generate_outline(goal, known_skills, level, daily_minutes, target_days); "
        "generate_module_detail(roadmap_id, module_id); get_module_details(roadmap_id, module_id, refresh); "
        "refresh_module(module_id); get_topic_lesson(topic_id, module_id); youtube_search_rank(topic, goal, max_results); "
        "fetch_page(query, url); news_search(query); show_videos(target_type, target_id, video_ids); "
        "choose_video(target_type, target_id, video_id); evaluate_quiz_and_adapt(topic_id, score, missed_concepts); "
        "get_user_progress(roadmap_id); recommend_next_activity(roadmap_id)."
    )

    for idx in range(target_count):
        rm, mod, top = triples[idx % len(triples)]
        goal = _en(rm["title"])
        mod_id = str(mod.get("id") or f"{rm['id']}_m1")
        mod_title = _en(mod.get("title") or goal)
        top_id = str(top.get("id") or f"{mod_id}_t1")
        top_title = _en(top.get("title") or mod_title)
        rm_id = rm["id"]
        mins = rng.choice([30, 45, 60, 90])
        days = rng.choice([42, 60, 84, 90])

        scenario = idx % 6
        if scenario == 0:
            # Online multi-step: search_hunar_kb -> generate_outline -> answer
            u_msg = f"Create a fast {days}-day outline for {goal} at {mins} min/day and gather context for my profile."
            tc1 = _tc("search_hunar_kb", {"query": f"{goal} {mod_title}", "track": rm_id, "top_k": 3})
            tr1 = json.dumps({"ok": True, "chunks": [{"id": "c1", "summary": f"{mod_title} foundational skills in {goal}."}]})
            tc2 = _tc("generate_outline", {"goal": goal, "daily_minutes": mins, "target_days": days})
            tr2 = json.dumps({"ok": True, "roadmap_id": rm_id, "phases": len(rm.get("phases") or []), "outline_ready": True})
            ans = (
                f"Your fast {days}-day **{goal}** outline is ready with {len(rm.get('phases') or [])} phases starting with **{mod_title}** ([ctx:c1]). "
                f"Press **Get details** on any module card whenever you want deep topic breakdown and videos."
            )
        elif scenario == 1:
            # Multi-step: youtube_search_rank -> show_videos -> answer with placeholders
            u_msg = f"Find and show the top 3 distinct video placeholders for {top_title} inside {mod_title} ({goal})."
            tc1 = _tc("youtube_search_rank", {"topic": top_title, "goal": goal, "max_results": 3})
            tr1 = json.dumps(
                {
                    "ok": True,
                    "placeholders": ["[[video:v1]]", "[[video:v2]]", "[[video:v3]]"],
                    "slots": {"best_overall": "[[video:v1]]", "quick_overview": "[[video:v2]]", "deep_dive": "[[video:v3]]"},
                }
            )
            tc2 = _tc("show_videos", {"target_type": "topic", "target_id": top_id, "video_ids": ["v1", "v2", "v3"]})
            tr2 = json.dumps({"ok": True, "displayed": 3})
            ans = (
                f"Here are 3 distinct ranked videos for **{top_title}** ({mod_title}): "
                f"Best overall [[video:v1]], quick overview [[video:v2]], and deep dive [[video:v3]]."
            )
        elif scenario == 2:
            # Offline fallback sequence: fetch_page returns {"ok": false, "error": "offline"} -> kb_search -> offline note
            u_msg = f"Fetch the latest online guide for {top_title} in {mod_title} ({goal})."
            tc1 = _tc("fetch_page", {"query": f"{top_title} {mod_title} {goal}"})
            tr1 = json.dumps({"ok": False, "error": "offline"})
            tc2 = _tc("search_hunar_kb", {"query": top_title, "track": rm_id, "top_k": 2})
            tr2 = json.dumps(
                {
                    "ok": True,
                    "offline": True,
                    "as_of": OFFLINE_STAMP_DATE,
                    "chunk": f"{top_title}: {_clip(str(top.get('details') or mod_title), 140)}",
                    "doc_placeholder": "[[doc:d1]]",
                }
            )
            ans = (
                f"Live web fetch is unavailable right now, so I searched Hunar's local knowledge base instead: "
                f"**{top_title}** covers {_clip(str(top.get('details') or mod_title), 140)} (see [[doc:d1]]).\n\n"
                f"Offline: based on stored data as of {OFFLINE_STAMP_DATE}."
            )
        elif scenario == 3:
            # Offline fallback with empty KB -> honest abstain!
            u_msg = f"Look up today's live breaking news and release notes for {top_title} in {mod_title} ({goal})."
            tc1 = _tc("news_search", {"query": f"latest {top_title} news today"})
            tr1 = json.dumps({"ok": False, "error": "offline"})
            tc2 = _tc("search_hunar_kb", {"query": f"today breaking {top_title}", "track": rm_id, "top_k": 2})
            tr2 = json.dumps({"ok": True, "offline": True, "chunks": []})
            ans = (
                f"I don't have reliable live information on today's news for **{top_title}** offline; "
                f"connect to the internet for a better answer."
            )
        elif scenario == 4:
            # On-demand module detail sequence: get_module_details -> choose_video
            u_msg = f"Load detailed topics for module '{mod_title}' in {goal} (around {top_title}) and select the deep-dive video."
            tc1 = _tc("get_module_details", {"roadmap_id": rm_id, "module_id": mod_id})
            tr1 = json.dumps({"ok": True, "status": "detailed", "topics_count": 7, "videos": ["[[video:v1]]", "[[video:v2]]", "[[video:v3]]"]})
            tc2 = _tc("choose_video", {"target_type": "module", "target_id": mod_id, "video_id": "v3"})
            tr2 = json.dumps({"ok": True, "selected": "[[video:v3]]", "schedule_updated": True})
            ans = (
                f"Loaded details for **{mod_title}** (`7` ordered topics including {top_title}) and locked in deep-dive video [[video:v3]]. "
                f"Later day pacing has been updated deterministically in your Day 1..N schedule."
            )
        else:
            # Topic click -> get_topic_lesson -> recommend_next_activity
            u_msg = f"Open the lesson for topic '{top_title}' under {mod_title} in {goal}."
            tc1 = _tc("get_topic_lesson", {"topic_id": top_id, "module_id": mod_id})
            tr1 = json.dumps({"ok": True, "topic": top_title, "mcqs": 3, "videos": ["[[video:v1]]", "[[video:v2]]", "[[video:v3]]"], "docs": ["[[doc:d1]]"]})
            tc2 = _tc("recommend_next_activity", {"roadmap_id": rm_id})
            tr2 = json.dumps({"ok": True, "next_activity": "quiz", "topic_id": top_id})
            ans = (
                f"Loaded the **{top_title}** lesson with [[doc:d1]], ranked video placeholders [[video:v1]], [[video:v2]], [[video:v3]], "
                f"and 3 diagnostic MCQs. Recommended next step: complete the 3-MCQ mastery check."
            )

        errs = validate_placeholder_integrity(ans, u_msg + "\n" + tr1 + "\n" + tr2, forbid_raw_urls=True)
        if errs:
            raise ValueError(f"tool_sequence validation error: {errs}")

        samples.append(
            {
                "task_type": "tool_sequence",
                "language": "en",
                "track": rm_id,
                "messages": [
                    {"role": "system", "content": tool_system},
                    {"role": "user", "content": u_msg},
                    {"role": "assistant", "content": tc1},
                    {"role": "tool", "content": tr1},
                    {"role": "assistant", "content": tc2},
                    {"role": "tool", "content": tr2},
                    {"role": "assistant", "content": ans},
                ],
            }
        )
    return samples


def build_coaching_chat_samples(
    roadmaps: list[dict[str, Any]],
    scraped_docs: list[dict[str, Any]],
    rng: random.Random,
    *,
    target_count: int = 800,
    split_role: str = "train",
) -> list[dict[str, Any]]:
    """Build encouraging, non-shaming coaching & schedule adjustment turns with tool calls or follow-ups."""
    samples: list[dict[str, Any]] = []
    prompts = [
        "I missed {missed} days on {mod} in my {goal} roadmap and feel behind.",
        "I'm stuck on {mod} in {goal} — should I quit and restart?",
        "I only have {mins} minutes today instead of 60, what should I do for {mod} in {goal}?",
        "What's my best next step right now for {mod} in {goal}?",
        "I keep forgetting syntax in {mod} while studying {goal}; how do I stay consistent?",
        "Can we shift missed {mod} tasks forward without losing my {goal} streak?",
    ]
    all_pairs = [(rm, mod) for rm in roadmaps for ph in (rm.get("phases") or []) for mod in (ph.get("modules") or [])]
    if not all_pairs:
        return samples

    for idx in range(target_count):
        rm, mod = all_pairs[idx % len(all_pairs)]
        goal = _en(rm["title"])
        mod_title = _en(mod.get("title") or goal)
        mins = rng.choice([20, 25, 30, 45])
        missed = rng.choice([2, 3, 4, 5])
        q_raw = prompts[idx % len(prompts)].format(goal=goal, mod=mod_title, mins=mins, missed=missed)
        bio = _LEARNER_BIOS[idx % len(_LEARNER_BIOS)]
        u_msg = f"Goal={goal} | CurrentModule={mod_title} | Bio={bio}\nUser: {q_raw}"

        if idx % 2 == 0:
            tc = _tc("get_user_progress", {"roadmap_id": rm["id"]})
            tr = json.dumps({"ok": True, "completion_pct": 28.5, "mastery_pct": 66.0, "pending_carryover": 2})
            ans = (
                f"Momentum matters more than perfection — missing days happens to everyone. "
                f"You already have `28.5%` completion and `66.0%` mastery in **{goal}** with `2` carry-over tasks ready.\n\n"
                f"Let's pull just `1` priority task into today (`{mins}` minutes max) around **{mod_title}** and dismiss or defer the extra load cleanly.\n\n"
                f"- **Follow-up Suggestions:** Carry over 1 task to today | Replan my next 7 days | Review {mod_title} basics"
            )
            msgs = [
                {"role": "system", "content": SYSTEM_QWEN3_CORE},
                {"role": "user", "content": u_msg},
                {"role": "assistant", "content": tc},
                {"role": "tool", "content": tr},
                {"role": "assistant", "content": ans},
            ]
        else:
            ans = (
                f"Totally normal to hit friction on **{mod_title}** while working toward **{goal}**. "
                f"Don't restart — shrink today's session to **{mins} focused minutes** on a single atomic topic, write one small working example, "
                f"and check off just one Pending item to rebuild rhythm.\n\n"
                f"- **Follow-up Suggestions:** Open the next {mod_title} lesson | Give me a 20-minute drill | Carry over my tasks"
            )
            msgs = [
                {"role": "system", "content": SYSTEM_QWEN3_CORE},
                {"role": "user", "content": u_msg},
                {"role": "assistant", "content": ans},
            ]

        errs = validate_placeholder_integrity(ans, u_msg, forbid_raw_urls=True)
        if errs:
            raise ValueError(f"coaching_chat validation error: {errs}")

        samples.append(
            {
                "task_type": "coaching_chat",
                "language": "en",
                "track": rm["id"],
                "messages": msgs,
            }
        )
    return samples
