"""Validate SFT samples for Hunar-LM.

Every sample must start with a language tag and must be human-written,
templated, KB-derived, or scraped text. Samples that claim AI
generation are rejected by policy in DATASET.md and by review.
"""
LANG_TAGS = {"<|lang:en|>", "<|lang:ur_rom|>", "<|lang:ur|>"}
REQUIRED = {"language_tag", "system", "user", "assistant", "topic"}


def validate_sample(sample):
    errors = []
    missing = REQUIRED - set(sample)
    if missing:
        errors.append(f"missing fields: {sorted(missing)}")
    if sample.get("language_tag") not in LANG_TAGS:
        errors.append("language_tag must be en, ur_rom, or ur")
    if not str(sample.get("assistant", "")).strip():
        errors.append("assistant text is empty")
    if "http://" in str(sample.get("assistant", "")) or "https://" in str(sample.get("assistant", "")):
        errors.append("assistant text must use placeholders, not raw URLs")
    return errors


def build_sft(samples):
    valid, rejected = [], []
    for sample in samples:
        errors = validate_sample(sample)
        (rejected if errors else valid).append((sample, errors) if errors else sample)
    return valid, rejected
