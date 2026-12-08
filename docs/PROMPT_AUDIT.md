# Hunar V2 — Agent & Model Prompt Audit

Date: 2026-12-08  
Status: Completed in Gate **G2** -> Replaced by single registry at [hunar_lm/prompts/](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/hunar_lm/prompts/registry.py).

---

## 1. Audited Inventory & Measured Lengths

| Prompt / File | Location | Chars | Words | Est. Tokens (`w × 1.33`) | Current Role |
| :--- | :--- | ---: | ---: | ---: | :--- |
| `SUPERVISOR_PROMPT` | [supervisor.py](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/backend/agents/supervisor.py) | 4,884 | 747 | ~994 | Live Supervisor chat system prompt |
| `ROADMAP_PROMPT` | [roadmap.py](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/backend/agents/roadmap.py) | 2,943 | 473 | ~629 | Live Roadmap agent prompt |
| `TRACKER_PROMPT` | [tracker.py](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/backend/agents/tracker.py) | 2,199 | 367 | ~488 | Live Tracker LLM check-in prompt |
| `MENTOR_SYSTEM_PROMPT` | [qwen_agent_runtime.py](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/backend/agents/qwen_agent_runtime.py) | 532 | 84 | ~112 | Qwen runtime mentor prompt |
| `SYSTEM_BLUEPRINT_PROMPT` | [qwen_roadmap_builder.py](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/backend/agents/qwen_roadmap_builder.py) | 359 | 53 | ~70 | Legacy one-shot blueprint prompt |
| `SYSTEM_WORKSPACE_PROMPT` | [qwen_roadmap_builder.py](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/backend/agents/qwen_roadmap_builder.py) | 514 | 71 | ~94 | Legacy topic workspace prompt |
| `CORE_ARCHITECT_SYSTEM_PROMPT` | [core_roadmap_agent.py](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/backend/agents/core_roadmap_agent.py) | 4,045 | 409 | ~544 | XML schema + Google Search prompt |
| `DELTA_PERSONALIZATION_SYSTEM_PROMPT` | [delta_personalization.py](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/backend/agents/delta_personalization.py) | 2,845 | 286 | ~380 | XML schema delta prompt |
| `SYSTEM_QWEN3_CORE` | [gate5_builders.py](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/hunar_lm/data/gate5_builders.py) | 516 | 72 | ~96 | SFT dataset system prompt |
| `STANDALONE_SYSTEM_PROMPT` | [qlora_config.py](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/hunar_lm/model/qlora_config.py) | 516 | 72 | ~96 | Duplicate of `SYSTEM_QWEN3_CORE` |
| `supervisor.md` | [supervisor.md](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/backend/agents/prompts/supervisor.md) | 1,694 | 259 | ~344 | Doc summary (drifted) |
| `roadmap.md` | [roadmap.md](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/backend/agents/prompts/roadmap.md) | 2,816 | 356 | ~473 | Doc summary (drifted) |
| `tracker.md` | [tracker.md](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/backend/agents/prompts/tracker.md) | 1,412 | 206 | ~274 | Doc summary (drifted) |

---

## 2. Contradictions, Stale Rules & Missing V2 Invariants

1. **Train / Serve Prompt Mismatch:**
   - Qwen3-1.7B was trained and evaluated with the 72-word `SYSTEM_QWEN3_CORE`, whereas live runtime modules injected `SUPERVISOR_PROMPT` (~994 est. tokens), `MENTOR_SYSTEM_PROMPT` (84 words), or `ROADMAP_PROMPT` (473 words).
2. **Contradictory URL vs Placeholder Policies:**
   - `SUPERVISOR_PROMPT` and `MENTOR_SYSTEM_PROMPT` ask the model to emit raw URLs (`[Title](https://exact-url)`), directly violating the V2 rule that the `1.7B` model **never outputs raw URLs** and must output only `[[video:<id>]]` and `[[doc:<id>]]` placeholders so Python resolves verified links.
3. **Stale Bilingual / Roman Urdu Instructions:**
   - `SUPERVISOR_PROMPT` tells the model to reply in Roman Urdu/Hinglish and `qwen_agent_runtime.py` defines `_ROMAN_URDU_STYLE_HINT`, contradicting `LANG_ROMAN_URDU=false` in V2.
4. **Stale Roadmap Architecture in `ROADMAP_PROMPT` & `roadmap.md`:**
   - `ROADMAP_PROMPT` still claims *"You also own the user's skill portfolio"*, uses *"phases -> weeks -> daily tasks"*, and instructs asking *"2–3 short questions per turn"*.
   - `roadmap.md` still describes an older 9-stage synchronous/async full-roadmap dump (`CORE_ARCHITECT_SYSTEM_PROMPT` even cites *"Tavily/Google Search"* and embeds Draft-07 JSON Schema directly in the system prompt).
   - **V2 fix:** Two-stage `roadmap_outline` (fast briefs) -> per-module `roadmap_module_details` + deterministic Python day-splitter (`D1`/`D2`, zero calendar dates).
5. **Missing V2 Rules Across Runtime Prompts:**
   - Exact V2 10-tool contract (`kb_lookup`, `kb_search`, `web_search`, `fetch_page`, `youtube_search_rank`, `get_module_details`, `get_topic_lesson`, `get_today_tasks`, `tracker_forecast`, `calculator`).
   - Understand-step clarification phrasing (`"I understand you want <...>. Is that right?"`) with max one clarifying question and zero premature tool/build calls.
   - Honest abstention wording (`"I don't have reliable information..."`) and offline stamp wording (`"Offline: based on stored data as of <date>"`).
   - Level-adaptive teaching (`beginner` / `intermediate` / `advanced`) followed by 3 grounded MCQs and simpler re-explanation on wrong answers.
6. **Bloat on 1.7B Context Window & KV Cache:**
   - Inline prompts ranged up to ~994 tokens. Extracting a fixed **compact core (`<= 350` tokens)** for Qwen3-1.7B training, eval, and live inference stabilizes KV-cache prefix reuse and reserves budget for noisy RAG chunks.

---

## 3. Remediation Implemented in Gate G2

1. Created single-source registry [hunar_lm/prompts/registry.py](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/hunar_lm/prompts/registry.py) + versioned `v2/*.txt` files (`core`, `understand`, `supervisor`, `roadmap_outline`, `roadmap_module_details`, `teacher`, `general_qa`, `coach_chat`, `tracker`).
2. Structured every full prompt strictly into 8 sections: `ROLE -> SCOPE -> INPUTS -> RULES -> TOOL POLICY -> OUTPUT FORMAT -> STYLE -> SAFETY`.
3. Provided a `<= 350`-token compact core (`core_compact.txt`) shared identically by `gate5_builders.py`, `v2_builders.py`, `qlora_config.py`, `eval_hunar_qwen.py`, and Qwen runtime calls.
4. Generated and test-enforced `backend/agents/prompts/{understand, supervisor, roadmap, teacher, general_qa, tracker}.md` directly from the registry.
