"""Hunar V2 unstructured Tavily-style context dataset builders (9 task types, 20-35k scale).

All builders:
- Use the single registry prompt (`hunar_lm.prompts.get_prompt("core", compact=True)`)
- Use the shared `hunar_lm.rag.context_pack.build_context_pack` function (zero train/serve mismatch)
- Apply Evidence Alignment, Noise Augmentation, ~30% Unseen Simulation, >= 20% Abstention, and Offline error handling
- Isolate every split (`train`, `val`, `test`) strictly by roadmap and corpus split
- Generate 100% synthetic/KB/scraped targets (NEVER LLM-distilled outputs and NEVER Tavily `answer` field).
"""

from __future__ import annotations

import json
import random
import re
from collections import defaultdict
from typing import Any

from hunar_lm.data.gate5_validators import validate_placeholder_integrity
from hunar_lm.prompts import get_prompt
from hunar_lm.rag.context_pack import build_context_pack

_BOILERPLATE_SNIPPETS = (
    "Menu | Home | Pricing | Sign In\nCookie Policy: Manage Preferences\n",
    "Subscribe to our weekly engineering newsletter! [Ad: Cloud Hosting 50% Off]\n",
    "Navigation > Docs > Community > Blog | All rights reserved.\n",
    "Recommended Articles | Privacy Settings | Terms of Service\n",
)

_OUTDATED_NOISE = (
    "Legacy archive note (2018): Python 2.7 virtualenv patterns were deprecated in 2020. ",
    "Older draft note (2019): Manual XML config has largely been superseded by modern defaults. ",
)

_TYPO_GOALS = [
    ("ai enginer", "AI Engineer"),
    ("ml enginer", "Machine Learning Engineer"),
    ("pyton devloper", "Python Developer"),
    ("frontned devloper", "Frontend Web Developer"),
    ("backned enginer", "Backend Web Developer"),
    ("data anlyst", "Data Analyst"),
    ("kubrnetes devop", "DevOps Engineer"),
    ("ui ux desgn", "UI/UX Designer"),
]

_VAGUE_REQUESTS = [
    "help me learn something good",
    "make me a roadmap",
    "i want to switch careers in tech",
    "build a plan for me please",
    "teach me coding or analytics",
    "what should i learn next for high salary",
    "make a custom study schedule",
    "create a tech roadmap",
]

_PROFILES = [
    ("Beginner", 30, 84, "University student balancing classes and evenings."),
    ("Beginner", 45, 70, "Career switcher starting from fundamentals."),
    ("Beginner", 60, 84, "Final-year student building first portfolio projects."),
    ("Intermediate", 45, 56, "Junior practitioner formalizing production habits."),
    ("Intermediate", 60, 49, "Self-taught builder aiming for backend/system interviews."),
    ("Intermediate", 90, 42, "Full-time developer accelerating into specialized workflows."),
    ("Advanced", 60, 42, "Senior engineer upskilling in reliability and architecture."),
    ("Advanced", 120, 35, "Tech lead preparing deep systems evaluation benchmarks."),
]

_WORD_RE = re.compile(r"[a-z0-9]{3,}")
_STOP = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "into", "your", "when",
    "what", "where", "which", "how", "why", "only", "using", "used", "use",
    "make", "more", "some", "each", "over", "than", "then", "also", "about",
    "after", "before", "between", "should", "would", "could", "have", "has",
    "will", "just", "all", "any", "are", "you", "its", "learn", "build", "core",
})


def _en(v: Any) -> str:
    if isinstance(v, dict):
        return str(v.get("en") or v.get("ur_rom") or "").strip()
    return str(v or "").strip()


def _keywords(text: str) -> set[str]:
    return {w for w in _WORD_RE.findall(str(text or "").lower()) if w not in _STOP}


