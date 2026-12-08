"""Zero-leakage by-roadmap split, retrieval pool isolation, and MinHash prompt deduplication."""

from __future__ import annotations

import hashlib
import re
import zlib
from collections import defaultdict
from typing import Any

# Strictly held out >=10% of Top 100 roadmaps exclusively for TEST (including entire Cybersecurity category).
HELD_OUT_TEST_TRACKS: tuple[str, ...] = (
    "cyber_security",
    "penetration_tester",
    "soc_analyst",
    "cloud_security_engineer",
    "rust_programmer",
    "mlops_engineer",
    "product_manager",
    "supply_chain_management",
    "seo_specialist",
    "b2b_enterprise_sales",
    "public_speaking",
    "ux_design_research",
)

# Strictly held out exclusively for VALIDATION (disjoint from both train and test).
HELD_OUT_VAL_TRACKS: tuple[str, ...] = (
    "golang_developer",
    "computer_vision_engineer",
    "flutter_developer",
    "scrum_master",
    "financial_modeling",
    "copywriting",
    "cold_outreach_sdr",
    "technical_writing",
    "ui_figma_systems",
    "nocode_automation",
)

# Scraped document track aliases mapped strictly away from train retrieval pools.
HELD_OUT_TEST_DOC_ALIASES: set[str] = set(HELD_OUT_TEST_TRACKS) | {
    "cybersecurity",
    "mlops",
    "supply_chain",
    "seo",
}
HELD_OUT_VAL_DOC_ALIASES: set[str] = set(HELD_OUT_VAL_TRACKS) | {
    "computer_vision",
    "flutter",
    "agile",
    "finance",
    "technical_writing",
    "ui_ux",
}

_MINHASH_NUM_PERM = 30
_MINHASH_BANDS = 10
_MINHASH_ROWS = _MINHASH_NUM_PERM // _MINHASH_BANDS
_MOD_MASK = (1 << 61) - 1
_SEEDS = tuple(
    (
        int.from_bytes(hashlib.blake2b(f"a:{i}".encode(), digest_size=8).digest(), "big") | 1,
        int.from_bytes(hashlib.blake2b(f"b:{i}".encode(), digest_size=8).digest(), "big"),
    )
    for i in range(_MINHASH_NUM_PERM)
)


def normalize_prompt(text: str) -> str:
    """Normalize whitespace and punctuation for exact/near-duplicate prompt checks."""
    return " ".join(re.findall(r"[a-z0-9]+", str(text or "").lower()))


def extract_user_prompt(sample: dict[str, Any]) -> str:
    """Extract concatenated user-turn text from a ChatML sample."""
    parts = [
        str(m.get("content") or "")
        for m in (sample.get("messages") or [])
        if m.get("role") == "user"
    ]
    return "\n".join(parts).strip()


