"""Deterministic Python typo fixer, alias normalizer, and language detector for Understand step."""

from __future__ import annotations

from difflib import get_close_matches
import json
import os
from pathlib import Path
import re
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_KB_JSON = ROOT / "hunar_lm" / "data" / "verified_kb_v3.json"

WORD_TYPO_MAP: dict[str, str] = {
    "enginer": "engineer",
    "engneer": "engineer",
    "enginner": "engineer",
    "enginering": "engineering",
    "devloper": "developer",
    "develper": "developer",
    "deveoper": "developer",
    "progammer": "programmer",
    "progamming": "programming",
    "proggraming": "programming",
    "pyton": "python",
    "pythn": "python",
    "javascrpt": "javascript",
    "typescrpt": "typescript",
    "frontned": "frontend",
    "frontnd": "frontend",
    "backned": "backend",
    "backnd": "backend",
    "kubrnetes": "kubernetes",
    "kubernets": "kubernetes",
    "k8s": "kubernetes",
    "cybersec": "cybersecurity",
    "cybrsecurity": "cybersecurity",
    "machne": "machine",
    "lerning": "learning",
    "analst": "analyst",
    "anlyst": "analyst",
    "analtics": "analytics",
    "analitics": "analytics",
    "roadmp": "roadmap",
    "roadamp": "roadmap",
    "rodmap": "roadmap",
    "roamap": "roadmap",
    "persnalised": "personalised",
    "personlised": "personalised",
    "personlized": "personalized",
    "reactj": "react",
    "reactjs": "react",
    "databrcks": "databricks",
    "fastpi": "fastapi",
    "snowflak": "snowflake",
    "dockerize": "docker",
    "doker": "docker",
    "sqls": "sql",
    "ai": "AI",
    "ml": "ML",
    "dl": "deep learning",
    "ui/ux": "UI/UX",
    "ux/ui": "UX/UI",
}

PHRASE_ALIASES: dict[str, str] = {
    "ai enginer": "AI Engineer",
    "ai engineer": "AI Engineer",
    "ml enginer": "Machine Learning Engineer",
    "ml engineer": "Machine Learning Engineer",
    "machine lerning": "Machine Learning Engineer",
    "frontned": "Frontend Web Developer",
    "frontend dev": "Frontend Web Developer",
    "backned": "Backend Web Developer",
    "backend dev": "Backend Web Developer",
    "full stack": "Full Stack Developer",
    "fullstack": "Full Stack Developer",
    "pyton": "Python Developer",
    "data science": "Data Scientist",
    "data anlyst": "Data Analyst",
    "cybersec": "Cyber Security",
    "cyber security": "Cyber Security",
    "devop": "DevOps Engineer",
    "ui ux": "UI/UX Designer",
    "ui/ux": "UI/UX Designer",
    "ux ui": "UX Design & Research",
    "digital marketng": "Digital Marketing",
    "genai": "NLP & GenAI Developer",
}

DOMAIN_VOCABULARY: tuple[str, ...] = (
    "python", "javascript", "typescript", "react", "frontend", "backend", "fullstack",
    "developer", "engineer", "engineering", "analyst", "analytics", "scientist",
    "machine", "learning", "deep", "artificial", "intelligence", "cybersecurity",
    "security", "penetration", "devops", "cloud", "kubernetes", "docker", "terraform",
    "database", "postgresql", "fastapi", "django", "flutter", "android", "golang",
    "rust", "blockchain", "marketing", "seo", "product", "management", "scrum",
    "roadmap", "curriculum", "module", "topic", "beginner", "intermediate", "advanced",
    "personalised", "personalized", "today", "progress", "streak", "quiz", "video",
    "duckdb", "parquet", "databricks", "snowflake", "lakehouse", "architect", "design",
)


def _kb_vocab_words(kb_path: Path = DEFAULT_KB_JSON) -> set[str]:
    vocab = set(DOMAIN_VOCABULARY)
    if kb_path.exists():
        try:
            kb = json.loads(kb_path.read_text(encoding="utf-8"))
            for rm in kb.get("roadmaps", []):
                t = rm["title"]["en"] if isinstance(rm.get("title"), dict) else str(rm.get("title") or "")
                for w in re.findall(r"[a-zA-Z0-9]+", t.lower()):
                    if len(w) >= 3:
                        vocab.add(w)
        except Exception:
            pass
    return vocab


def detect_language_flag(text: str) -> dict[str, Any]:
    """Detect input language; Roman Urdu remains strictly disabled unless LANG_ROMAN_URDU=true."""
    roman_urdu_enabled = os.environ.get("LANG_ROMAN_URDU", "false").strip().lower() in {"1", "true", "yes"}
    has_urdu_script = bool(re.search(r"[\u0600-\u06FF]", str(text or "")))
    return {
        "language": "ur" if (has_urdu_script and roman_urdu_enabled) else "en",
        "roman_urdu_enabled": roman_urdu_enabled,
    }


def normalize_user_message(text: str, *, kb_path: Path = DEFAULT_KB_JSON) -> dict[str, Any]:
    """Fix typos via domain dictionary + fuzzy matching + phrase aliases without altering URLs."""
    raw = str(text or "").strip()
    if not raw:
        lang_info = detect_language_flag(raw)
        return {
            "original": raw,
            "normalized": "",
            "corrections": [],
            **lang_info,
        }

    vocab = sorted(_kb_vocab_words(kb_path))
    tokens = re.findall(r"\S+", raw)
    out_tokens: list[str] = []
    corrections: list[dict[str, str]] = []

    for tok in tokens:
        prefix = ""
        suffix = ""
        core = tok
        while core and not core[0].isalnum():
            prefix += core[0]
            core = core[1:]
        while core and not core[-1].isalnum():
            suffix = core[-1] + suffix
            core = core[:-1]

        low = core.lower()
        if not core or "http" in low or low.startswith("[["):
            out_tokens.append(tok)
            continue

        replaced: str | None = None
        if low in WORD_TYPO_MAP:
            cand = WORD_TYPO_MAP[low]
            if cand.lower() != low or cand in ("AI", "ML", "UI/UX", "UX/UI"):
                replaced = cand
        elif len(low) >= 5 and low not in vocab and not low.isdigit():
            matches = get_close_matches(low, vocab, n=1, cutoff=0.84)
            if matches and matches[0] != low:
                replaced = matches[0]

        if replaced is not None and replaced != core:
            corrections.append({"from": core, "to": replaced})
            out_tokens.append(f"{prefix}{replaced}{suffix}")
        else:
            out_tokens.append(tok)

    normalized = " ".join(out_tokens)

    # Apply multi-word phrase aliases (e.g. "ai enginer" -> "AI Engineer")
    low_norm = normalized.lower()
    for alias, canon in sorted(PHRASE_ALIASES.items(), key=lambda kv: -len(kv[0])):
        pattern = re.compile(rf"(?<!\w){re.escape(alias)}(?!\w)", re.IGNORECASE)
        if pattern.search(low_norm):
            new_norm = pattern.sub(canon, normalized)
            if new_norm != normalized:
                normalized = new_norm
                low_norm = normalized.lower()

    lang_info = detect_language_flag(normalized)
    return {
        "original": raw,
        "normalized": normalized,
        "corrections": corrections,
        "had_typos": bool(corrections),
        **lang_info,
    }