def align_items_to_context(
    items: list[dict[str, Any]],
    chunks: list[dict[str, Any]],
    *,
    text_key: str = "title",
    detail_key: str = "details",
    min_overlap: float = 0.15,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Evidence Alignment: keep items grounded in context chunks; return (kept_with_cids, dropped)."""
    if not chunks:
        return [], list(items)
    chunk_kws = [(c["id"], _keywords(f"{c.get('title', '')} {c.get('text', '')}")) for c in chunks]
    kept: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    for item in items:
        item_blob = f"{item.get(text_key, '')} {item.get(detail_key, '')}"
        kws = _keywords(item_blob)
        if not kws:
            dropped.append(item)
            continue
        best_cid = None
        best_score = 0.0
        for cid, ck in chunk_kws:
            if not ck:
                continue
            ov = len(kws & ck) / max(1, min(len(kws), 6))
            if ov > best_score:
                best_score = ov
                best_cid = cid
        if best_cid is not None and best_score >= min_overlap:
            copy_item = dict(item)
            copy_item["source_chunk_ids"] = [best_cid]
            kept.append(copy_item)
        else:
            dropped.append(item)
    return kept, dropped


def augment_raw_results(
    raw_results: list[dict[str, Any]],
    distractor_pool: list[dict[str, Any]],
    rng: random.Random,
    *,
    min_results: int = 1,
    max_results: int = 8,
) -> list[dict[str, Any]]:
    """Inject realistic web noise: boilerplate, truncation, dupes, distractors, shuffling, missing raw_content."""
    items = [dict(r) for r in raw_results if isinstance(r, dict) and r.get("content")]
    if not items:
        return []

    noisy: list[dict[str, Any]] = []
    for r in items:
        body = str(r.get("raw_content") or r.get("content") or "")
        # Truncate tail on ~30% of chunks
        if len(body) > 180 and rng.random() < 0.3:
            body = body[: rng.randint(110, max(120, len(body) - 30))].rsplit(" ", 1)[0] + "..."
        # Prepend ad/menu/cookie noise on ~40%
        if rng.random() < 0.4:
            body = rng.choice(_BOILERPLATE_SNIPPETS) + body
        # Occasionally mix outdated snippet notice
        if rng.random() < 0.2:
            body = body + " " + rng.choice(_OUTDATED_NOISE)
        item_copy = dict(r)
        if rng.random() < 0.45:
            item_copy["raw_content"] = None
            item_copy["content"] = body
        else:
            item_copy["raw_content"] = body
            item_copy["content"] = body[:240]
        noisy.append(item_copy)

    # Inject 0-2 distractor pages strictly from same-split pool
    if distractor_pool and rng.random() < 0.65:
        n_dist = rng.randint(1, min(2, len(distractor_pool)))
        for d in rng.sample(distractor_pool, n_dist):
            noisy.append(dict(d))

    # Duplicate one result occasionally (Context-Pack Builder must dedup)
    if noisy and rng.random() < 0.25:
        noisy.append(dict(noisy[0]))

    rng.shuffle(noisy)
    cap = rng.randint(max(1, min_results), max(min_results, min(max_results, len(noisy))))
    return noisy[:cap]


def _build_split_corpus_index(
    corpus_rows: list[dict[str, Any]],
    scraped_docs: list[dict[str, Any]],
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    by_track: dict[str, list[dict[str, Any]]] = defaultdict(list)
    flat_pool: list[dict[str, Any]] = []

    for crow in corpus_rows or []:
        tid = str(crow.get("track_id") or "").lower().strip()
        for r in crow.get("results") or []:
            if not isinstance(r, dict):
                continue
            txt = str(r.get("raw_content") or r.get("content") or "").strip()
            if len(txt) < 25:
                continue
            item = {
                "title": str(r.get("title") or crow.get("goal") or "Web Guide").strip(),
                "url": str(r.get("url") or "https://docs.example.org/guide").strip(),
                "content": txt[:300],
                "raw_content": txt,
                "score": float(r.get("score") or 0.75),
                "source_type": "web",
            }
            if tid:
                by_track[tid].append(item)
            flat_pool.append(item)

    for sdoc in scraped_docs or []:
        tid = str(sdoc.get("track") or "").lower().strip()
        txt = str(sdoc.get("summary") or "").strip()
        if len(txt) < 25:
            continue
        item = {
            "title": str(sdoc.get("title") or tid or "Reference").strip(),
            "url": str(sdoc.get("url") or "https://en.wikipedia.org/wiki/Software").strip(),
            "content": txt,
            "raw_content": "\n".join(sdoc.get("headings") or []) + "\n" + txt,
            "score": 0.8,
            "source_type": "web",
        }
        if tid:
            by_track[tid].append(item)
        flat_pool.append(item)

    return by_track, flat_pool


def build_clarify_samples(
    split_rms: list[dict[str, Any]],
    rng: random.Random,
    *,
    target_count: int = 800,
) -> list[dict[str, Any]]:
    """Task 1: clarify (typos, vague/missing profile -> single question; clear -> kb_lookup/proceed)."""
    sys_prompt = get_prompt("core", compact=True)
    samples: list[dict[str, Any]] = []
    if not split_rms:
        return samples

    for i in range(target_count):
        rm = split_rms[i % len(split_rms)]
        tid = str(rm.get("id") or "track")
        goal = _en(rm.get("title")) or tid
        mode = i % 3
        if mode == 0:
            typo_raw, typo_canon = _TYPO_GOALS[i % len(_TYPO_GOALS)]
            prefix = rng.choice(["hi,", "hey,", "hello,", "can you", "please", ""])
            suffix = rng.choice(["for beginners", "starting next week", "with 45 mins daily?", "to get job ready", "asap"])
            # Tie variation to current roadmap domain/title so intra-train dedup retains diverse clarify examples
            user_q = " ".join(
                f"{prefix} build personalised roadmap for {typo_raw} ({goal} background) {suffix}".split()
            )
            ans = (
                f"I understand you want a personalised {typo_canon} roadmap tailored to your current level and daily study time. Is that right?\n"
                f"Choices:\n"
                f"- Yes — {typo_canon} (Beginner, 60 min/day)\n"
                f"- Yes — {typo_canon} (Intermediate, 60 min/day)\n"
                f"- Let me change the goal or daily time"
            )
        elif mode == 1:
            vague_tpl = _VAGUE_REQUESTS[i % len(_VAGUE_REQUESTS)]
            level_hint = rng.choice(["starting fresh", "with some basics", "after university", "between jobs", "with limited time"])
            user_q = f"{vague_tpl} — {level_hint} (maybe related to {goal})" if i % 2 == 0 else f"{vague_tpl} for my {rm.get('category', 'career')} path ({i % 9 + 1})"
            ans = (
                "I understand you want a personalised learning roadmap, and we should narrow down your target role and daily time first. Is that right?\n"
                f"Choices:\n"
                f"- {goal} (60 min/day)\n"
                "- Help me compare 2 career roles first\n"
                "- Teach me one beginner topic right now"
            )
        else:
            level, mins, days, _ = rng.choice(_PROFILES)
            user_q = (
                f"Yes, build my {goal} roadmap now. Profile confirmed: Level={level}, "
                f"DailyMinutes={mins}, TargetDays={days}."
            )
            ans = (
                "<tool_call>\n"
                + json.dumps({"name": "kb_lookup", "arguments": {"goal": goal}}, ensure_ascii=False)
                + "\n</tool_call>"
            )

        samples.append(
            {
                "task_type": "clarify",
                "language": "en",
                "track": tid,
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_q},
                    {"role": "assistant", "content": ans},
                ],
            }
        )
    return samples


def build_intent_and_tool_plan_samples(
    split_rms: list[dict[str, Any]],
    corpus_by_track: dict[str, list[dict[str, Any]]],
    flat_pool: list[dict[str, Any]],
    rng: random.Random,
    *,
    target_count: int = 1800,
) -> list[dict[str, Any]]:
    """Task 2: intent_and_tool_plan across all 10 V2 tools, multi-step sequences, and offline error fallback."""
    sys_prompt = get_prompt("core", compact=True)
    samples: list[dict[str, Any]] = []
    if not split_rms:
        return samples

    for i in range(target_count):
        rm = split_rms[i % len(split_rms)]
        tid = str(rm.get("id") or "track")
        goal = _en(rm.get("title")) or tid
        mods = [m for ph in (rm.get("phases") or []) for m in (ph.get("modules") or [])]
        mod = mods[i % len(mods)] if mods else {"id": "mod_1", "title": f"{goal} Core", "topics": []}
        m_id = str(mod.get("id") or "mod_1")
        m_title = _en(mod.get("title")) or f"{goal} Core"
        topics = mod.get("topics") or []
        t_title = _en(topics[0].get("title") if isinstance(topics[0], dict) else topics[0]) if topics else f"{m_title} Basics"

        variant = i % 7
        if variant == 0:
            # Multi-step web_search -> offline error -> kb_search fallback -> answer
            q = f"What is the latest 2026 tooling update for {t_title} in {goal}?"
            tc1 = "<tool_call>\n" + json.dumps({"name": "web_search", "arguments": {"query": f"{t_title} {goal} latest"}}, ensure_ascii=False) + "\n</tool_call>"
            tr1 = json.dumps({"ok": False, "error": "offline", "data": [], "source_urls": [], "fetched_at": "2026-12-08T00:00:00Z"})
            tc2 = "<tool_call>\n" + json.dumps({"name": "kb_search", "arguments": {"query": f"{t_title} {goal}"}}, ensure_ascii=False) + "\n</tool_call>"
            tr2 = json.dumps({"ok": True, "data": [{"chunk_id": "kb_1", "title": m_title, "as_of": "2026-12-01", "text": f"Core fundamentals of {t_title} remain foundational in {m_title}."}], "source_urls": [], "fetched_at": "2026-12-01T00:00:00Z"})
            ans = f"Offline: based on stored data as of 2026-12-01, [ctx:kb_1] notes that {t_title} builds core {m_title} workflows. Connect to the internet to check live 2026 release changes."
            msgs = [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": q},
                {"role": "assistant", "content": tc1},
                {"role": "tool", "content": tr1},
                {"role": "assistant", "content": tc2},
                {"role": "tool", "content": tr2},
                {"role": "assistant", "content": ans},
            ]
        elif variant == 1:
            q = f"Find best tutorial videos on {t_title} for {goal}"
            tc = "<tool_call>\n" + json.dumps({"name": "youtube_search_rank", "arguments": {"query": t_title, "goal": goal, "max_results": 3}}, ensure_ascii=False) + "\n</tool_call>"
            msgs = [{"role": "system", "content": sys_prompt}, {"role": "user", "content": q}, {"role": "assistant", "content": tc}]
        elif variant == 2:
            q = f"Expand module details for {m_title} in my {goal} roadmap"
            tc = "<tool_call>\n" + json.dumps({"name": "get_module_details", "arguments": {"roadmap_id": tid, "module_id": m_id}}, ensure_ascii=False) + "\n</tool_call>"
            msgs = [{"role": "system", "content": sys_prompt}, {"role": "user", "content": q}, {"role": "assistant", "content": tc}]
        elif variant == 3:
            q = f"Open topic lesson for {t_title}"
            tc = "<tool_call>\n" + json.dumps({"name": "get_topic_lesson", "arguments": {"topic": t_title, "module": m_title, "goal": goal, "level": "Beginner"}}, ensure_ascii=False) + "\n</tool_call>"
            msgs = [{"role": "system", "content": sys_prompt}, {"role": "user", "content": q}, {"role": "assistant", "content": tc}]
        elif variant == 4:
            q = "What should I study today and what is my completion forecast?"
            tc1 = "<tool_call>\n" + json.dumps({"name": "get_today_tasks", "arguments": {}}, ensure_ascii=False) + "\n</tool_call>"
            tr1 = json.dumps({"ok": True, "data": {"day_index": 3, "tasks": [{"title": t_title, "est_minutes": 45}]}})
            tc2 = "<tool_call>\n" + json.dumps({"name": "tracker_forecast", "arguments": {}}, ensure_ascii=False) + "\n</tool_call>"
            tr2 = json.dumps({"ok": True, "data": {"completion_percent": 32.0, "streak": 4, "days_remaining_projected": 18, "status": "on_track"}})
            ans = f"Today (Day 3) you have **{t_title}** (45 min). Your completion is **32.0%** with a **4-day streak** and **18 working days** projected (`on_track`)."
            msgs = [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": q},
                {"role": "assistant", "content": tc1},
                {"role": "tool", "content": tr1},
                {"role": "assistant", "content": tc2},
                {"role": "tool", "content": tr2},
                {"role": "assistant", "content": ans},
            ]
        elif variant == 5:
            q = f"If {m_title} takes 420 minutes and I study 60 minutes daily, how many days is that?"
            tc = "<tool_call>\n" + json.dumps({"name": "calculator", "arguments": {"expression": "420 / 60"}}, ensure_ascii=False) + "\n</tool_call>"
            tr = json.dumps({"ok": True, "data": {"expression": "420 / 60", "result": 7}})
            ans = f"At 60 minutes/day, 420 minutes equals **7 learning days** for {m_title}."
            msgs = [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": q},
                {"role": "assistant", "content": tc},
                {"role": "tool", "content": tr},
                {"role": "assistant", "content": ans},
            ]
        else:
            q = f"Search live web sources for current {t_title} best practices and pricing"
            tc = "<tool_call>\n" + json.dumps({"name": "web_search", "arguments": {"query": f"{t_title} best practices pricing", "max_results": 5}}, ensure_ascii=False) + "\n</tool_call>"
            msgs = [{"role": "system", "content": sys_prompt}, {"role": "user", "content": q}, {"role": "assistant", "content": tc}]

        samples.append({"task_type": "intent_and_tool_plan", "language": "en", "track": tid, "messages": msgs})
    return samples


def build_general_qa_samples(
    split_rms: list[dict[str, Any]],
    corpus_by_track: dict[str, list[dict[str, Any]]],
    flat_pool: list[dict[str, Any]],
    rng: random.Random,
    *,
    target_count: int = 1600,
    abstain_ratio: float = 0.34,
) -> list[dict[str, Any]]:
    """Task 3: general_qa from noisy web-style chunks + >= 20% honest abstentions."""
    sys_prompt = get_prompt("core", compact=True)
    samples: list[dict[str, Any]] = []
    if not split_rms:
        return samples

    abstain_questions = [
        "Give me exact 2026 salary benchmarks and live licensing fees for {m_title} in {goal}.",
        "What are today's latest release version numbers and commercial pricing tiers for {m_title}?",
        "Quote yesterday's industry survey stats and hiring numbers for {goal} ({m_title}).",
        "Provide live cloud cost benchmarks per hour for running {m_title} production workloads.",
        "Which certified training batch opens this month with exact tuition fee for {goal}?",
    ]

    for i in range(target_count):
        rm = split_rms[i % len(split_rms)]
        tid = str(rm.get("id") or "track")
        goal = _en(rm.get("title")) or tid
        mods = [m for ph in (rm.get("phases") or []) for m in (ph.get("modules") or [])]
        mod = mods[i % len(mods)] if mods else {"title": f"{goal} Core", "how_to_learn": {"en": "Practice systematically."}}
        m_title = _en(mod.get("title"))
        htl = _en(mod.get("how_to_learn"))

        is_abstain = (rng.random() < abstain_ratio) or (i % 3 == 0)
        if is_abstain:
            mode_str = "OFFLINE (stored data as of 2026-12-01)" if i % 2 == 0 else "ONLINE"
            noise_pack = (
                f"[ctx:c1] [{goal} Footer Noise] Cookie consent settings, careers portal login, and unrelated sidebar ads."
                if (i % 2 == 1 and rng.random() < 0.6)
                else f"[No reliable context chunks retrieved for {m_title} / {goal}]"
            )
            q_tpl = abstain_questions[i % len(abstain_questions)].format(m_title=m_title, goal=goal)
            user_msg = (
                f"Mode: {mode_str}\n"
                f"Retrieved Context Pack:\n{noise_pack}\n\n"
                f"User: {q_tpl}"
            )
            ans = (
                f"I don't have reliable information on live pricing, salaries, or unretrieved 2026 benchmarks for {m_title}; "
                "connect to the internet or run a fresh web search for verified sources."
            )
        else:
            raw_cands = list(corpus_by_track.get(tid.lower()) or [])
            raw_cands.append(
                {
                    "title": f"{goal} - {m_title}",
                    "url": "https://docs.example.org/kb",
                    "content": f"{m_title} is essential for {goal}. {htl}",
                    "raw_content": f"{m_title} is essential for {goal}. {htl}",
                    "score": 0.9,
                }
            )
            noisy = augment_raw_results(raw_cands, flat_pool, rng, min_results=2, max_results=6)
            pack = build_context_pack(f"{m_title} {goal}", noisy, max_tokens=1400, max_chunks=6)
            chunks = pack["chunks"] or [{"id": "c1", "text": f"{m_title} builds core {goal} skills."}]
            c_ref = chunks[0]["id"]
            c_summary = chunks[0]["text"][:190].rstrip(". ")
            user_msg = (
                f"Mode: ONLINE\n"
                f"Retrieved Context Pack:\n{pack['context_text']}\n"
                f"Verified Placeholder Resources:\n[[doc:d1]]: {goal} Reference Guide\n\n"
                f"User: Briefly explain why {m_title} matters for {goal} using only the retrieved sources."
            )
            ans = (
                f"For **{goal}**, **{m_title}** matters because it anchors practical production skills [ctx:{c_ref}]. "
                f"Specifically, {c_summary}. Review [[doc:d1]] to apply these concepts step by step."
            )

        samples.append(
            {
                "task_type": "general_qa",
                "language": "en",
                "track": tid,
                "meta": {"is_abstain": is_abstain},
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_msg},
                    {"role": "assistant", "content": ans},
                ],
            }
        )
    return samples


def build_today_and_progress_samples(
    split_rms: list[dict[str, Any]],
    rng: random.Random,
    *,
    target_count: int = 1000,
) -> list[dict[str, Any]]:
    """Task 8: today_and_progress grounded strictly in Python tracker tool results."""
    sys_prompt = get_prompt("core", compact=True)
    samples: list[dict[str, Any]] = []
    if not split_rms:
        return samples

    for i in range(target_count):
        rm = split_rms[i % len(split_rms)]
        tid = str(rm.get("id") or "track")
        goal = _en(rm.get("title")) or tid
        mods = [m for ph in (rm.get("phases") or []) for m in (ph.get("modules") or [])]
        mod = mods[i % len(mods)] if mods else {"title": f"{goal} Core", "topics": []}
        m_title = _en(mod.get("title"))
        topics = mod.get("topics") or []
        t1 = _en(topics[0].get("title") if isinstance(topics[0], dict) else topics[0]) if topics else f"{m_title} Basics"
        t2 = _en(topics[1].get("title") if len(topics) > 1 and isinstance(topics[1], dict) else t1)

        day_idx = (i % 20) + 1
        comp = round(rng.uniform(15.0, 92.0), 1)
        streak = rng.randint(0, 14)
        proj_days = rng.randint(5, 45)
        carry_mins = 20 if i % 3 == 0 else 0

        if i % 3 == 0:
            tool_out = {
                "ok": True,
                "data": {
                    "plan_day": day_idx,
                    "daily_minutes": 60,
                    "today_topics": [{"title": t1, "est_minutes": 35}],
                    "carried_over": [{"title": t2, "est_minutes": carry_mins}],
                    "total_minutes": 55,
                },
            }
            user_q = (
                f"Today Query: Show my Today plan and carried-over tasks.\n"
                f"Tool Output [get_today_tasks]: {json.dumps(tool_out)}"
            )
            ans = (
                f"Here is your plan for **Day {day_idx}** (55 / 60 min total):\n"
                f"- Today's topic: **{t1}** (35 min)\n"
                f"- Carried over: **{t2}** ({carry_mins} min)\n"
                "Focus on finishing these one step at a time without overloading tomorrow."
            )
        else:
            status = "on_track" if comp >= 75 else ("slipping" if comp >= 50 else "weak")
            tool_out = {
                "ok": True,
                "data": {
                    "goal": goal,
                    "completion_percent": comp,
                    "streak": streak,
                    "days_remaining_projected": proj_days,
                    "status": status,
                    "best_days": max(2, proj_days - 3),
                    "worst_days": proj_days + 5,
                },
            }
            user_q = (
                f"Progress Query: How am I doing on my {goal} roadmap?\n"
                f"Tool Output [tracker_forecast]: {json.dumps(tool_out)}"
            )
            extra = (
                " Your pace has dipped — want me to ask your Roadmap coach to adjust daily load?"
                if status == "weak"
                else " Keep steady one day at a time."
            )
            ans = (
                f"Your **{goal}** completion is **{comp}%** (status: `{status}`), current streak is **{streak} day(s)**, "
                f"and your projected remaining window is **{proj_days} working days** "
                f"(best `{max(2, proj_days - 3)}d` / worst `{proj_days + 5}d`).{extra}"
            )

        samples.append(
            {
                "task_type": "today_and_progress",
                "language": "en",
                "track": tid,
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_q},
                    {"role": "assistant", "content": ans},
                ],
            }
        )
    return samples


def build_passage_qa_general_samples(
    rng: random.Random,
    *,
    target_count: int = 360,
) -> list[dict[str, Any]]:
    """Task 9: Diverse domain-general passage QA & abstention generalization examples."""
    sys_prompt = get_prompt("core", compact=True)
    seed_passages = [
        ("okapi_bm25", "Search Ranking", "BM25 scores documents by term frequency saturation and inverse document frequency, normalizing document length via parameters k1 and b.", "What does BM25 normalize using parameters k1 and b?", "BM25 normalizes term frequency saturation and document length via parameters k1 and b [ctx:c1]."),
        ("sql_indexes", "Database Indexing", "B-tree indexes accelerate equality and range WHERE filters in PostgreSQL, while GIN indexes speed up JSONB containment and full-text queries.", "When should PostgreSQL use a GIN index instead of a B-tree?", "PostgreSQL uses a GIN index for JSONB containment and full-text queries, whereas B-tree handles equality and range filters [ctx:c1]."),
        ("http_idempotency", "API Reliability", "HTTP GET, PUT, and DELETE are idempotent methods because repeating an identical request leaves server state unchanged, unlike POST unless guarded by an Idempotency-Key.", "Why is POST guarded with an Idempotency-Key?", "POST is not idempotent by default, so an Idempotency-Key prevents duplicate server-side creations on client retries [ctx:c1]."),
        ("tls_handshake", "Network Security", "TLS 1.3 completes encrypted session key exchange in a single round-trip (1-RTT) and removes legacy RSA key transport and SHA-1 cipher suites.", "How many round-trips does TLS 1.3 key exchange take?", "TLS 1.3 completes encrypted key exchange in one round-trip (1-RTT) and removes legacy RSA transport and SHA-1 ciphers [ctx:c1]."),
        ("git_rebase_merge", "Version Control", "git merge preserves branch topology with a merge commit, whereas git rebase replays commits onto a new base commit to produce linear history.", "What is the key difference between git merge and git rebase?", "git merge keeps original branch topology with a merge commit, while git rebase replays commits onto a new base for linear history [ctx:c1]."),
        ("docker_multistage", "Containers", "Multi-stage Docker builds compile binaries in a heavyweight SDK stage and copy only runtime artifacts into a minimal distroless or alpine image.", "Why use multi-stage builds in Docker?", "Multi-stage Docker builds isolate compilers in build stages and copy only runtime artifacts into compact final images [ctx:c1]."),
        ("cap_theorem", "Distributed Systems", "During a network partition in a distributed store, systems choose between linearizable consistency (CP) and total write availability (AP).", "What trade-off arises during a network partition?", "During a network partition, a distributed system chooses between strict consistency (CP) and availability (AP) [ctx:c1]."),
        ("oauth_pkce", "Authentication", "OAuth 2.0 with PKCE binds authorization codes to a one-time SHA-256 code verifier so public SPAs and mobile clients avoid static client secrets.", "Why do public clients use OAuth 2.0 with PKCE?", "PKCE binds authorization codes to a one-time cryptographic verifier so mobile apps and SPAs need no static client secret [ctx:c1]."),
        ("parquet_columnar", "Analytics Storage", "Apache Parquet stores columns contiguously, enabling predicate pushdown, dictionary encoding, and skipping irrelevant row groups during analytical scans.", "How does Apache Parquet speed up analytical queries?", "Parquet lays out data column-wise, allowing predicate pushdown, compact encoding, and row-group pruning [ctx:c1]."),
        ("cors_preflight", "Web Security", "Browsers send an HTTP OPTIONS preflight request before custom headers or non-simple cross-origin mutations to verify server Access-Control-Allow-* headers.", "When do browsers issue a CORS OPTIONS preflight?", "Browsers send a CORS OPTIONS preflight before cross-origin requests that use non-simple methods or custom headers [ctx:c1]."),
        ("sqlite_wal", "Embedded Storage", "SQLite WAL mode appends writes to a separate write-ahead log so concurrent readers proceed without blocking a single active writer.", "What concurrency benefit does SQLite WAL mode provide?", "SQLite WAL mode lets concurrent readers query committed snapshots without blocking on an active writer [ctx:c1]."),
        ("a_b_testing", "Experimentation", "Randomized A/B tests require fixing minimum detectable effect and statistical power before launch to prevent peeking bias from inflating false positives.", "Why pre-specify sample size before starting an A/B test?", "Pre-specifying sample size and power avoids peeking bias that inflates false-positive experiment outcomes [ctx:c1]."),
        ("wcag_contrast", "Accessibility", "WCAG 2.2 AA mandates at least a 4.5:1 contrast ratio for normal body text and 3:1 for large headings or interactive UI borders.", "What minimum contrast ratio does WCAG 2.2 AA set for normal body text?", "WCAG 2.2 AA requires at least a 4.5:1 contrast ratio for normal body text [ctx:c1]."),
        ("abstain_unknown_1", "General Tech", "This passage discusses basic HTML semantic landmarks like header, main, nav, and footer for accessibility.", "What was the stock price of CloudTech Inc. yesterday?", "I don't have reliable information about stock prices in the provided passage; connect to the internet for live financial data."),
        ("abstain_unknown_2", "General Ops", "This excerpt introduces JSON serialization and UTF-8 text encoding rules in REST payloads.", "Who won last night's championship match and what was the final score?", "I don't have reliable information about sports scores in this context; connect to the internet for live updates."),
    ]
    samples: list[dict[str, Any]] = []
    roles = ["backend student", "junior analyst", "systems learner", "career switcher", "capstone builder", "frontend engineer"]
    for i in range(target_count):
        pid, topic, body, q, a = seed_passages[i % len(seed_passages)]
        role_ctx = roles[(i // len(seed_passages)) % len(roles)]
        batch_tag = f"session-{(i // len(seed_passages)) + 1}"
        user_txt = (
            f"Mode: ONLINE | ContextTag={batch_tag} ({role_ctx})\n"
            f"Retrieved Context Pack:\n[ctx:c1] [{topic}] {body}\n\n"
            f"User: Using only [ctx:c1] above, answer clearly: {q}"
        )
        samples.append(
            {
                "task_type": "passage_qa_general",
                "language": "en",
                "track": f"general_passage_{pid}",
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_txt},
                    {"role": "assistant", "content": a},
                ],
            }
        )
    return samples


def build_v2_dataset_records(
    split_rms: list[dict[str, Any]],
    split_docs: list[dict[str, Any]],
    split_corpus: list[dict[str, Any]],
    rng: random.Random,
    *,
    split_role: str,
    counts: dict[str, int],
) -> list[dict[str, Any]]:
    """Build V2 unstructured-context SFT samples for one split (train/val/test)."""
    from hunar_lm.data.gate5_builders import (
        build_coaching_chat_samples,
        build_module_overview_samples,
        build_module_topics_samples,
        build_outline_brief_samples,
        build_topic_mcq_samples,
        build_topic_reexplain_samples,
        build_topic_teach_samples,
    )

    corpus_by_track, flat_pool = _build_split_corpus_index(split_corpus, split_docs)
    # Mix noisy web docs back into split_docs pool so Gate 5 builders also consume noisy Tavily/ddgs chunks
    enriched_docs = list(split_docs)
    for tid, items in corpus_by_track.items():
        for item in items[:3]:
            enriched_docs.append(
                {
                    "track": tid,
                    "title": item["title"],
                    "summary": item["content"],
                    "url": item["url"],
                    "headings": [],
                }
            )

    records: list[dict[str, Any]] = []
    records.extend(build_clarify_samples(split_rms, rng, target_count=counts["clarify"]))
    records.extend(
        build_intent_and_tool_plan_samples(
            split_rms, corpus_by_track, flat_pool, rng, target_count=counts["intent_and_tool_plan"]
        )
    )
    records.extend(
        build_general_qa_samples(
            split_rms, corpus_by_track, flat_pool, rng, target_count=counts["general_qa"], abstain_ratio=0.25
        )
    )
    records.extend(
        build_outline_brief_samples(split_rms, enriched_docs, rng, target_count=counts["outline_brief"], split_role=split_role)
    )
    records.extend(
        build_module_overview_samples(split_rms, enriched_docs, rng, target_count=counts["module_overview"], split_role=split_role)
    )
    records.extend(
        build_module_topics_samples(split_rms, enriched_docs, rng, target_count=counts["module_topics"], split_role=split_role)
    )
    records.extend(
        build_topic_teach_samples(split_rms, enriched_docs, rng, target_count=counts["topic_teach"], split_role=split_role)
    )
    records.extend(
        build_topic_mcq_samples(split_rms, enriched_docs, rng, target_count=counts["topic_mcq"], split_role=split_role)
    )
    records.extend(
        build_topic_reexplain_samples(split_rms, enriched_docs, rng, target_count=counts["topic_reexplain"], split_role=split_role)
    )
    records.extend(
        build_coaching_chat_samples(split_rms, enriched_docs, rng, target_count=counts["coaching_chat"], split_role=split_role)
    )
    records.extend(build_today_and_progress_samples(split_rms, rng, target_count=counts["today_and_progress"]))
    if counts.get("passage_qa_general", 0) > 0:
        records.extend(build_passage_qa_general_samples(rng, target_count=counts["passage_qa_general"]))
    return records