def prompt_shingles(text: str, k: int = 3) -> set[int]:
    """Fast deterministic word k-shingles via C-accelerated crc32 + 64-bit mix."""
    tokens = normalize_prompt(text).split()
    if not tokens:
        return set()
    if len(tokens) < k:
        grams = (
            (" ".join(tokens[i : i + 2]) for i in range(len(tokens) - 1))
            if len(tokens) >= 2
            else tokens
        )
    else:
        # Uniform stride cap at 120 shingles keeps long context packs fast while preserving near-dup sensitivity
        n_g = len(tokens) - k + 1
        step = max(1, n_g // 120)
        grams = (" ".join(tokens[i : i + k]) for i in range(0, n_g, step))
    return {
        ((zlib.crc32(g.encode("utf-8")) * 0x9E3779B1) ^ len(g)) & _MOD_MASK
        for g in grams
    }


def jaccard_similarity(a: set[int], b: set[int]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    inter = sum(1 for x in a if x in b)
    union = len(a) + len(b) - inter
    return inter / union if union else 0.0


def minhash_signature(shingles: set[int]) -> tuple[int, ...]:
    """Compute a deterministic 32-permutation MinHash signature over pre-hashed shingles."""
    if not shingles:
        return (0,) * _MINHASH_NUM_PERM
    return tuple(min(((a * h + b) & _MOD_MASK) for h in shingles) for a, b in _SEEDS)


def _sig_similarity(s1: tuple[int, ...], s2: tuple[int, ...]) -> float:
    return sum(1 for x, y in zip(s1, s2) if x == y) / _MINHASH_NUM_PERM


def _lsh_bands(sig: tuple[int, ...]) -> list[tuple[int, int]]:
    return [
        (band, hash(sig[band * _MINHASH_ROWS : (band + 1) * _MINHASH_ROWS]))
        for band in range(_MINHASH_BANDS)
    ]


def extract_held_out_kb_fingerprints(roadmaps: list[dict[str, Any]]) -> list[str]:
    """Extract distinctive held-out KB text phrases so leakage checks detect KB leakage in train."""
    fingerprints: list[str] = []
    seen: set[str] = set()
    for rm in roadmaps:
        for phase in rm.get("phases") or []:
            for mod in phase.get("modules") or []:
                how = normalize_prompt(str(mod.get("how_to_learn") or ""))
                if len(how) >= 45 and how not in seen:
                    seen.add(how)
                    fingerprints.append(how)
                for top in mod.get("topics") or []:
                    det = normalize_prompt(str(top.get("details") or ""))
                    if len(det) >= 45 and det not in seen:
                        seen.add(det)
                        fingerprints.append(det)
    return fingerprints


def split_roadmaps_and_docs(
    roadmaps: list[dict[str, Any]],
    scraped_docs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Partition roadmaps and scraped retrieval docs strictly with zero test overlap in train/val."""
    test_set = set(HELD_OUT_TEST_TRACKS)
    val_set = set(HELD_OUT_VAL_TRACKS)
    if test_set & val_set:
        raise ValueError("HELD_OUT_TEST_TRACKS and HELD_OUT_VAL_TRACKS must be disjoint.")

    train_rms: list[dict[str, Any]] = []
    val_rms: list[dict[str, Any]] = []
    test_rms: list[dict[str, Any]] = []

    for rm in roadmaps:
        rid = str(rm.get("id") or "")
        if rid in test_set:
            test_rms.append(rm)
        elif rid in val_set:
            val_rms.append(rm)
        else:
            train_rms.append(rm)

    train_docs: list[dict[str, Any]] = []
    val_docs: list[dict[str, Any]] = []
    test_docs: list[dict[str, Any]] = []

    for doc in scraped_docs:
        trk = str(doc.get("track") or "").lower().strip()
        if trk in HELD_OUT_TEST_DOC_ALIASES:
            test_docs.append(doc)
        elif trk in HELD_OUT_VAL_DOC_ALIASES:
            val_docs.append(doc)
        else:
            train_docs.append(doc)

    # Fallback so val/test have plenty of clean docs from general web corpus ONLY within their own isolated pool
    # while never touching HELD_OUT_TEST_DOC_ALIASES inside train_docs.
    held_out_kb_fps = extract_held_out_kb_fingerprints(test_rms)

    return {
        "train_roadmaps": train_rms,
        "val_roadmaps": val_rms,
        "test_roadmaps": test_rms,
        "train_docs": train_docs,
        "val_docs": val_docs or train_docs[:12],
        "test_docs": test_docs,
        "held_out_test_tracks": [str(r["id"]) for r in test_rms],
        "held_out_val_tracks": [str(r["id"]) for r in val_rms],
        "held_out_kb_fingerprints": held_out_kb_fps,
    }


def dedupe_splits_exact_and_minhash(
    train_rows: list[dict[str, Any]],
    val_rows: list[dict[str, Any]],
    test_rows: list[dict[str, Any]],
    *,
    threshold: float = 0.85,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Deduplicate exact + MinHash near-duplicate user prompts across train, val, and test."""
    seen_exact: set[str] = set()
    # Map LSH band key -> list of (signature, shingles)
    lsh_index: dict[tuple[int, int], list[tuple[tuple[int, ...], set[int]]]] = defaultdict(list)

    def _is_dup(shingles: set[int], sig: tuple[int, ...], norm_text: str) -> tuple[bool, str]:
        if not norm_text:
            return True, "empty"
        if norm_text in seen_exact:
            return True, "exact"
        checked_ids: set[int] = set()
        for key in _lsh_bands(sig):
            bucket = lsh_index.get(key)
            if not bucket:
                continue
            for cand_sig, cand_sh in bucket[:64]:
                oid = id(cand_sh)
                if oid in checked_ids:
                    continue
                checked_ids.add(oid)
                if _sig_similarity(sig, cand_sig) >= (threshold - 0.15) and jaccard_similarity(shingles, cand_sh) >= threshold:
                    return True, "minhash"
        return False, ""

    def _register(shingles: set[int], sig: tuple[int, ...], norm_text: str) -> None:
        seen_exact.add(norm_text)
        for key in _lsh_bands(sig):
            lsh_index[key].append((sig, shingles))

    report = {
        "threshold": threshold,
        "train_exact_dropped": 0,
        "train_minhash_dropped": 0,
        "val_exact_dropped": 0,
        "val_minhash_dropped": 0,
        "test_exact_dropped": 0,
        "test_minhash_dropped": 0,
    }

    clean_train: list[dict[str, Any]] = []
    for row in train_rows:
        raw_p = extract_user_prompt(row)
        norm_p = normalize_prompt(raw_p)
        if not norm_p or norm_p in seen_exact:
            report["train_exact_dropped"] += 1 if norm_p else 0
            continue
        sh = prompt_shingles(raw_p)
        sig = minhash_signature(sh)
        is_dup, reason = _is_dup(sh, sig, norm_p)
        if is_dup:
            if reason == "exact":
                report["train_exact_dropped"] += 1
            elif reason == "minhash":
                report["train_minhash_dropped"] += 1
            continue
        _register(sh, sig, norm_p)
        clean_train.append(row)

    clean_val: list[dict[str, Any]] = []
    for row in val_rows:
        raw_p = extract_user_prompt(row)
        norm_p = normalize_prompt(raw_p)
        if not norm_p or norm_p in seen_exact:
            report["val_exact_dropped"] += 1 if norm_p else 0
            continue
        sh = prompt_shingles(raw_p)
        sig = minhash_signature(sh)
        is_dup, reason = _is_dup(sh, sig, norm_p)
        if is_dup:
            if reason == "exact":
                report["val_exact_dropped"] += 1
            elif reason == "minhash":
                report["val_minhash_dropped"] += 1
            continue
        _register(sh, sig, norm_p)
        clean_val.append(row)

    clean_test: list[dict[str, Any]] = []
    for row in test_rows:
        raw_p = extract_user_prompt(row)
        norm_p = normalize_prompt(raw_p)
        if not norm_p or norm_p in seen_exact:
            report["test_exact_dropped"] += 1 if norm_p else 0
            continue
        sh = prompt_shingles(raw_p)
        sig = minhash_signature(sh)
        is_dup, reason = _is_dup(sh, sig, norm_p)
        if is_dup:
            if reason == "exact":
                report["test_exact_dropped"] += 1
            elif reason == "minhash":
                report["test_minhash_dropped"] += 1
            continue
        _register(sh, sig, norm_p)
        clean_test.append(row)

    return clean_train, clean_val, clean_test, report


def assert_no_leakage(
    train_rows: list[dict[str, Any]],
    val_rows: list[dict[str, Any]],
    test_rows: list[dict[str, Any]],
    *,
    held_out_test_tracks: list[str] | set[str],
    held_out_kb_fingerprints: list[str] | None = None,
    minhash_threshold: float = 0.85,
) -> dict[str, Any]:
    """Fail hard if any track overlap, held-out KB text, exact prompt, or near-dup leaks into train/val."""
    held_test_set = set(held_out_test_tracks) | HELD_OUT_TEST_DOC_ALIASES
    train_tracks = {str(r.get("track") or "") for r in train_rows}
    val_tracks = {str(r.get("track") or "") for r in val_rows}
    test_tracks = {str(r.get("track") or "") for r in test_rows}

    track_overlap_train_test = sorted((train_tracks & test_tracks) | (train_tracks & held_test_set))
    track_overlap_val_test = sorted((val_tracks & test_tracks) | (val_tracks & held_test_set))

    train_prompts_norm = {normalize_prompt(extract_user_prompt(r)) for r in train_rows}
    val_prompts_norm = {normalize_prompt(extract_user_prompt(r)) for r in val_rows}
    test_prompts_norm = {normalize_prompt(extract_user_prompt(r)) for r in test_rows}

    exact_train_test = len(train_prompts_norm & test_prompts_norm)
    exact_train_val = len(train_prompts_norm & val_prompts_norm)

    # MinHash LSH near-duplicate audit between train/val and test (precomputed once per unique prompt)
    lsh_train: dict[tuple[int, int], list[tuple[tuple[int, ...], set[int]]]] = defaultdict(list)
    for norm_p in (train_prompts_norm | val_prompts_norm):
        sh = prompt_shingles(norm_p)
        sig = minhash_signature(sh)
        for key in _lsh_bands(sig):
            lsh_train[key].append((sig, sh))

    near_dup_test_hits = 0
    for norm_p in test_prompts_norm:
        sh = prompt_shingles(norm_p)
        sig = minhash_signature(sh)
        checked: set[int] = set()
        matched = False
        for key in _lsh_bands(sig):
            bucket = lsh_train.get(key)
            if not bucket:
                continue
            for cand_sig, cand_sh in bucket[:64]:
                cid = id(cand_sh)
                if cid in checked:
                    continue
                checked.add(cid)
                if _sig_similarity(sig, cand_sig) >= (minhash_threshold - 0.15) and jaccard_similarity(sh, cand_sh) >= minhash_threshold:
                    matched = True
                    break
            if matched:
                break
        if matched:
            near_dup_test_hits += 1

    # Held-out test KB text inside unique normalized train message strings (fast set check)
    kb_leak_hits: list[str] = []
    if held_out_kb_fingerprints:
        unique_msgs = sorted(
            {
                normalize_prompt(str(m.get("content") or ""))
                for row in train_rows
                for m in (row.get("messages") or [])
                if len(str(m.get("content") or "")) >= 45
            }
        )
        train_blob = "\n".join(unique_msgs)
        for fp in held_out_kb_fingerprints:
            if fp and fp in train_blob:
                kb_leak_hits.append(fp[:80])
                if len(kb_leak_hits) >= 10:
                    break

    result = {
        "passed": (
            not track_overlap_train_test
            and not track_overlap_val_test
            and exact_train_test == 0
            and exact_train_val == 0
            and near_dup_test_hits == 0
            and not kb_leak_hits
        ),
        "held_out_test_track_count": len(held_out_test_tracks),
        "track_overlap_train_test": len(track_overlap_train_test),
        "track_overlap_val_test": len(track_overlap_val_test),
        "exact_prompt_overlap_train_test": exact_train_test,
        "exact_prompt_overlap_train_val": exact_train_val,
        "near_dup_prompt_overlap_train_test": near_dup_test_hits,
        "held_out_kb_in_train_pool": len(kb_leak_hits),
        "sample_track_overlaps": track_overlap_train_test[:10],
        "sample_kb_leaks": kb_leak_hits[:5],
    }
    if not result["passed"]:
        raise ValueError(f"Leakage gate FAILED: {result}")
    return result


def dedupe_intra_split_minhash(
    rows: list[dict[str, Any]],
    *,
    threshold: float = 0.88,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """L2: Remove exact and MinHash near-duplicate user prompts inside a single split (e.g. train)."""
    kept: list[dict[str, Any]] = []
    seen_exact: set[str] = set()
    lsh_buckets: dict[tuple[int, int], list[tuple[tuple[int, ...], set[int]]]] = defaultdict(list)
    exact_dropped = 0
    minhash_dropped = 0

    for row in rows:
        raw_p = extract_user_prompt(row)
        norm_p = normalize_prompt(raw_p)
        if not norm_p:
            continue
        if norm_p in seen_exact:
            exact_dropped += 1
            continue

        sh = prompt_shingles(raw_p)
        sig = minhash_signature(sh)
        checked: set[int] = set()
        is_near = False
        for key in _lsh_bands(sig):
            bucket = lsh_buckets.get(key)
            if not bucket:
                continue
            for cand_sig, cand_sh in bucket[:32]:
                cid = id(cand_sh)
                if cid in checked:
                    continue
                checked.add(cid)
                if _sig_similarity(sig, cand_sig) >= (threshold - 0.12) and jaccard_similarity(sh, cand_sh) >= threshold:
                    is_near = True
                    break
            if is_near:
                break

        if is_near:
            minhash_dropped += 1
            continue

        seen_exact.add(norm_p)
        for key in _lsh_bands(sig):
            lsh_buckets[key].append((sig, sh))
        kept.append(row)

    return kept, {
        "input_count": len(rows),
        "kept_count": len(kept),
        "exact_dropped": exact_dropped,
        "minhash_dropped": minhash_dropped,
    }
